"""币安 24×7 美股代币化模拟盘撮合与实盘/模拟盘对账引擎。

特性:
- 虚拟 USDC 账户（默认 100,000 USDC），支持零佣金 + 真实/合成买卖价差 (bid/ask spread) + 滑点撮合
- 支持碎股下单（步长 0.0001），24×7 全天候连续成交（不受美股周末/盘后休市拦截）
- 自动映射底层美股代码与币安代币符号（如 NVDA ↔ NVDAB）
- 支持一键按组合目标权重调仓（直接对接 Position Mgmt v2.3.0 回测最新目标持仓）
- 支持自动交易日志与模拟盘/币安实盘成交回执对账闭环
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tivelo_market_us.rules import normalize_us_symbol

from app.binance_equity import get_binance_client
from app.binance_equity.auto_executor import get_auto_trade_logs
from app.binance_equity.tokenized_universe import resolve_token_symbol
from app.config import settings
from app.data_providers.us_market_provider import USMarketProvider

logger = logging.getLogger(__name__)


def _ledger_path(data_dir: Path | None = None) -> Path:
    base = data_dir if data_dir is not None else Path(settings.data_dir)
    d = base / "user_data"
    d.mkdir(parents=True, exist_ok=True)
    return d / "tokenized_paper.json"


def _default_ledger(initial_cash_usdc: float = 100_000.0) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    return {
        "account_name": "币安 24×7 美股代币模拟盘",
        "quote_asset": "USDC",
        "trading_hours": "24x7",
        "initial_cash_usdc": round(float(initial_cash_usdc), 2),
        "cash_usdc": round(float(initial_cash_usdc), 2),
        "realized_pnl_usdc": 0.0,
        "spread_bps": 5.0,
        "slippage_bps": 3.0,
        "fee_bps": 0.0,
        "positions": {},  # symbol -> {symbol, token_symbol, quantity, avg_cost, updated_at}
        "trades": [],     # newest first, capped at 500
        "created_at": now,
        "updated_at": now,
    }


def _load_ledger(data_dir: Path | None = None) -> dict[str, Any]:
    path = _ledger_path(data_dir)
    if not path.exists():
        data = _default_ledger()
        _save_ledger(data, data_dir)
        return data
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        data = _default_ledger()
        _save_ledger(data, data_dir)
        return data


def _save_ledger(data: dict[str, Any], data_dir: Path | None = None) -> None:
    data["updated_at"] = datetime.now(timezone.utc).isoformat()
    path = _ledger_path(data_dir)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def fetch_live_bid_ask(
    symbol: str,
    *,
    spread_bps: float = 5.0,
    price_override: float | None = None,
) -> dict[str, Any]:
    """获取美股代币实时买一/卖一盘口（优先币安 SAPI，失败回退 yfinance + 合成价差）。"""
    sym = normalize_us_symbol(symbol)
    tok = resolve_token_symbol(sym)
    half = max(0.0, float(spread_bps)) / 20000.0

    if price_override is not None and float(price_override) > 0:
        mid = float(price_override)
        return {
            "symbol": sym,
            "token_symbol": tok["token_symbol"],
            "bid": round(mid * (1.0 - half), 4),
            "ask": round(mid * (1.0 + half), 4),
            "mid": round(mid, 4),
            "spread_bps": round(float(spread_bps), 2),
            "source": "override",
        }

    # 1. 尝试币安 SAPI 实时盘口
    try:
        client = get_binance_client()
        if client.has_api_key and hasattr(client, "get_quote"):
            q = client.get_quote(sym)
            bid = float(q.get("bidPrice") or 0)
            ask = float(q.get("askPrice") or 0)
            if bid > 0 and ask > 0:
                mid = (bid + ask) / 2.0
                real_spread = ((ask - bid) / mid) * 10000.0 if mid > 0 else spread_bps
                return {
                    "symbol": sym,
                    "token_symbol": tok["token_symbol"],
                    "bid": round(bid, 4),
                    "ask": round(ask, 4),
                    "mid": round(mid, 4),
                    "spread_bps": round(real_spread, 2),
                    "source": "binance_sapi",
                }
    except Exception as exc:  # noqa: BLE001
        logger.debug("Binance SAPI quote fallback for %s: %s", sym, exc)

    # 2. 回退 yfinance 实时/最新收盘价 + 合成买卖价差
    try:
        provider = USMarketProvider()
        rows = provider.get_realtime([sym])
        if rows:
            px = float(rows[0].get("price") or rows[0].get("close") or rows[0].get("prev_close") or 0)
            if px > 0:
                return {
                    "symbol": sym,
                    "token_symbol": tok["token_symbol"],
                    "bid": round(px * (1.0 - half), 4),
                    "ask": round(px * (1.0 + half), 4),
                    "mid": round(px, 4),
                    "spread_bps": round(float(spread_bps), 2),
                    "source": "yfinance_synthetic_spread",
                }
    except Exception as exc:  # noqa: BLE001
        logger.warning("yfinance quote failed for %s: %s", sym, exc)

    raise ValueError(f"无法获取 {sym} 的实时报价，请检查标的代码或网络连接")


def get_tokenized_paper_account(
    *,
    data_dir: Path | None = None,
    price_overrides: dict[str, float] | None = None,
    refresh_quotes: bool = True,
) -> dict[str, Any]:
    """返回 24×7 美股代币模拟盘完整账户快照（实时估值、持仓明细、盈亏与成交台账）。"""
    ledger = _load_ledger(data_dir)
    positions_map: dict[str, dict[str, Any]] = ledger.get("positions") or {}
    spread_bps = float(ledger.get("spread_bps", 5.0))

    # 批量获取持仓实时价
    quote_map: dict[str, dict[str, Any]] = {}
    if refresh_quotes and positions_map:
        syms = list(positions_map.keys())
        overrides = price_overrides or {}
        missing = [s for s in syms if s not in overrides]
        if missing:
            try:
                rows = USMarketProvider().get_realtime(missing)
                for r in rows:
                    sym = str(r.get("symbol", "")).upper()
                    px = float(r.get("price") or r.get("close") or r.get("prev_close") or 0)
                    if sym and px > 0:
                        half = spread_bps / 20000.0
                        quote_map[sym] = {
                            "bid": round(px * (1.0 - half), 4),
                            "ask": round(px * (1.0 + half), 4),
                            "mid": round(px, 4),
                            "source": "yfinance",
                        }
            except Exception as exc:  # noqa: BLE001
                logger.warning("Batch realtime quote failed: %s", exc)
        for s, px in overrides.items():
            half = spread_bps / 20000.0
            quote_map[s.upper()] = {
                "bid": round(float(px) * (1.0 - half), 4),
                "ask": round(float(px) * (1.0 + half), 4),
                "mid": round(float(px), 4),
                "source": "override",
            }

    enriched_positions: list[dict[str, Any]] = []
    market_value_usdc = 0.0
    unrealized_pnl_usdc = 0.0

    for sym, pos in sorted(positions_map.items()):
        qty = float(pos.get("quantity", 0.0))
        if qty <= 1e-8:
            continue
        avg_cost = float(pos.get("avg_cost", 0.0))
        q = quote_map.get(sym)
        mark = float(q["mid"]) if q else avg_cost
        bid = float(q["bid"]) if q else mark
        ask = float(q["ask"]) if q else mark
        mv = qty * mark
        cost_basis = qty * avg_cost
        upnl = mv - cost_basis
        upnl_pct = (upnl / cost_basis * 100.0) if cost_basis > 1e-9 else 0.0
        market_value_usdc += mv
        unrealized_pnl_usdc += upnl
        enriched_positions.append({
            "symbol": sym,
            "token_symbol": pos.get("token_symbol") or resolve_token_symbol(sym)["token_symbol"],
            "quantity": round(qty, 6),
            "avg_cost": round(avg_cost, 4),
            "mark_price": round(mark, 4),
            "bid": round(bid, 4),
            "ask": round(ask, 4),
            "market_value_usdc": round(mv, 2),
            "unrealized_pnl_usdc": round(upnl, 2),
            "unrealized_pnl_pct": round(upnl_pct, 2),
            "trading_hours": "24x7",
            "quote_asset": "USDC",
        })

    cash = float(ledger.get("cash_usdc", 0.0))
    total_equity = cash + market_value_usdc
    initial_cash = float(ledger.get("initial_cash_usdc", 100_000.0))
    total_pnl = total_equity - initial_cash
    total_return_pct = (total_pnl / initial_cash * 100.0) if initial_cash > 1e-9 else 0.0

    for p in enriched_positions:
        p["weight_pct"] = round((p["market_value_usdc"] / total_equity * 100.0) if total_equity > 1e-9 else 0.0, 2)

    return {
        "account_name": ledger.get("account_name", "币安 24×7 美股代币模拟盘"),
        "quote_asset": "USDC",
        "trading_hours": "24x7",
        "initial_cash_usdc": round(initial_cash, 2),
        "cash_usdc": round(cash, 2),
        "market_value_usdc": round(market_value_usdc, 2),
        "total_equity_usdc": round(total_equity, 2),
        "realized_pnl_usdc": round(float(ledger.get("realized_pnl_usdc", 0.0)), 2),
        "unrealized_pnl_usdc": round(unrealized_pnl_usdc, 2),
        "total_pnl_usdc": round(total_pnl, 2),
        "total_return_pct": round(total_return_pct, 2),
        "spread_bps": spread_bps,
        "slippage_bps": float(ledger.get("slippage_bps", 3.0)),
        "fee_bps": float(ledger.get("fee_bps", 0.0)),
        "positions": enriched_positions,
        "trades": (ledger.get("trades") or [])[:100],
        "updated_at": ledger.get("updated_at"),
    }


def reset_tokenized_paper_account(
    *,
    initial_cash_usdc: float = 100_000.0,
    spread_bps: float = 5.0,
    slippage_bps: float = 3.0,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    ledger = _default_ledger(initial_cash_usdc=initial_cash_usdc)
    ledger["spread_bps"] = float(spread_bps)
    ledger["slippage_bps"] = float(slippage_bps)
    _save_ledger(ledger, data_dir)
    return get_tokenized_paper_account(data_dir=data_dir, refresh_quotes=False)


def place_tokenized_paper_order(
    *,
    symbol: str,
    side: str,
    notional_usdc: float | None = None,
    quantity: float | None = None,
    close_all: bool = False,
    reason: str = "manual",
    source: str = "manual",
    price_override: float | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """在 24×7 美股代币模拟盘按买卖价差+滑点即时撮合成交（支持碎股与 USDC 金额下单）。"""
    sym = normalize_us_symbol(symbol)
    side_u = side.strip().upper()
    if side_u not in ("BUY", "SELL"):
        raise ValueError("side 必须为 BUY 或 SELL")

    ledger = _load_ledger(data_dir)
    spread_bps = float(ledger.get("spread_bps", 5.0))
    slippage_bps = float(ledger.get("slippage_bps", 3.0))
    fee_bps = float(ledger.get("fee_bps", 0.0))

    quote = fetch_live_bid_ask(sym, spread_bps=spread_bps, price_override=price_override)
    tok_sym = quote["token_symbol"]

    positions: dict[str, dict[str, Any]] = ledger.setdefault("positions", {})
    existing = positions.get(sym)
    held_qty = float(existing["quantity"]) if existing else 0.0

    if side_u == "BUY":
        fill_price = round(quote["ask"] * (1.0 + slippage_bps / 10000.0), 4)
        if notional_usdc is not None and notional_usdc > 0:
            qty = round(float(notional_usdc) / fill_price, 6)
        elif quantity is not None and quantity > 0:
            qty = round(float(quantity), 6)
        else:
            raise ValueError("BUY 下单必须提供 notional_usdc 或 quantity")

        gross = qty * fill_price
        fee = gross * (fee_bps / 10000.0)
        total_cost = gross + fee
        if total_cost > float(ledger["cash_usdc"]) + 1e-6:
            raise ValueError(f"可用 USDC 余额不足（需要 {total_cost:.2f}，可用 {ledger['cash_usdc']:.2f}）")

        new_qty = held_qty + qty
        old_cost = held_qty * float(existing["avg_cost"]) if existing else 0.0
        new_avg = (old_cost + total_cost) / new_qty if new_qty > 0 else fill_price

        ledger["cash_usdc"] = round(float(ledger["cash_usdc"]) - total_cost, 2)
        positions[sym] = {
            "symbol": sym,
            "token_symbol": tok_sym,
            "quantity": round(new_qty, 6),
            "avg_cost": round(new_avg, 4),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        realized = 0.0
    else:
        if held_qty <= 1e-8:
            raise ValueError(f"当前未持有 {sym} ({tok_sym})，无法卖出")
        fill_price = round(quote["bid"] * (1.0 - slippage_bps / 10000.0), 4)
        if close_all:
            qty = held_qty
        elif quantity is not None and quantity > 0:
            qty = min(held_qty, round(float(quantity), 6))
        elif notional_usdc is not None and notional_usdc > 0:
            qty = min(held_qty, round(float(notional_usdc) / fill_price, 6))
        else:
            raise ValueError("SELL 下单必须提供 quantity、notional_usdc 或 close_all=True")

        gross = qty * fill_price
        fee = gross * (fee_bps / 10000.0)
        net_proceeds = gross - fee
        avg_cost = float(existing["avg_cost"])
        realized = net_proceeds - qty * avg_cost

        ledger["cash_usdc"] = round(float(ledger["cash_usdc"]) + net_proceeds, 2)
        ledger["realized_pnl_usdc"] = round(float(ledger.get("realized_pnl_usdc", 0.0)) + realized, 2)
        rem_qty = held_qty - qty
        if rem_qty <= 1e-6:
            positions.pop(sym, None)
        else:
            positions[sym]["quantity"] = round(rem_qty, 6)
            positions[sym]["updated_at"] = datetime.now(timezone.utc).isoformat()

    trade = {
        "order_id": f"TP-{uuid.uuid4().hex[:10].upper()}",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "symbol": sym,
        "token_symbol": tok_sym,
        "side": side_u,
        "quantity": round(qty, 6),
        "fill_price": fill_price,
        "notional_usdc": round(qty * fill_price, 2),
        "bid": quote["bid"],
        "ask": quote["ask"],
        "spread_bps": quote["spread_bps"],
        "slippage_bps": slippage_bps,
        "fee_usdc": round(fee, 4),
        "realized_pnl_usdc": round(realized, 2),
        "quote_source": quote["source"],
        "source": source,
        "reason": reason,
        "status": "PAPER_FILLED",
        "trading_hours": "24x7",
    }
    ledger.setdefault("trades", []).insert(0, trade)
    ledger["trades"] = ledger["trades"][:500]
    _save_ledger(ledger, data_dir)

    return {
        "status": "ok",
        "fill": trade,
        "account": get_tokenized_paper_account(
            data_dir=data_dir,
            price_overrides={sym: quote["mid"]} if price_override is not None else None,
            refresh_quotes=price_override is None,
        ),
    }


def rebalance_tokenized_paper(
    *,
    targets: list[dict[str, Any]],
    reason: str = "position_mgmt_rebalance",
    price_overrides: dict[str, float] | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """按目标权重列表一键调仓 24×7 美股代币模拟盘（先卖后买，自动碎股成交）。"""
    acct = get_tokenized_paper_account(
        data_dir=data_dir,
        price_overrides=price_overrides,
        refresh_quotes=price_overrides is None,
    )
    total_equity = float(acct["total_equity_usdc"])
    if total_equity <= 10.0:
        raise ValueError("模拟盘总权益不足，请先重置或补充 USDC 本金")

    target_weights: dict[str, float] = {}
    for t in targets:
        sym = normalize_us_symbol(str(t.get("symbol", "")))
        w = max(0.0, float(t.get("weight_pct", 0.0))) / 100.0
        if sym and w > 0:
            target_weights[sym] = target_weights.get(sym, 0.0) + w

    # 若权重之和 > 1.0 则归一化
    w_sum = sum(target_weights.values())
    if w_sum > 1.0:
        target_weights = {k: v / w_sum for k, v in target_weights.items()}

    cur_pos = {p["symbol"]: p for p in acct["positions"]}
    fills: list[dict[str, Any]] = []
    overrides = {k.upper(): v for k, v in (price_overrides or {}).items()}

    # 1. 先卖出不在目标列表或超配的标的
    for sym, pos in list(cur_pos.items()):
        target_val = target_weights.get(sym, 0.0) * total_equity
        cur_val = float(pos["market_value_usdc"])
        if target_val <= 1.0:
            res = place_tokenized_paper_order(
                symbol=sym,
                side="SELL",
                close_all=True,
                reason=reason,
                source="rebalance",
                price_override=overrides.get(sym),
                data_dir=data_dir,
            )
            fills.append(res["fill"])
        elif cur_val - target_val > 10.0:
            res = place_tokenized_paper_order(
                symbol=sym,
                side="SELL",
                notional_usdc=cur_val - target_val,
                reason=reason,
                source="rebalance",
                price_override=overrides.get(sym),
                data_dir=data_dir,
            )
            fills.append(res["fill"])

    # 2. 再买入低配或新增的目标标的
    for sym, w in target_weights.items():
        # 读取最新现金与持仓
        latest = _load_ledger(data_dir)
        cash_avail = float(latest["cash_usdc"])
        cur_mv = float(cur_pos[sym]["market_value_usdc"]) if sym in cur_pos else 0.0
        target_val = w * total_equity
        need = target_val - cur_mv
        if need > 10.0 and cash_avail > 10.0:
            buy_amt = min(need, cash_avail * 0.998)
            if buy_amt >= 5.0:
                res = place_tokenized_paper_order(
                    symbol=sym,
                    side="BUY",
                    notional_usdc=buy_amt,
                    reason=reason,
                    source="rebalance",
                    price_override=overrides.get(sym),
                    data_dir=data_dir,
                )
                fills.append(res["fill"])

    final_acct = get_tokenized_paper_account(
        data_dir=data_dir,
        price_overrides=overrides or None,
        refresh_quotes=not bool(overrides),
    )
    return {
        "status": "ok",
        "fills_count": len(fills),
        "fills": fills,
        "account": final_acct,
    }


def reconcile_auto_trade_fills(*, data_dir: Path | None = None) -> dict[str, Any]:
    """对账闭环：核对自动交易日志与 24×7 模拟盘/币安实盘订单成交状态。"""
    logs = get_auto_trade_logs(limit=50)
    ledger = _load_ledger(data_dir)
    paper_trades = ledger.get("trades") or []

    # 如已配置币安实盘凭据，拉取近期实盘订单用于对账
    live_orders: dict[str, dict[str, Any]] = {}
    live_checked = False
    try:
        client = get_binance_client()
        if client.has_trade_credentials:
            resp = client.get_order_history(limit=50)
            rows = resp if isinstance(resp, list) else (resp or {}).get("orders") or []
            for o in rows:
                cid = str(o.get("clientOrderId") or o.get("orderId") or "")
                if cid:
                    live_orders[cid] = o
            live_checked = True
    except Exception as exc:  # noqa: BLE001
        logger.debug("Live order reconciliation skipped: %s", exc)

    matched_live = 0
    matched_paper = 0
    dry_run_only = 0
    records: list[dict[str, Any]] = []

    for log in logs:
        cid = str(log.get("client_order_id") or "")
        sym = str(log.get("symbol") or "").upper()
        side = str(log.get("side") or "").upper()
        status = str(log.get("status") or "")
        if cid and cid in live_orders:
            lo = live_orders[cid]
            matched_live += 1
            rec_status = f"LIVE_{lo.get('status', 'FILLED')}"
        elif any(t.get("symbol") == sym and t.get("side") == side for t in paper_trades[:50]):
            matched_paper += 1
            rec_status = "PAPER_MATCHED"
        else:
            dry_run_only += 1
            rec_status = "DRY_RUN_LOGGED" if "DRY" in status.upper() else (status or "PENDING")

        records.append({
            "timestamp": log.get("timestamp"),
            "symbol": sym,
            "token_symbol": resolve_token_symbol(sym)["token_symbol"] if sym else "",
            "side": side,
            "notional_usd": log.get("notional_usd"),
            "client_order_id": cid,
            "reconcile_status": rec_status,
        })

    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "live_binance_checked": live_checked,
        "total_auto_logs": len(logs),
        "matched_live": matched_live,
        "matched_paper": matched_paper,
        "dry_run_or_pending": dry_run_only,
        "paper_trade_count": len(paper_trades),
        "records": records[:30],
    }
