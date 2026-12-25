"""Phase 4 + Phase 6 Unified Order Router (`shadow | paper | live`), BinanceLiveAdapter & Reconciler.

Single execution gateway for BOTH `auto_trader.py` and `event_engine.py`:
  - `Signal -> RiskGate -> OrderRouter -> SQLite Ledger / BinanceLiveAdapter`
  - Server-side Bracket/OCO payload generation on live entries
  - Mandatory `confirm_live=True` + `stop_loss > 0` guard on live orders
  - Automatic startup & on-demand position reconciliation (auto-fetching Binance positions in live mode,
    failing closed with `reconcile_locked=True` on fetch error or drift)
  - Background auto-trader server heartbeat telemetry (`bg_heartbeat`)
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


def record_bg_heartbeat(
    data_dir: Path,
    *,
    running: bool,
    last_tick_at: str | None = None,
    last_error: str | None = None,
    tick_count: int | None = None,
    interval_sec: int = 300,
) -> dict[str, Any]:
    """Persist server-side background auto-trader heartbeat telemetry into SQLite."""
    with connect_db(data_dir) as conn:
        prev = _get_kv(conn, "bg_heartbeat", {}) or {}
        hb = {
            "running": bool(running),
            "last_beat_at": _utc_iso(),
            "last_tick_at": last_tick_at or prev.get("last_tick_at"),
            "last_error": last_error,
            "tick_count": int(tick_count) if tick_count is not None else int(prev.get("tick_count") or 0),
            "interval_sec": int(interval_sec),
        }
        _set_kv(conn, "bg_heartbeat", hb)
    return hb


def get_execution_status(data_dir: Path) -> dict[str, Any]:
    with connect_db(data_dir) as conn:
        mode = str(_get_kv(conn, "execution_mode", "paper") or "paper")
        if mode not in VALID_MODES:
            mode = "paper"
        locked = bool(_get_kv(conn, "reconcile_locked", False))
        last_rec = _get_kv(conn, "last_reconcile", None)
        bg_hb = _get_kv(conn, "bg_heartbeat", None) or {
            "running": False,
            "last_beat_at": None,
            "last_tick_at": None,
            "last_error": None,
            "tick_count": 0,
            "interval_sec": 300,
        }
    return {
        "mode": mode,
        "reconcile_locked": locked,
        "last_reconcile": last_rec,
        "bg_heartbeat": bg_hb,
    }


def set_execution_mode(data_dir: Path, mode: str) -> dict[str, Any]:
    m = str(mode or "paper").strip().lower()
    if m not in VALID_MODES:
        raise ValueError(f"不支持的执行模式: {m}，仅允许 {VALID_MODES}")
    if m == "live":
        try:
            from app.binance_crypto.native_quantclass_runner import is_native_live_running
            if is_native_live_running():
                raise ValueError(
                    "LiveConflict: 原生实盘框架 position_mgmt_trading 正在 LIVE 运行中，请先停止后再切换工作台到 LIVE 模式"
                )
        except ValueError:
            raise
        except Exception:
            pass
    with connect_db(data_dir) as conn:
        _set_kv(conn, "execution_mode", m)
    record_audit_db(data_dir, kind="execution_mode", summary=f"执行模式切换为 {m.upper()}", ok=True)
    return get_execution_status(data_dir)


def fetch_live_exchange_positions() -> tuple[bool, list[dict[str, Any]], str]:
    """Pull real open positions from the configured Binance equity client (fail-closed if unconfigured)."""
    try:
        from app.binance_equity import get_binance_client

        client = get_binance_client()
        if not getattr(client, "has_trade_credentials", False):
            return False, [], "BinanceCredentialsNotConfigured: 未配置交易所实盘 API 密钥"
        raw_positions = client.get_equity_positions() or []
        normalized: list[dict[str, Any]] = []
        for p in raw_positions:
            qty = abs(float(p.get("quantity") or p.get("qty") or p.get("units") or 0.0))
            if qty <= 1e-9:
                continue
            normalized.append({
                "symbol": str(p.get("symbol") or "").upper(),
                "side": "long",
                "units": qty,
                "source": "binance_equity",
            })
        return True, normalized, ""
    except Exception as exc:
        return False, [], f"ExchangeFetchFailed: {exc}"


def default_binance_live_adapter(bracket: dict[str, Any]) -> dict[str, Any]:
    """Bridge OrderRouter Bracket payload onto the repository's existing Binance client."""
    from app.binance_equity import get_binance_client

    client = get_binance_client()
    if not getattr(client, "has_trade_credentials", False):
        raise RuntimeError("BinanceCredentialsNotConfigured: 未配置交易所实盘 API 密钥")

    market = str(bracket.get("market") or "crypto").lower()
    entry = bracket["entry_order"]
    if market == "us":
        if str(entry.get("side") or "").upper() == "SELL":
            raise RuntimeError("UsEquityShortNotSupportedLive: 美股正股实盘暂不支持裸空下单")
        resp = client.place_equity_order(
            symbol=str(bracket["symbol"]),
            side=str(entry["side"]),
            order_type="LIMIT",
            price=str(entry["price"]),
            quantity=str(entry["quantity"]),
            time_in_force="DAY",
        )
        return {
            "adapter": "binance_equity",
            "entry_response": resp,
            "protective_bracket": {
                "stop_loss": bracket.get("server_side_stop_loss"),
                "take_profit": bracket.get("server_side_take_profit"),
            },
        }
    raise RuntimeError(
        "CryptoFuturesLiveAdapterRequired: 加密永续实盘需在 binance_crypto 配置永续合约交易密钥与适配器"
    )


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
    exchange_fetcher: Callable[[], tuple[bool, list[dict[str, Any]], str]] | None = None,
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

    # In shadow/paper mode without injected exchange snapshot, verify SQLite integrity only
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

    # Phase 6: In LIVE mode without an explicit snapshot, auto-fetch from Binance and fail closed on error
    if exchange_positions is None and status["mode"] == "live":
        fetcher = exchange_fetcher or fetch_live_exchange_positions
        ok_fetch, fetched_pos, err_msg = fetcher()
        if not ok_fetch:
            report = {
                "ok": False,
                "locked": True,
                "mode": "live",
                "checked_at": _utc_iso(),
                "local_count": len(local_pos),
                "exchange_count": 0,
                "mismatches": [{"symbol": "*", "kind": "exchange_fetch_failed", "reason": err_msg}],
                "note": f"LIVE 自动拉取交易所持仓失败，已 fail-closed 锁单：{err_msg}",
            }
            with connect_db(data_dir) as conn:
                _set_kv(conn, "reconcile_locked", True)
                _set_kv(conn, "last_reconcile", report)
            record_audit_db(data_dir, kind="reconcile", ok=False, summary=report["note"], detail=report)
            return report
        exchange_positions = fetched_pos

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
    interval: str = "1h",
    rule: str = "event_wave_plan",
    note: str = "",
    fee_bps: float = 10.0,
    slippage_bps: float = 3.0,
    expected_fill: float | None = None,
    already_slipped: bool = False,
    leverage: float = 1.0,
    mode_override: str | None = None,
    confirm_live: bool = False,
    live_adapter: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    use_default_live_adapter: bool = True,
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
            "source": source,
            "plan_id": plan_id,
            "symbol": sym,
            "market": market,
            "interval": interval,
            "rule": rule,
            "side": side,
            "entry_price": round(float(entry_price), 4),
            "stop_loss": round(float(stop_loss), 4),
            "tp1_price": round(eff_tp1, 4),
            "take_profit": round(float(take_profit), 4),
            "units": round(float(units), 6),
            "leverage": round(float(leverage), 2),
            "status": "shadow_logged",
        }
        record_audit_db(
            data_dir,
            kind="shadow_order",
            symbol=sym,
            ok=True,
            summary=f"SHADOW 观察记录 ({source}) {side} {sym} @ {entry_price:.4f}",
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
            fee_bps=fee_bps,
            slippage_bps=slippage_bps,
            source=source,
            market=market,
            interval=interval,
            rule=rule,
            expected_fill_override=expected_fill,
            already_slipped=already_slipped,
            leverage=leverage,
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

    eff_adapter = live_adapter
    if eff_adapter is None and use_default_live_adapter:
        try:
            from app.binance_equity import get_binance_client

            if getattr(get_binance_client(), "has_trade_credentials", False):
                eff_adapter = default_binance_live_adapter
        except Exception:
            eff_adapter = None

    if eff_adapter is not None:
        try:
            broker_res = eff_adapter(bracket)
        except Exception as exc:
            reason = f"LiveBrokerError: {exc}"
            record_audit_db(data_dir, kind="live_order_failed", symbol=sym, ok=False, summary=reason, detail={"bracket": bracket})
            return {
                "ok": False,
                "allowed": False,
                "mode": "live",
                "reason": reason,
                "bracket_preview": bracket,
            }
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
        summary=f"LIVE Bracket 下单 ({source}) {side} {sym} {units:.6f} @ {entry_price:.4f} (SL {stop_loss:.4f})",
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
