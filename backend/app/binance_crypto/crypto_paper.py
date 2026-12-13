"""24x7 Binance Cryptocurrency Paper Trading Engine (Spot + USDT-M Futures, Long & Short).

Features:
- Persistent JSON ledger under ``backend/data_cache/binance_crypto_paper.json``
- Supports both LONG and SHORT positions (including pure-short strategies like 08_82694 & 06_75107)
- Real-time mark-to-market using official Binance live tickers (zero mock prices)
- One-click target-weight rebalancing directly from multi-factor backtest ``latest_positions``
- Accurate taker fee accounting (0.05% swap / 0.10% spot) and realized/unrealized PnL
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .crypto_client import fetch_crypto_tickers, fetch_single_live_price
from .market_data import normalize_crypto_symbol

LEDGER_PATH = Path(__file__).resolve().parents[2] / "data_cache" / "binance_crypto_paper.json"
_LOCK = threading.Lock()

FEE_BY_MARKET = {
    "swap": 0.0005,  # 0.05% USDT-M Futures taker
    "spot": 0.0010,  # 0.10% Spot taker
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _default_ledger(initial_usdt: float = 10000.0) -> Dict[str, Any]:
    return {
        "initial_usdt": round(float(initial_usdt), 2),
        "cash_usdt": round(float(initial_usdt), 2),
        "realized_pnl_usdt": 0.0,
        "total_fees_usdt": 0.0,
        # keyed by symbol -> {"symbol", "market_type", "qty" (>0 LONG, <0 SHORT), "avg_entry", "leverage", "updated_at"}
        "positions": {},
        "trades": [],
        "updated_at": _now_iso(),
    }


def _load_ledger(ledger_path: Optional[Path] = None) -> Dict[str, Any]:
    p = ledger_path or LEDGER_PATH
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "cash_usdt" in data:
                return data
        except Exception:
            pass
    return _default_ledger()


def _save_ledger(ledger: Dict[str, Any], ledger_path: Optional[Path] = None) -> None:
    p = ledger_path or LEDGER_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    ledger["updated_at"] = _now_iso()
    p.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")


def _mark_prices(symbols: List[str], price_overrides: Optional[Dict[str, float]] = None) -> Dict[str, float]:
    prices: Dict[str, float] = {}
    if price_overrides:
        for k, v in price_overrides.items():
            prices[normalize_crypto_symbol(k)] = float(v)
    missing = [s for s in symbols if s not in prices]
    if missing:
        res = fetch_crypto_tickers(missing, market_type="swap")
        for row in res.get("tickers") or []:
            prices[row["symbol"]] = float(row["last_price"])
    return prices


def _compute_summary(ledger: Dict[str, Any], prices: Dict[str, float]) -> Dict[str, Any]:
    positions_out: List[Dict[str, Any]] = []
    unrealized_total = 0.0
    used_margin_total = 0.0
    long_notional = 0.0
    short_notional = 0.0

    for sym, pos in sorted(ledger.get("positions", {}).items()):
        qty = float(pos.get("qty", 0.0))
        if abs(qty) < 1e-9:
            continue
        entry = float(pos.get("avg_entry", 0.0))
        mark = prices.get(sym, entry)
        lev = max(1.0, float(pos.get("leverage", 1.0)))
        pnl = (mark - entry) * qty  # positive for LONG when mark>entry, positive for SHORT when mark<entry
        notional = abs(qty) * mark
        margin = notional / lev
        pnl_pct = ((mark / entry - 1.0) * (1.0 if qty > 0 else -1.0) * 100.0) if entry > 0 else 0.0

        unrealized_total += pnl
        used_margin_total += margin
        if qty > 0:
            long_notional += notional
        else:
            short_notional += notional

        positions_out.append(
            {
                "symbol": sym,
                "market_type": pos.get("market_type", "swap"),
                "side": "LONG" if qty > 0 else "SHORT",
                "qty": round(abs(qty), 6),
                "signed_qty": round(qty, 6),
                "avg_entry": round(entry, 6),
                "mark_price": round(mark, 6),
                "notional_usdt": round(notional, 2),
                "margin_usdt": round(margin, 2),
                "leverage": lev,
                "unrealized_pnl_usdt": round(pnl, 2),
                "unrealized_pnl_pct": round(pnl_pct, 2),
                "updated_at": pos.get("updated_at", ""),
            }
        )

    cash = float(ledger.get("cash_usdt", 0.0))
    equity = cash + unrealized_total
    initial = float(ledger.get("initial_usdt", 10000.0)) or 10000.0
    total_return_pct = (equity / initial - 1.0) * 100.0
    gross_exposure = long_notional + short_notional
    net_exposure = long_notional - short_notional

    return {
        "initial_usdt": round(initial, 2),
        "cash_usdt": round(cash, 2),
        "equity_usdt": round(equity, 2),
        "available_margin_usdt": round(max(0.0, equity - used_margin_total), 2),
        "used_margin_usdt": round(used_margin_total, 2),
        "unrealized_pnl_usdt": round(unrealized_total, 2),
        "realized_pnl_usdt": round(float(ledger.get("realized_pnl_usdt", 0.0)), 2),
        "total_fees_usdt": round(float(ledger.get("total_fees_usdt", 0.0)), 2),
        "total_return_pct": round(total_return_pct, 2),
        "long_notional_usdt": round(long_notional, 2),
        "short_notional_usdt": round(short_notional, 2),
        "gross_exposure_usdt": round(gross_exposure, 2),
        "net_exposure_usdt": round(net_exposure, 2),
        "leverage_ratio": round(gross_exposure / equity, 2) if equity > 1e-6 else 0.0,
        "positions": positions_out,
        "trades": list(reversed(ledger.get("trades", [])[-100:])),
        "updated_at": ledger.get("updated_at", ""),
    }


def get_crypto_paper_summary(
    price_overrides: Optional[Dict[str, float]] = None,
    ledger_path: Optional[Path] = None,
) -> Dict[str, Any]:
    with _LOCK:
        ledger = _load_ledger(ledger_path)
        open_syms = list(ledger.get("positions", {}).keys())
        prices = _mark_prices(open_syms, price_overrides=price_overrides)
        return _compute_summary(ledger, prices)


def reset_crypto_paper_account(
    initial_usdt: float = 10000.0,
    ledger_path: Optional[Path] = None,
) -> Dict[str, Any]:
    if initial_usdt < 100:
        raise ValueError("初始资金至少 100 USDT")
    with _LOCK:
        ledger = _default_ledger(initial_usdt)
        _save_ledger(ledger, ledger_path)
        return _compute_summary(ledger, {})


def _apply_fill_locked(
    ledger: Dict[str, Any],
    symbol: str,
    market_type: str,
    side: str,
    qty_abs: float,
    fill_price: float,
    leverage: float = 1.0,
    reduce_only: bool = False,
    note: str = "",
) -> Dict[str, Any]:
    q_sym = normalize_crypto_symbol(symbol)
    eff_market = market_type.lower().strip()
    eff_side = side.upper().strip()
    if eff_market not in ("spot", "swap"):
        raise ValueError("market_type 必须是 'spot' 或 'swap'")
    if eff_side not in ("BUY", "SELL"):
        raise ValueError("side 必须是 'BUY' 或 'SELL'")
    if qty_abs <= 0 or fill_price <= 0:
        raise ValueError("下单数量与成交价必须大于 0")

    positions = ledger.setdefault("positions", {})
    existing = positions.get(q_sym)
    old_qty = float(existing["qty"]) if existing else 0.0
    old_entry = float(existing["avg_entry"]) if existing else 0.0

    delta_qty = qty_abs if eff_side == "BUY" else -qty_abs

    # Enforce spot no-short & reduce_only
    if eff_market == "spot" and old_qty + delta_qty < -1e-9:
        raise ValueError(f"现货模式不支持做空 {q_sym}（当前持仓 {old_qty:.6f}），请切换至 U 本位永续合约")
    if reduce_only:
        if old_qty == 0 or (old_qty > 0 and delta_qty > 0) or (old_qty < 0 and delta_qty < 0):
            raise ValueError(f"{q_sym} 当前无反向持仓可供 reduce_only 平仓")
        if abs(delta_qty) > abs(old_qty):
            delta_qty = -old_qty
            qty_abs = abs(delta_qty)

    notional = qty_abs * fill_price
    fee = notional * FEE_BY_MARKET.get(eff_market, 0.0005)

    realized = 0.0
    new_qty = old_qty + delta_qty
    if old_qty == 0.0 or (old_qty > 0 and delta_qty > 0) or (old_qty < 0 and delta_qty < 0):
        # Opening or adding to existing direction
        total_abs = abs(old_qty) + abs(delta_qty)
        new_entry = (abs(old_qty) * old_entry + abs(delta_qty) * fill_price) / total_abs if total_abs > 0 else fill_price
    else:
        # Closing part/all or flipping
        closed_abs = min(abs(old_qty), abs(delta_qty))
        direction_sign = 1.0 if old_qty > 0 else -1.0
        realized = (fill_price - old_entry) * closed_abs * direction_sign
        if abs(new_qty) < 1e-9:
            new_qty = 0.0
            new_entry = 0.0
        elif (old_qty > 0 and new_qty < 0) or (old_qty < 0 and new_qty > 0):
            new_entry = fill_price
        else:
            new_entry = old_entry

    ledger["cash_usdt"] = round(float(ledger.get("cash_usdt", 0.0)) + realized - fee, 6)
    ledger["realized_pnl_usdt"] = round(float(ledger.get("realized_pnl_usdt", 0.0)) + realized, 6)
    ledger["total_fees_usdt"] = round(float(ledger.get("total_fees_usdt", 0.0)) + fee, 6)

    if abs(new_qty) < 1e-9:
        positions.pop(q_sym, None)
    else:
        positions[q_sym] = {
            "symbol": q_sym,
            "market_type": eff_market,
            "qty": round(new_qty, 8),
            "avg_entry": round(new_entry, 8),
            "leverage": max(1.0, float(leverage if eff_market == "swap" else 1.0)),
            "updated_at": _now_iso(),
        }

    trade = {
        "id": uuid.uuid4().hex[:10],
        "time": _now_iso(),
        "symbol": q_sym,
        "market_type": eff_market,
        "side": eff_side,
        "qty": round(qty_abs, 6),
        "price": round(fill_price, 6),
        "notional_usdt": round(notional, 2),
        "fee_usdt": round(fee, 4),
        "realized_pnl_usdt": round(realized, 2),
        "note": note,
    }
    ledger.setdefault("trades", []).append(trade)
    if len(ledger["trades"]) > 500:
        ledger["trades"] = ledger["trades"][-500:]
    return trade


def place_crypto_paper_order(
    symbol: str,
    market_type: str = "swap",
    side: str = "BUY",
    notional_usdt: Optional[float] = None,
    qty: Optional[float] = None,
    leverage: float = 1.0,
    reduce_only: bool = False,
    note: str = "",
    price_override: Optional[float] = None,
    ledger_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Place a single 24x7 Binance Crypto paper order (Spot or USDT-M Futures)."""
    q_sym = normalize_crypto_symbol(symbol)
    fill_price = float(price_override) if price_override and price_override > 0 else fetch_single_live_price(q_sym, market_type=market_type)
    eff_qty = float(qty) if qty and qty > 0 else (float(notional_usdt) / fill_price if notional_usdt and notional_usdt > 0 else 0.0)
    if eff_qty <= 0:
        raise ValueError("请指定大于 0 的下单金额 (notional_usdt) 或数量 (qty)")

    with _LOCK:
        ledger = _load_ledger(ledger_path)
        trade = _apply_fill_locked(
            ledger=ledger,
            symbol=q_sym,
            market_type=market_type,
            side=side,
            qty_abs=eff_qty,
            fill_price=fill_price,
            leverage=leverage,
            reduce_only=reduce_only,
            note=note,
        )
        _save_ledger(ledger, ledger_path)
        open_syms = list(ledger.get("positions", {}).keys())
        prices = _mark_prices(open_syms, price_overrides={q_sym: fill_price})
        return {"trade": trade, "summary": _compute_summary(ledger, prices)}


def rebalance_crypto_paper_to_weights(
    target_weights: Dict[str, float],
    market_type: str = "swap",
    leverage: float = 1.0,
    source_strategy: str = "crypto_multifactor",
    price_overrides: Optional[Dict[str, float]] = None,
    ledger_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Rebalance the 24x7 Crypto Paper portfolio to signed target weights (LONG > 0, SHORT < 0)."""
    norm_targets: Dict[str, float] = {}
    for sym, w in target_weights.items():
        q_sym = normalize_crypto_symbol(sym)
        if q_sym and abs(float(w)) > 1e-6:
            norm_targets[q_sym] = float(w)

    if market_type == "spot" and any(w < 0 for w in norm_targets.values()):
        raise ValueError("目标权重包含做空腿（负权重），请使用 U 本位永续合约 (swap) 模式同步")

    with _LOCK:
        ledger = _load_ledger(ledger_path)
        all_syms = sorted(set(ledger.get("positions", {}).keys()) | set(norm_targets.keys()))
        prices = _mark_prices(all_syms, price_overrides=price_overrides)
        pre_summary = _compute_summary(ledger, prices)
        equity = float(pre_summary["equity_usdt"])
        if equity <= 10.0:
            raise ValueError("模拟盘账户净值不足 10 USDT，请先重置模拟盘资金")

        executed_trades: List[Dict[str, Any]] = []
        skipped: List[str] = []

        for sym in all_syms:
            px = prices.get(sym, 0.0)
            if px <= 0:
                skipped.append(sym)
                continue
            cur_qty = float(ledger.get("positions", {}).get(sym, {}).get("qty", 0.0))
            target_w = norm_targets.get(sym, 0.0)
            target_qty = (equity * target_w) / px
            diff_qty = target_qty - cur_qty
            if abs(diff_qty) * px < 5.0:  # ignore dust < 5 USDT
                continue
            side = "BUY" if diff_qty > 0 else "SELL"
            tr = _apply_fill_locked(
                ledger=ledger,
                symbol=sym,
                market_type=market_type,
                side=side,
                qty_abs=abs(diff_qty),
                fill_price=px,
                leverage=leverage,
                reduce_only=(target_w == 0.0),
                note=f"目标权重调仓({source_strategy}) -> {target_w*100:.1f}%",
            )
            executed_trades.append(tr)

        _save_ledger(ledger, ledger_path)
        post_summary = _compute_summary(ledger, prices)
        return {
            "executed_count": len(executed_trades),
            "executed_trades": executed_trades,
            "skipped_symbols": skipped,
            "summary": post_summary,
        }
