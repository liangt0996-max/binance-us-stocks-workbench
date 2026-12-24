"""Mode A Pure-Code Autonomous Paper Trading Engine (Zero AI Calls).

Reads the promoted champion rule from `data/governance/playbook.json`, evaluates
strictly causal next-bar signals (`sig[-2]`) on fresh OHLCV bars, enforces P0
deterministic risk gate + 4 kill switches, manages an independent paper ledger
(`data/governance/auto_paper_state.json`), and logs MAE/MFE trade autopsies on exit.
"""
from __future__ import annotations

import datetime
import json
import time
from pathlib import Path
from typing import Any

from app.services.risk_gate import (
    DEFAULT_LIMITS,
    drawdown_brake,
    evaluate_kill_switches,
    evaluate_pre_trade,
    evaluate_trade_autopsy,
)
from app.services.trial_governance import generate_rule_signals

ALLOWED_RULES = ("trend50", "trend50_vol_filter", "ema_cross", "snapback")

DEFAULT_PLAYBOOK: dict[str, Any] = {
    "enabled": False,
    "mode": "paper",
    "symbol": "BTCUSDT",
    "market": "crypto",
    "interval": "1h",
    "champion_rule": "trend50",
    "stop_atr_mult": 2.0,
    "risk_per_trade": 0.005,
    "fee_bps": 10.0,
    "max_spread_bps": 25.0,
    "poll_interval_sec": 300,
    "updated_at": "",
    "last_promotion_at": None,
    "promotions_this_week": 0,
}

DEFAULT_PAPER_STATE: dict[str, Any] = {
    "initial_equity": 100000.0,
    "cash": 100000.0,
    "equity": 100000.0,
    "peak_equity": 100000.0,
    "day_date": "",
    "day_start_equity": 100000.0,
    "position": None,
    "positions": [],
    "orders": [],
    "closed_trades": [],
    "last_heartbeat_ts": 0.0,
    "last_tick_at": None,
    "last_action": "IDLE",
    "last_action_note": "尚未执行自动交易 Tick",
    "last_risk_verdict": None,
    "tick_count": 0,
}


def _gov_dir(data_dir: Path) -> Path:
    d = data_dir / "governance"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _playbook_path(data_dir: Path) -> Path:
    return _gov_dir(data_dir) / "playbook.json"


def _state_path(data_dir: Path) -> Path:
    return _gov_dir(data_dir) / "auto_paper_state.json"


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _utc_day() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")


def load_playbook(data_dir: Path) -> dict[str, Any]:
    path = _playbook_path(data_dir)
    if not path.exists():
        pb = {**DEFAULT_PLAYBOOK, "updated_at": _utc_iso()}
        _atomic_write_json(path, pb)
        return pb
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {**DEFAULT_PLAYBOOK, **(raw if isinstance(raw, dict) else {})}
    except Exception:
        return {**DEFAULT_PLAYBOOK, "updated_at": _utc_iso()}


def save_playbook(data_dir: Path, patch: dict[str, Any]) -> dict[str, Any]:
    pb = load_playbook(data_dir)
    if "enabled" in patch:
        pb["enabled"] = bool(patch["enabled"])
    if "symbol" in patch and str(patch["symbol"]).strip():
        pb["symbol"] = str(patch["symbol"]).strip().upper()
    if "market" in patch and str(patch["market"]).strip():
        pb["market"] = str(patch["market"]).strip().lower()
    if "interval" in patch and str(patch["interval"]).strip():
        pb["interval"] = str(patch["interval"]).strip()
    if "champion_rule" in patch:
        rule = str(patch["champion_rule"]).strip()
        if rule not in ALLOWED_RULES:
            raise ValueError(f"不支持的策略规则: {rule}，仅允许 {ALLOWED_RULES}")
        pb["champion_rule"] = rule
    if "stop_atr_mult" in patch:
        pb["stop_atr_mult"] = round(min(6.0, max(0.8, float(patch["stop_atr_mult"]))), 2)
    if "fee_bps" in patch:
        pb["fee_bps"] = round(min(100.0, max(0.0, float(patch["fee_bps"]))), 2)
    if "poll_interval_sec" in patch:
        pb["poll_interval_sec"] = int(min(3600, max(30, int(patch["poll_interval_sec"]))))
    if "promotions_this_week" in patch:
        pb["promotions_this_week"] = max(0, int(patch["promotions_this_week"]))
    if "last_promotion_at" in patch:
        pb["last_promotion_at"] = patch["last_promotion_at"]
    # Hard risk ceilings remain locked to risk_gate.DEFAULT_LIMITS (cannot be relaxed by UI/AI)
    pb["risk_per_trade"] = DEFAULT_LIMITS["risk_per_trade"]
    pb["max_spread_bps"] = DEFAULT_LIMITS["max_spread_bps"]
    pb["mode"] = "paper"
    pb["updated_at"] = _utc_iso()
    _atomic_write_json(_playbook_path(data_dir), pb)
    return pb


def _normalize_position(raw: dict[str, Any]) -> dict[str, Any]:
    entry = float(raw.get("entry_price") or 0.0)
    units = float(raw.get("units") if raw.get("units") is not None else (raw.get("qty") or 0.0))
    stop = float(raw.get("stop_loss") if raw.get("stop_loss") is not None else (raw.get("stop_price") or 0.0))
    tp = float(raw.get("take_profit") if raw.get("take_profit") is not None else (raw.get("take_profit_price") or 0.0))
    notional = float(raw.get("notional") or (entry * units))
    return {
        "id": str(raw.get("id") or f"POS_{raw.get('symbol', 'UNK')}"),
        "source": str(raw.get("source") or "auto_trader"),
        "plan_id": str(raw.get("plan_id") or ""),
        "symbol": str(raw.get("symbol") or "").upper(),
        "interval": str(raw.get("interval") or "1h"),
        "rule": str(raw.get("rule") or raw.get("source") or "event_state_machine"),
        "side": "short" if str(raw.get("side") or "long").lower() == "short" else "long",
        "entry_price": round(entry, 4),
        "stop_loss": round(stop, 4),
        "take_profit": round(tp, 4),
        "units": round(units, 6),
        "notional": round(notional, 2),
        "entry_fee": round(float(raw.get("entry_fee") or 0.0), 4),
        "best_price": round(float(raw.get("best_price") or entry), 4),
        "worst_price": round(float(raw.get("worst_price") or entry), 4),
        "opened_at": raw.get("opened_at") or _utc_iso(),
        "note": str(raw.get("note") or ""),
    }


def _sync_positions_container(st: dict[str, Any], *, migrate_legacy: bool = False) -> dict[str, Any]:
    raw_list = list(st.get("positions") or [])
    legacy = st.get("position")
    if migrate_legacy and isinstance(legacy, dict) and not raw_list:
        raw_list = [legacy]
    normalized = [_normalize_position(p) for p in raw_list if isinstance(p, dict) and float(p.get("units") or p.get("qty") or 0.0) > 0]
    st["positions"] = normalized
    st["position"] = normalized[0] if normalized else None
    st.setdefault("orders", [])
    return st


def load_paper_state(data_dir: Path) -> dict[str, Any]:
    path = _state_path(data_dir)
    if not path.exists():
        st = _sync_positions_container({**DEFAULT_PAPER_STATE, "day_date": _utc_day()})
        _atomic_write_json(path, st)
        return st
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        has_plural = isinstance(raw, dict) and ("positions" in raw)
        return _sync_positions_container(
            {**DEFAULT_PAPER_STATE, **(raw if isinstance(raw, dict) else {})},
            migrate_legacy=not has_plural,
        )
    except Exception:
        return _sync_positions_container({**DEFAULT_PAPER_STATE, "day_date": _utc_day()})


def open_event_paper_position(
    data_dir: Path,
    *,
    plan_id: str,
    symbol: str,
    side: str,
    entry_price: float,
    stop_loss: float,
    take_profit: float,
    units: float,
    note: str = "",
    fee_bps: float = 10.0,
) -> tuple[dict[str, Any], bool]:
    """Atomically record an event wave-plan position into the unified paper ledger."""
    st = load_paper_state(data_dir)
    sym = symbol.upper().strip()
    existing_orders = list(st.get("orders") or [])
    if plan_id and any(str(o.get("plan_id") or "") == plan_id for o in existing_orders):
        for p in st["positions"]:
            if p.get("plan_id") == plan_id:
                return p, True
        return existing_orders[-1], True

    now_ts = time.time()
    fee_rate = float(fee_bps) / 1e4
    cash = float(st.get("cash") or 0.0)
    raw_notional = float(units) * float(entry_price)
    capped_notional = min(raw_notional, max(0.0, cash * 0.95)) if cash > 0 else raw_notional
    final_units = (capped_notional / float(entry_price)) if entry_price > 0 else float(units)
    entry_fee = capped_notional * fee_rate
    st["cash"] = round(max(0.0, cash - capped_notional - entry_fee), 2)

    entry = _normalize_position({
        "id": f"EVP_{int(now_ts)}_{sym}",
        "source": "event_state_machine",
        "plan_id": plan_id,
        "symbol": sym,
        "interval": "1h",
        "rule": "event_wave_plan",
        "side": side,
        "entry_price": entry_price,
        "stop_loss": stop_loss,
        "take_profit": take_profit,
        "units": final_units,
        "notional": capped_notional,
        "entry_fee": entry_fee,
        "best_price": entry_price,
        "worst_price": entry_price,
        "opened_at": _utc_iso(),
        "note": note,
    })
    st["positions"].append(entry)
    st["orders"].append({**entry, "status": "open"})
    st["orders"] = st["orders"][-200:]
    st["last_action"] = "EVENT_OPENED"
    st["last_action_note"] = (
        f"事件计划入模拟盘：{entry['side']} {sym} {entry['units']:.4f} @ {entry['entry_price']:.4f} "
        f"(SL {entry['stop_loss']:.4f} / TP {entry['take_profit']:.4f})"
    )
    _sync_positions_container(st)
    _atomic_write_json(_state_path(data_dir), st)
    return entry, False


def reset_paper_state(data_dir: Path, initial_equity: float = 100000.0) -> dict[str, Any]:
    eq = max(1000.0, float(initial_equity))
    st = {
        **DEFAULT_PAPER_STATE,
        "initial_equity": eq,
        "cash": eq,
        "equity": eq,
        "peak_equity": eq,
        "day_date": _utc_day(),
        "day_start_equity": eq,
        "last_action": "RESET",
        "last_action_note": f"模拟盘已重置为 ${eq:,.2f}（trials.csv 试验账本保持只增不删）",
    }
    _atomic_write_json(_state_path(data_dir), st)
    return st


def _calc_atr(bars: list[dict[str, Any]], period: int = 14) -> float:
    if len(bars) < 2:
        return 0.0
    trs: list[float] = []
    for i in range(1, len(bars)):
        h = float(bars[i]["high"])
        l = float(bars[i]["low"])
        pc = float(bars[i - 1]["close"])
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    window = trs[-period:] if len(trs) >= period else trs
    return sum(window) / max(len(window), 1)


def build_state_summary(data_dir: Path) -> dict[str, Any]:
    pb = load_playbook(data_dir)
    st = load_paper_state(data_dir)
    equity = float(st.get("equity") or 100000.0)
    peak = max(float(st.get("peak_equity") or equity), equity, 1e-9)
    dd = max(0.0, 1.0 - equity / peak)
    scale, brake_label = drawdown_brake(dd)
    day_start = float(st.get("day_start_equity") or equity)
    day_pnl_pct = (equity - day_start) / max(day_start, 1e-9)
    last_hb = float(st.get("last_heartbeat_ts") or 0.0)
    silent_min = ((time.time() - last_hb) / 60.0) if last_hb > 0 else 0.0
    switches = evaluate_kill_switches(
        day_pnl_pct=day_pnl_pct,
        silent_minutes=silent_min,
        promotions_this_week=int(pb.get("promotions_this_week") or 0),
    )
    tripped = [s for s in switches if s["tripped"]]
    return {
        **st,
        "drawdown_pct": round(dd * 100.0, 2),
        "brake_scale": scale,
        "brake_label": brake_label,
        "day_pnl_pct": round(day_pnl_pct * 100.0, 2),
        "total_return_pct": round(((equity / max(float(st.get("initial_equity") or 100000.0), 1e-9)) - 1.0) * 100.0, 2),
        "kill_switches": switches,
        "tripped_count": len(tripped),
        "trading_allowed": bool(scale > 0.0 and len(tripped) == 0),
    }


def run_auto_paper_tick(
    data_dir: Path,
    bars: list[dict[str, Any]],
    *,
    symbol: str | None = None,
    spread_bps: float = 2.0,
    data_age_ms: float = 200.0,
) -> dict[str, Any]:
    """Execute one pure-code deterministic paper tick across all open positions for `symbol`."""
    pb = load_playbook(data_dir)
    st = load_paper_state(data_dir)
    tick_sym = (symbol or pb["symbol"]).upper().strip()
    now_ts = time.time()
    today = _utc_day()

    if len(bars) < 60:
        raise ValueError(f"可用 K 线不足（仅 {len(bars)} 根，至少需要 60 根）")

    # Roll daily PnL anchor at UTC midnight
    if st.get("day_date") != today:
        st["day_date"] = today
        st["day_start_equity"] = float(st.get("equity") or 100000.0)

    last_bar = bars[-1]
    last_close = float(last_bar["close"])
    last_high = float(last_bar["high"])
    last_low = float(last_bar["low"])
    atr = _calc_atr(bars, 14)
    if atr <= 0:
        atr = last_close * 0.015

    # Strictly causal signal: use previous closed bar's signal (shift 1)
    sig_series = generate_rule_signals(bars, pb["champion_rule"])
    target_sig = int(sig_series[-2]) if len(sig_series) >= 2 else 0

    fee_rate = float(pb.get("fee_bps", 10.0)) / 1e4
    action = "HOLD_FLAT"
    note = f"当前空仓 · 冠军规则 {pb['champion_rule']} 信号={target_sig}"
    risk_verdict: dict[str, Any] | None = None

    # 1. Manage all open positions matching tick_sym (both auto_trader & event_state_machine)
    remaining: list[dict[str, Any]] = []
    closed_notes: list[str] = []
    for p in list(st.get("positions") or []):
        if p.get("symbol") != tick_sym:
            remaining.append(p)
            continue

        is_short = p.get("side") == "short"
        sign = -1.0 if is_short else 1.0
        p["best_price"] = min(float(p.get("best_price", p["entry_price"])), last_low) if is_short else max(float(p.get("best_price", p["entry_price"])), last_high)
        p["worst_price"] = max(float(p.get("worst_price", p["entry_price"])), last_high) if is_short else min(float(p.get("worst_price", p["entry_price"])), last_low)

        sl = float(p.get("stop_loss") or 0.0)
        tp = float(p.get("take_profit") or 0.0)
        stop_hit = (sl > 0) and ((last_high >= sl) if is_short else (last_low <= sl))
        tp_hit = (tp > 0) and ((last_low <= tp) if is_short else (last_high >= tp))
        is_event = p.get("source") == "event_state_machine"
        sig_exit = (not is_event) and (target_sig == 0)

        if stop_hit or tp_hit or sig_exit:
            exit_price = sl if stop_hit else (tp if tp_hit else last_close)
            units = float(p["units"])
            gross_pnl = (exit_price - float(p["entry_price"])) * units * sign
            exit_fee = exit_price * units * fee_rate
            total_costs = float(p.get("entry_fee", 0.0)) + exit_fee
            net_pnl = gross_pnl - exit_fee

            st["cash"] = round(float(st["cash"]) + float(p["notional"]) + net_pnl, 2)
            autopsy = evaluate_trade_autopsy(
                side=p["side"],
                expected_fill=float(p["entry_price"]),
                actual_fill=float(p["entry_price"]),
                stop_loss=sl if sl > 0 else float(p["entry_price"]) * (1.02 if is_short else 0.98),
                exit_price=exit_price,
                worst_price=float(p["worst_price"]),
                best_price=float(p["best_price"]),
                costs=total_costs,
            )
            exit_reason = "STOP_LOSS" if stop_hit else ("TAKE_PROFIT" if tp_hit else "SIGNAL_EXIT")
            trade_record = {
                "id": f"at-{int(now_ts)}-{p['symbol']}",
                "source": p.get("source", "auto_trader"),
                "plan_id": p.get("plan_id", ""),
                "symbol": p["symbol"],
                "interval": p.get("interval", pb["interval"]),
                "rule": p.get("rule", pb["champion_rule"]),
                "side": p["side"],
                "entry_price": round(float(p["entry_price"]), 4),
                "stop_loss": round(sl, 4),
                "take_profit": round(tp, 4),
                "exit_price": round(exit_price, 4),
                "units": round(units, 6),
                "net_pnl": round(net_pnl, 2),
                "exit_reason": exit_reason,
                "closed_at": _utc_iso(),
                **autopsy,
            }
            closed = list(st.get("closed_trades") or [])
            closed.insert(0, trade_record)
            st["closed_trades"] = closed[:100]
            action = "CLOSED_TP" if tp_hit else ("CLOSED_STOP" if stop_hit else "CLOSED_SIGNAL")
            closed_notes.append(f"平仓 {p['symbol']}({exit_reason}) @ {exit_price:.2f} 净盈亏 ${net_pnl:+.2f}")
        else:
            remaining.append(p)
            unrealized = (last_close - float(p["entry_price"])) * float(p["units"]) * sign
            action = "HOLD_SHORT" if is_short else "HOLD_LONG"
            note = f"持仓 {p['symbol']} {float(p['units']):.4f} · 浮盈 ${unrealized:+.2f} · 止损 {sl:.2f}"

    st["positions"] = remaining
    if closed_notes:
        note = "；".join(closed_notes)

    # Recompute mark-to-market equity across cash + all open positions
    mtm_equity = float(st["cash"])
    for p in remaining:
        if p.get("symbol") == tick_sym:
            sign = -1.0 if p.get("side") == "short" else 1.0
            mtm_equity += float(p["notional"]) + (last_close - float(p["entry_price"])) * float(p["units"]) * sign
        else:
            mtm_equity += float(p["notional"])
    st["equity"] = round(mtm_equity, 2)
    st["peak_equity"] = round(max(float(st.get("peak_equity") or mtm_equity), mtm_equity), 2)

    # 2. If no auto_trader position open for pb["symbol"] and signal == 1, check P0 Hard Risk Gate
    has_rule_pos = any(p.get("symbol") == pb["symbol"] and p.get("source") != "event_state_machine" for p in remaining)
    if tick_sym == pb["symbol"] and (not has_rule_pos) and (not closed_notes) and target_sig == 1:
        stop_loss = max(last_close - float(pb.get("stop_atr_mult", 2.0)) * atr, last_close * 0.5)
        pre = evaluate_pre_trade(
            equity=float(st["equity"]),
            peak=float(st["peak_equity"]),
            entry=last_close,
            stop=stop_loss,
            spread_bps=spread_bps,
            data_age_ms=data_age_ms,
        )
        day_start = float(st.get("day_start_equity") or st["equity"])
        day_pnl_pct = (float(st["equity"]) - day_start) / max(day_start, 1e-9)
        switches = evaluate_kill_switches(
            day_pnl_pct=day_pnl_pct,
            silent_minutes=0.0,
            order_size=pre.recommended_notional,
            normal_size=0.0,
            promotions_this_week=int(pb.get("promotions_this_week") or 0),
        )
        tripped = [s for s in switches if s["tripped"]]
        risk_verdict = {
            "overall_allowed": bool(pre.allowed and len(tripped) == 0),
            "pre_trade": pre.to_dict(),
            "tripped_count": len(tripped),
        }
        if pre.allowed and len(tripped) == 0 and pre.recommended_units > 0:
            notional = min(pre.recommended_notional, float(st["cash"]) * 0.95)
            units = notional / last_close
            entry_fee = notional * fee_rate
            st["cash"] = round(float(st["cash"]) - notional - entry_fee, 2)
            new_pos = _normalize_position({
                "id": f"AT_{int(now_ts)}_{pb['symbol']}",
                "source": "auto_trader",
                "symbol": pb["symbol"],
                "interval": pb["interval"],
                "rule": pb["champion_rule"],
                "side": "long",
                "entry_price": round(last_close, 4),
                "stop_loss": round(stop_loss, 4),
                "take_profit": 0.0,
                "units": round(units, 6),
                "notional": round(notional, 2),
                "entry_fee": round(entry_fee, 4),
                "best_price": round(last_close, 4),
                "worst_price": round(last_close, 4),
                "opened_at": _utc_iso(),
            })
            st["positions"].append(new_pos)
            action = "OPENED_LONG"
            note = (
                f"硬风控放行 · 开多 {pb['symbol']} {units:.4f} @ {last_close:.2f} "
                f"(止损 {stop_loss:.2f}, 风险 ${pre.risk_usd:.2f}, 刹车 {pre.brake_scale}x)"
            )
        else:
            action = "BLOCKED_BY_RISK_GATE"
            reason = pre.reason or "触发硬熔断开关"
            note = f"硬风控拦截开仓：{reason}"

    _sync_positions_container(st)
    st["last_heartbeat_ts"] = now_ts
    st["last_tick_at"] = _utc_iso()
    st["last_action"] = action
    st["last_action_note"] = note
    st["last_risk_verdict"] = risk_verdict
    st["tick_count"] = int(st.get("tick_count") or 0) + 1
    _atomic_write_json(_state_path(data_dir), st)

    return {
        "action": action,
        "note": note,
        "target_signal": target_sig,
        "last_close": round(last_close, 4),
        "atr_14": round(atr, 4),
        "spread_bps": round(spread_bps, 2),
        "playbook": pb,
        "state": build_state_summary(data_dir),
    }
