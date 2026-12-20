"""24x7 Binance Cryptocurrency Multi-Strategy Paper Trading Engine (Spot + USDT-M Futures, Long & Short).

Features:
- Per-strategy isolated persistent JSON sub-ledgers under ``backend/data_cache/crypto_paper_accounts/{account_id}.json``
  (with seamless backward compatibility for the legacy ``default`` account at ``binance_crypto_paper.json``)
- Supports both LONG and SHORT positions (including pure-short strategies like 08_82694 & 06_75107)
- Real-time mark-to-market using official Binance live tickers (zero mock prices)
- One-click target-weight rebalancing directly from multi-factor backtest ``latest_positions``
- Accurate taker fee accounting (0.05% swap / 0.10% spot) and realized/unrealized PnL
"""
from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .crypto_client import fetch_crypto_tickers, fetch_single_live_price
from .market_data import normalize_crypto_symbol

DATA_CACHE_DIR = Path(__file__).resolve().parents[2] / "data_cache"
LEDGER_PATH = DATA_CACHE_DIR / "binance_crypto_paper.json"
ACCOUNTS_DIR = DATA_CACHE_DIR / "crypto_paper_accounts"
ACCOUNTS_INDEX_PATH = DATA_CACHE_DIR / "crypto_paper_accounts_index.json"
_LOCK = threading.Lock()

FEE_BY_MARKET = {
    "swap": 0.0006,  # 0.06% USDT-M Futures taker (aligned with Quantclass swap_c_rate = 6/10000)
    "spot": 0.0010,  # 0.10% Spot taker
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _sanitize_account_id(account_id: Optional[str]) -> str:
    raw = str(account_id or "default").strip()
    if not raw or raw == "default":
        return "default"
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "_", raw)[:64]
    return cleaned or "default"


def _resolve_ledger_path(account_id: Optional[str] = None, ledger_path: Optional[Path] = None) -> Path:
    if ledger_path is not None:
        return ledger_path
    aid = _sanitize_account_id(account_id)
    if aid == "default":
        return LEDGER_PATH
    return ACCOUNTS_DIR / f"{aid}.json"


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


def _load_accounts_index_unlocked() -> List[Dict[str, Any]]:
    if ACCOUNTS_INDEX_PATH.exists():
        try:
            raw = json.loads(ACCOUNTS_INDEX_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, list) and raw:
                return raw
        except Exception:
            pass
    default_entry = {
        "account_id": "default",
        "name": "默认策略账户 (琴月阴 · 1H)",
        "preset_id": "crypto_82694_qinyueyin",
        "interval": "1h",
        "leverage": 1.0,
        "initial_usdt": 10000.0,
        "created_at": _now_iso(),
    }
    ACCOUNTS_INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    ACCOUNTS_INDEX_PATH.write_text(json.dumps([default_entry], ensure_ascii=False, indent=2), encoding="utf-8")
    return [default_entry]


def _save_accounts_index_unlocked(entries: List[Dict[str, Any]]) -> None:
    ACCOUNTS_INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    ACCOUNTS_INDEX_PATH.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_ledger(ledger_path: Optional[Path] = None, account_id: Optional[str] = None) -> Dict[str, Any]:
    p = _resolve_ledger_path(account_id=account_id, ledger_path=ledger_path)
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "cash_usdt" in data:
                return data
        except Exception:
            pass
    return _default_ledger()


def _save_ledger(ledger: Dict[str, Any], ledger_path: Optional[Path] = None, account_id: Optional[str] = None) -> None:
    p = _resolve_ledger_path(account_id=account_id, ledger_path=ledger_path)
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


def _compute_summary(ledger: Dict[str, Any], prices: Dict[str, float], account_id: str = "default") -> Dict[str, Any]:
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
        "account_id": account_id,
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


def list_crypto_paper_accounts(price_overrides: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """Return all isolated strategy paper accounts with live mark-to-market KPIs and aggregate totals."""
    with _LOCK:
        entries = _load_accounts_index_unlocked()
        ledgers: Dict[str, Dict[str, Any]] = {}
        all_syms: set[str] = set()
        for ent in entries:
            aid = _sanitize_account_id(ent.get("account_id"))
            lg = _load_ledger(account_id=aid)
            ledgers[aid] = lg
            all_syms.update(lg.get("positions", {}).keys())

        prices = _mark_prices(sorted(all_syms), price_overrides=price_overrides)

        accounts_out: List[Dict[str, Any]] = []
        tot_initial = 0.0
        tot_equity = 0.0
        tot_cash = 0.0
        tot_unrealized = 0.0
        tot_realized = 0.0
        tot_fees = 0.0
        tot_positions = 0
        tot_trades = 0

        for ent in entries:
            aid = _sanitize_account_id(ent.get("account_id"))
            sm = _compute_summary(ledgers[aid], prices, account_id=aid)
            tot_initial += sm["initial_usdt"]
            tot_equity += sm["equity_usdt"]
            tot_cash += sm["cash_usdt"]
            tot_unrealized += sm["unrealized_pnl_usdt"]
            tot_realized += sm["realized_pnl_usdt"]
            tot_fees += sm["total_fees_usdt"]
            tot_positions += len(sm["positions"])
            tot_trades += len(ledgers[aid].get("trades", []))
            accounts_out.append(
                {
                    **ent,
                    "account_id": aid,
                    "equity_usdt": sm["equity_usdt"],
                    "cash_usdt": sm["cash_usdt"],
                    "initial_usdt": sm["initial_usdt"],
                    "unrealized_pnl_usdt": sm["unrealized_pnl_usdt"],
                    "realized_pnl_usdt": sm["realized_pnl_usdt"],
                    "total_fees_usdt": sm["total_fees_usdt"],
                    "total_return_pct": sm["total_return_pct"],
                    "positions_count": len(sm["positions"]),
                    "trades_count": len(ledgers[aid].get("trades", [])),
                    "available_margin_usdt": sm["available_margin_usdt"],
                    "used_margin_usdt": sm["used_margin_usdt"],
                    "long_notional_usdt": sm["long_notional_usdt"],
                    "short_notional_usdt": sm["short_notional_usdt"],
                    "leverage_ratio": sm["leverage_ratio"],
                    "net_exposure_usdt": sm["net_exposure_usdt"],
                    "gross_exposure_usdt": sm["gross_exposure_usdt"],
                    "positions": sm["positions"],
                    "trades": sm["trades"],
                    "updated_at": sm["updated_at"],
                }
            )

        tot_ret = ((tot_equity / tot_initial - 1.0) * 100.0) if tot_initial > 1e-6 else 0.0
        return {
            "accounts": accounts_out,
            "totals": {
                "account_count": len(accounts_out),
                "initial_usdt": round(tot_initial, 2),
                "equity_usdt": round(tot_equity, 2),
                "cash_usdt": round(tot_cash, 2),
                "unrealized_pnl_usdt": round(tot_unrealized, 2),
                "realized_pnl_usdt": round(tot_realized, 2),
                "total_fees_usdt": round(tot_fees, 2),
                "total_return_pct": round(tot_ret, 2),
                "positions_count": tot_positions,
                "trades_count": tot_trades,
            },
        }


def create_crypto_paper_account(
    preset_id: str,
    name: Optional[str] = None,
    interval: str = "1h",
    leverage: float = 1.0,
    initial_usdt: float = 10000.0,
    account_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a brand-new isolated paper sub-account bound to a strategy instance."""
    if initial_usdt < 100:
        raise ValueError("初始资金至少 100 USDT")
    iv = (interval or "1h").lower().strip()
    if iv not in ("1h", "4h", "1d"):
        raise ValueError("K 线周期仅支持 1h / 4h / 1d")
    lev = max(0.1, min(5.0, float(leverage or 1.0)))

    with _LOCK:
        entries = _load_accounts_index_unlocked()
        existing_ids = {e["account_id"] for e in entries}
        if account_id:
            aid = _sanitize_account_id(account_id)
            if aid in existing_ids:
                raise ValueError(f"策略子账户 ID 已存在: {aid}")
        else:
            short_p = re.sub(r"[^a-zA-Z0-9]", "", preset_id)[:24] or "strat"
            aid = f"acct_{short_p}_{iv}_{uuid.uuid4().hex[:4]}"

        display_name = (name or "").strip() or f"{preset_id} · {iv.upper()}"
        entry = {
            "account_id": aid,
            "name": display_name,
            "preset_id": preset_id,
            "interval": iv,
            "leverage": lev,
            "initial_usdt": round(float(initial_usdt), 2),
            "created_at": _now_iso(),
        }
        entries.append(entry)
        _save_accounts_index_unlocked(entries)

        ledger = _default_ledger(initial_usdt)
        _save_ledger(ledger, account_id=aid)
        return {
            "account": entry,
            "summary": _compute_summary(ledger, {}, account_id=aid),
        }


_PRESET_SHORT_NAMES: Dict[str, str] = {
    "crypto_82694_qinyueyin": "琴月阴",
    "crypto_75107_xiangdongliu": "向东流",
    "crypto_94598_btc_surge": "BTC急涨小市值",
    "crypto_93514_unlock_short": "93514解锁长空",
    "crypto_93514_unlock_long_perponly": "93514解锁短多",
    "crypto_93514_supply_short": "93514流通量长空",
    "crypto_multifactor_long_short": "多因子多空",
    "crypto_btc_alpha_long": "BTC Alpha纯多",
}



_PRESET_ID_HINTS: List[tuple[str, tuple[str, ...]]] = [
    ("crypto_94598_btc_surge", ("crypto_94598_btc_surge", "94598", "btc急涨小市值", "btc_surge", "btcrollingsmallcap")),
    ("crypto_82694_qinyueyin", ("crypto_82694_qinyueyin", "82694", "琴月阴", "qinyueyin")),
    ("crypto_75107_xiangdongliu", ("crypto_75107_xiangdongliu", "75107", "向东流", "xiangdongliu")),
    ("crypto_93514_unlock_long_perponly", ("crypto_93514_unlock_long_perponly", "93514解锁短多", "unlock_long")),
    ("crypto_93514_supply_short", ("crypto_93514_supply_short", "93514流通量长空", "supply_short")),
    ("crypto_93514_unlock_short", ("crypto_93514_unlock_short", "93514解锁长空", "unlock_short", "93514")),
    ("crypto_multifactor_long_short", ("crypto_multifactor_long_short", "多因子多空", "multifactor_long_short")),
    ("crypto_btc_alpha_long", ("crypto_btc_alpha_long", "btc alpha纯多", "btc_alpha_long")),
]


def infer_preset_id_from_identity(
    account_id: Optional[str],
    name: Optional[str] = None,
    valid_presets: Optional[List[str]] = None,
) -> Optional[str]:
    """Infer an intended preset_id when account_id or display name explicitly references a known preset."""
    aid = str(account_id or "").strip().lower()
    nm = str(name or "").strip().lower()
    if valid_presets:
        for pid in valid_presets:
            pl = pid.lower()
            if aid == pl or pl in aid or pl in nm:
                return pid
    combined = f"{aid} {nm}"
    for pid, tokens in _PRESET_ID_HINTS:
        if valid_presets and pid not in valid_presets:
            continue
        if any(tok in combined for tok in tokens):
            return pid
    return None


def detect_account_preset_mismatch(
    account_id: Optional[str],
    name: Optional[str],
    actual_preset_id: Optional[str],
    valid_presets: Optional[List[str]] = None,
) -> Optional[str]:
    """Return expected_preset_id if a non-default account's ID/name explicitly names a different preset."""
    aid = _sanitize_account_id(account_id)
    if aid == "default":
        return None
    expected = infer_preset_id_from_identity(aid, name=name, valid_presets=valid_presets)
    if expected and actual_preset_id and expected != actual_preset_id:
        return expected
    return None


def get_crypto_paper_account_meta(account_id: str) -> Optional[Dict[str, Any]]:
    """Return the registered metadata entry for account_id from crypto_paper_accounts.json, or None."""
    aid = _sanitize_account_id(account_id)
    with _LOCK:
        entries = _load_accounts_index_unlocked()
        for ent in entries:
            if ent.get("account_id") == aid:
                return dict(ent)
    return None


def update_crypto_paper_account_meta(
    account_id: str,
    preset_id: Optional[str] = None,
    interval: Optional[str] = None,
    leverage: Optional[float] = None,
    name: Optional[str] = None,
) -> None:
    aid = _sanitize_account_id(account_id)
    with _LOCK:
        entries = _load_accounts_index_unlocked()
        changed = False
        for ent in entries:
            if ent.get("account_id") == aid:
                if preset_id:
                    ent["preset_id"] = preset_id
                    changed = True
                if interval:
                    ent["interval"] = interval.lower()
                    changed = True
                if leverage is not None:
                    ent["leverage"] = float(leverage)
                    changed = True
                if name:
                    ent["name"] = name.strip()
                    changed = True
                elif aid == "default" and str(ent.get("name") or "").startswith("默认策略账户"):
                    eff_pid = str(ent.get("preset_id") or "")
                    eff_iv = str(ent.get("interval") or "1h").upper()
                    short_label = _PRESET_SHORT_NAMES.get(eff_pid, eff_pid or "策略")
                    synced_name = f"默认策略账户 ({short_label} · {eff_iv})"
                    if ent.get("name") != synced_name:
                        ent["name"] = synced_name
                        changed = True
                break
        if changed:
            _save_accounts_index_unlocked(entries)


def delete_crypto_paper_account(account_id: str) -> Dict[str, Any]:
    """Delete an isolated strategy paper sub-account (cannot delete 'default')."""
    aid = _sanitize_account_id(account_id)
    if aid == "default":
        raise ValueError("默认策略账户不可删除，如需清空请使用「重置资金」")
    with _LOCK:
        entries = _load_accounts_index_unlocked()
        new_entries = [e for e in entries if e.get("account_id") != aid]
        if len(new_entries) == len(entries):
            raise ValueError(f"未找到策略子账户: {aid}")
        _save_accounts_index_unlocked(new_entries)
        p = _resolve_ledger_path(account_id=aid)
        p.unlink(missing_ok=True)
        return {"deleted": aid, "remaining": len(new_entries)}


def get_crypto_paper_summary(
    price_overrides: Optional[Dict[str, float]] = None,
    ledger_path: Optional[Path] = None,
    account_id: str = "default",
) -> Dict[str, Any]:
    aid = _sanitize_account_id(account_id)
    with _LOCK:
        ledger = _load_ledger(ledger_path=ledger_path, account_id=aid)
        open_syms = list(ledger.get("positions", {}).keys())
        prices = _mark_prices(open_syms, price_overrides=price_overrides)
        return _compute_summary(ledger, prices, account_id=aid)


def reset_crypto_paper_account(
    initial_usdt: float = 10000.0,
    ledger_path: Optional[Path] = None,
    account_id: str = "default",
) -> Dict[str, Any]:
    if initial_usdt < 100:
        raise ValueError("初始资金至少 100 USDT")
    aid = _sanitize_account_id(account_id)
    with _LOCK:
        ledger = _default_ledger(initial_usdt)
        _save_ledger(ledger, ledger_path=ledger_path, account_id=aid)
        return _compute_summary(ledger, {}, account_id=aid)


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
        total_abs = abs(old_qty) + abs(delta_qty)
        new_entry = (abs(old_qty) * old_entry + abs(delta_qty) * fill_price) / total_abs if total_abs > 0 else fill_price
    else:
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
    account_id: str = "default",
) -> Dict[str, Any]:
    """Place a single 24x7 Binance Crypto paper order inside an isolated strategy sub-account."""
    aid = _sanitize_account_id(account_id)
    q_sym = normalize_crypto_symbol(symbol)
    fill_price = float(price_override) if price_override and price_override > 0 else fetch_single_live_price(q_sym, market_type=market_type)
    eff_qty = float(qty) if qty and qty > 0 else (float(notional_usdt) / fill_price if notional_usdt and notional_usdt > 0 else 0.0)
    if eff_qty <= 0:
        raise ValueError("请指定大于 0 的下单金额 (notional_usdt) 或数量 (qty)")

    with _LOCK:
        ledger = _load_ledger(ledger_path=ledger_path, account_id=aid)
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
        _save_ledger(ledger, ledger_path=ledger_path, account_id=aid)
        open_syms = list(ledger.get("positions", {}).keys())
        prices = _mark_prices(open_syms, price_overrides={q_sym: fill_price})
        return {"trade": trade, "summary": _compute_summary(ledger, prices, account_id=aid)}


def rebalance_crypto_paper_to_weights(
    target_weights: Dict[str, float],
    market_type: str = "swap",
    leverage: float = 1.0,
    source_strategy: str = "crypto_multifactor",
    price_overrides: Optional[Dict[str, float]] = None,
    ledger_path: Optional[Path] = None,
    account_id: str = "default",
) -> Dict[str, Any]:
    """Rebalance a specific strategy's isolated 24x7 Crypto Paper sub-account to signed target weights."""
    aid = _sanitize_account_id(account_id)
    norm_targets: Dict[str, float] = {}
    for sym, w in target_weights.items():
        q_sym = normalize_crypto_symbol(sym)
        if q_sym and abs(float(w)) > 1e-6:
            norm_targets[q_sym] = float(w)

    if market_type == "spot" and any(w < 0 for w in norm_targets.values()):
        raise ValueError("目标权重包含做空腿（负权重），请使用 U 本位永续合约 (swap) 模式同步")

    with _LOCK:
        ledger = _load_ledger(ledger_path=ledger_path, account_id=aid)
        all_syms = sorted(set(ledger.get("positions", {}).keys()) | set(norm_targets.keys()))
        prices = _mark_prices(all_syms, price_overrides=price_overrides)
        pre_summary = _compute_summary(ledger, prices, account_id=aid)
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

        _save_ledger(ledger, ledger_path=ledger_path, account_id=aid)
        post_summary = _compute_summary(ledger, prices, account_id=aid)
        return {
            "account_id": aid,
            "executed_count": len(executed_trades),
            "executed_trades": executed_trades,
            "skipped_symbols": skipped,
            "summary": post_summary,
        }
