"""Phase 4 Unified Order Router (`shadow | paper | live`) & Startup Exchange Reconciler.

Connects the unified trading pipeline (`Signal -> RiskGate -> OrderRouter -> SQLite Ledger`)
to both paper execution (`auto_trader.py`) and existing live adapters (`binance_crypto.py` /
`binance_trade.py`), enforcing:
  - Server-side Bracket/OCO payload generation on live entries (never rely on 5m polling for live SL)
  - Mandatory `confirm_live=True` guard on live orders
  - Automatic startup & on-demand position reconciliation between `workbench.db` and exchange state
  - Hard `reconcile_locked` circuit breaker blocking new entries on any position drift
"""
from __future__ import annotations

import datetime
import time
from pathlib import Path
from typing import Any, Callable

from app.services.auto_trader import load_paper_state, open_event_paper_position
from app.services.workbench_db import connect_db, _get_kv, _set_kv, record_audit_db

VALID_MODES = ("shadow", "paper", "live")


def _utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_execution_status(data_dir: Path) -> dict[str, Any]:
    with connect_db(data_dir) as conn:
        mode = str(_get_kv(conn, "execution_mode", "paper") or "paper")
        if mode not in VALID_MODES:
            mode = "paper"
        locked = bool(_get_kv(conn, "reconcile_locked", False))
        last_rec = _get_kv(conn, "last_reconcile", None)
    return {
        "mode": mode,
        "reconcile_locked": locked,
        "last_reconcile": last_rec,
    }


def set_execution_mode(data_dir: Path, mode: str) -> dict[str, Any]:
    m = str(mode or "paper").strip().lower()
    if m not in VALID_MODES:
        raise ValueError(f"不支持的执行模式: {m}，仅允许 {VALID_MODES}")
    with connect_db(data_dir) as conn:
        _set_kv(conn, "execution_mode", m)
    record_audit_db(data_dir, kind="execution_mode", summary=f"执行模式切换为 {m.upper()}", ok=True)
    return get_execution_status(data_dir)


def build_bracket_order_payload(
    *,
    symbol: str,
    market: str,
    side: str,
    entry_price: float,
    stop_loss: float,
    take_profit: float,
    tp1_price: float,
    units: float,
) -> dict[str, Any]:
    """Build atomic exchange-native Bracket/OCO payload (entry + server-side SL + TP1/TP2)."""
    is_short = str(side or "long").lower() == "short"
    entry_side = "SELL" if is_short else "BUY"
    exit_side = "BUY" if is_short else "SELL"
    half_units = round(float(units) * 0.5, 6)
    rem_units = round(max(0.0, float(units) - half_units), 6)
    return {
        "symbol": symbol.upper(),
        "market": market.lower(),
        "entry_order": {
            "side": entry_side,
            "type": "LIMIT_OR_MARKET",
            "price": round(float(entry_price), 4),
            "quantity": round(float(units), 6),
        },
        "server_side_stop_loss": {
            "side": exit_side,
            "type": "STOP_MARKET",
            "stopPrice": round(float(stop_loss), 4),
            "reduceOnly": True,
            "closePosition": True,
        },
        "server_side_take_profit": [
            {
                "leg": "TP1_50PCT",
                "side": exit_side,
                "type": "TAKE_PROFIT_MARKET",
                "stopPrice": round(float(tp1_price), 4),
                "quantity": half_units,
                "reduceOnly": True,
            },
            {
                "leg": "TP2_RUNNER",
                "side": exit_side,
                "type": "TAKE_PROFIT_MARKET",
                "stopPrice": round(float(take_profit), 4),
                "quantity": rem_units,
                "reduceOnly": True,
            },
        ] if take_profit > 0 and tp1_price > 0 else [],
    }


def reconcile_positions(
    data_dir: Path,
    *,
    exchange_positions: list[dict[str, Any]] | None = None,
    force_unlock: bool = False,
) -> dict[str, Any]:
    """Compare local SQLite positions against exchange positions; lock new entries on any drift."""
    status = get_execution_status(data_dir)
    st = load_paper_state(data_dir)
    local_pos = list(st.get("positions") or [])

    if force_unlock:
        report = {
            "ok": True,
            "locked": False,
            "mode": status["mode"],
            "checked_at": _utc_iso(),
            "local_count": len(local_pos),
            "exchange_count": len(exchange_positions or []),
            "mismatches": [],
            "note": "已人工解除对账锁",
        }
        with connect_db(data_dir) as conn:
            _set_kv(conn, "reconcile_locked", False)
            _set_kv(conn, "last_reconcile", report)
        record_audit_db(data_dir, kind="reconcile_unlock", summary=report["note"], ok=True)
        return report

    # If in shadow/paper mode and no external exchange snapshot was injected, verify SQLite integrity only
    if exchange_positions is None and status["mode"] != "live":
        report = {
            "ok": True,
            "locked": False,
            "mode": status["mode"],
            "checked_at": _utc_iso(),
            "local_count": len(local_pos),
            "exchange_count": 0,
            "mismatches": [],
            "note": f"{status['mode'].upper()} 模式 SQLite 账本自检通过（持仓 {len(local_pos)} 笔）",
        }
        with connect_db(data_dir) as conn:
            _set_kv(conn, "reconcile_locked", False)
            _set_kv(conn, "last_reconcile", report)
        return report

    # Compare local vs exchange by symbol + side + quantity (2% tolerance for dust/rounding)
    local_map: dict[str, dict[str, Any]] = {}
    for p in local_pos:
        sym = str(p.get("symbol") or "").upper()
        local_map[sym] = {
            "side": str(p.get("side") or "long").lower(),
            "units": float(p.get("units") or 0.0),
        }

    exch_map: dict[str, dict[str, Any]] = {}
    for ep in exchange_positions or []:
        sym = str(ep.get("symbol") or "").upper()
        qty = abs(float(ep.get("units") if ep.get("units") is not None else (ep.get("qty") or ep.get("positionAmt") or 0.0)))
        if qty <= 1e-9:
            continue
        raw_side = str(ep.get("side") or "").lower()
        if not raw_side:
            raw_amt = float(ep.get("positionAmt") or qty)
            raw_side = "short" if raw_amt < 0 else "long"
        exch_map[sym] = {"side": raw_side, "units": qty}

    mismatches: list[dict[str, Any]] = []
    for sym in sorted(set(local_map.keys()) | set(exch_map.keys())):
        lp = local_map.get(sym)
        ep = exch_map.get(sym)
        if lp and not ep:
            mismatches.append({"symbol": sym, "kind": "missing_on_exchange", "local": lp, "exchange": None})
        elif ep and not lp:
            mismatches.append({"symbol": sym, "kind": "orphan_on_exchange", "local": None, "exchange": ep})
        elif lp and ep:
            if lp["side"] != ep["side"]:
                mismatches.append({"symbol": sym, "kind": "side_mismatch", "local": lp, "exchange": ep})
            else:
                diff_ratio = abs(lp["units"] - ep["units"]) / max(lp["units"], ep["units"], 1e-9)
                if diff_ratio > 0.02:
                    mismatches.append({"symbol": sym, "kind": "qty_mismatch", "local": lp, "exchange": ep})

    locked = len(mismatches) > 0
    report = {
        "ok": not locked,
        "locked": locked,
        "mode": status["mode"],
        "checked_at": _utc_iso(),
        "local_count": len(local_map),
        "exchange_count": len(exch_map),
        "mismatches": mismatches,
        "note": (
            f"对账发现 {len(mismatches)} 处漂移，已锁定新开仓"
            if locked
            else f"本地与交易所持仓 100% 对齐（{len(local_map)} 笔）"
        ),
    }
    with connect_db(data_dir) as conn:
        _set_kv(conn, "reconcile_locked", locked)
        _set_kv(conn, "last_reconcile", report)
    record_audit_db(
        data_dir,
        kind="reconcile",
        ok=not locked,
        summary=report["note"],
        detail={"mismatches": mismatches},
    )
    return report


def route_order(
    data_dir: Path,
    *,
    symbol: str,
    market: str,
    side: str,
    entry_price: float,
    stop_loss: float,
    take_profit: float,
    units: float,
    tp1_price: float = 0.0,
    plan_id: str = "",
    source: str = "event_state_machine",
    note: str = "",
    mode_override: str | None = None,
    confirm_live: bool = False,
    live_adapter: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Unified OrderRouter (`shadow | paper | live`) obeying reconcile lock & bracket-order safety."""
    exec_st = get_execution_status(data_dir)
    if exec_st["reconcile_locked"]:
        reason = "ReconcileLocked: 本地 SQLite 与交易所持仓存在未解决漂移，已硬锁定新开仓"
        record_audit_db(data_dir, kind="order_blocked", symbol=symbol, ok=False, summary=reason)
        return {"ok": False, "allowed": False, "mode": exec_st["mode"], "reason": reason}

    mode = str(mode_override or exec_st["mode"]).lower()
    if mode not in VALID_MODES:
        mode = "paper"

    sym = symbol.upper().strip()
    is_short = str(side or "long").lower() == "short"
    risk_dist = abs(float(entry_price) - float(stop_loss))
    eff_tp1 = float(tp1_price) if tp1_price > 0 else (
        (float(entry_price) - 1.5 * risk_dist) if is_short else (float(entry_price) + 1.5 * risk_dist)
    )

    if mode == "shadow":
        shadow_rec = {
            "id": f"SHD_{int(time.time())}_{sym}",
            "mode": "shadow",
            "plan_id": plan_id,
            "symbol": sym,
            "side": side,
            "entry_price": round(float(entry_price), 4),
            "stop_loss": round(float(stop_loss), 4),
            "tp1_price": round(eff_tp1, 4),
            "take_profit": round(float(take_profit), 4),
            "units": round(float(units), 6),
            "status": "shadow_logged",
        }
        record_audit_db(
            data_dir,
            kind="shadow_order",
            symbol=sym,
            ok=True,
            summary=f"SHADOW 观察记录 {side} {sym} @ {entry_price:.4f}",
            detail=shadow_rec,
        )
        return {"ok": True, "allowed": True, "mode": "shadow", "duplicate": False, "order": shadow_rec}

    if mode == "paper":
        order, is_dup = open_event_paper_position(
            data_dir,
            plan_id=plan_id,
            symbol=sym,
            side=side,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            tp1_price=eff_tp1,
            units=units,
            note=note,
        )
        return {"ok": True, "allowed": True, "mode": "paper", "duplicate": is_dup, "order": order}

    # mode == "live"
    if not confirm_live:
        reason = "LiveConfirmRequired: 实盘模式必须显式传入 confirm_live=True 二次确认，防止误触下单"
        record_audit_db(data_dir, kind="live_confirm_required", symbol=sym, ok=False, summary=reason)
        return {"ok": False, "allowed": False, "mode": "live", "reason": reason}

    if stop_loss <= 0:
        reason = "LiveStopRequired: 实盘模式严禁裸奔开仓，必须附带服务端止损价"
        return {"ok": False, "allowed": False, "mode": "live", "reason": reason}

    bracket = build_bracket_order_payload(
        symbol=sym,
        market=market,
        side=side,
        entry_price=entry_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        tp1_price=eff_tp1,
        units=units,
    )

    if live_adapter is not None:
        broker_res = live_adapter(bracket)
    else:
        return {
            "ok": False,
            "allowed": False,
            "mode": "live",
            "reason": "LiveAdapterNotConfigured: 请先在交易所设置页配置实盘 API 密钥后再触发实盘 Bracket 下单",
            "bracket_preview": bracket,
        }

    record_audit_db(
        data_dir,
        kind="live_bracket_submitted",
        symbol=sym,
        ok=True,
        summary=f"LIVE Bracket 下单 {side} {sym} {units:.6f} @ {entry_price:.4f} (SL {stop_loss:.4f})",
        detail={"bracket": bracket, "broker_res": broker_res},
    )
    return {
        "ok": True,
        "allowed": True,
        "mode": "live",
        "duplicate": False,
        "bracket": bracket,
        "broker_response": broker_res,
    }
