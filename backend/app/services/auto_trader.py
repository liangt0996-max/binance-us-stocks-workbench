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


def load_paper_state(data_dir: Path) -> dict[str, Any]:
    path = _state_path(data_dir)
    if not path.exists():
        st = {**DEFAULT_PAPER_STATE, "day_date": _utc_day()}
        _atomic_write_json(path, st)
        return st
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {**DEFAULT_PAPER_STATE, **(raw if isinstance(raw, dict) else {})}
    except Exception:
        return {**DEFAULT_PAPER_STATE, "day_date": _utc_day()}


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
    spread_bps: float = 2.0,
    data_age_ms: float = 200.0,
) -> dict[str, Any]:
    """Execute one pure-code deterministic paper tick against live OHLCV bars."""
    pb = load_playbook(data_dir)
    st = load_paper_state(data_dir)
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
    pos = st.get("position")
    action = "HOLD_FLAT"
    note = f"当前空仓 · 冠军规则 {pb['champion_rule']} 信号={target_sig}"
    risk_verdict: dict[str, Any] | None = None

    # 1. Manage existing open position (update excursion, check stop-loss or exit signal)
    if pos is not None:
        pos["best_price"] = max(float(pos.get("best_price", pos["entry_price"])), last_high)
        pos["worst_price"] = min(float(pos.get("worst_price", pos["entry_price"])), last_low)
        stop_hit = last_low <= float(pos["stop_loss"])
        symbol_changed = pos.get("symbol") != pb["symbol"]

        if stop_hit or target_sig == 0 or symbol_changed:
            exit_price = float(pos["stop_loss"]) if stop_hit else last_close
            units = float(pos["units"])
            gross_pnl = (exit_price - float(pos["entry_price"])) * units
            exit_fee = exit_price * units * fee_rate
            total_costs = float(pos.get("entry_fee", 0.0)) + exit_fee
            net_pnl = gross_pnl - exit_fee

            st["cash"] = round(float(st["cash"]) + float(pos["notional"]) + net_pnl, 2)
            autopsy = evaluate_trade_autopsy(
                side="long",
                expected_fill=float(pos["entry_price"]),
                actual_fill=float(pos["entry_price"]),
                stop_loss=float(pos["stop_loss"]),
                exit_price=exit_price,
                worst_price=float(pos["worst_price"]),
                best_price=float(pos["best_price"]),
                costs=total_costs,
            )
            trade_record = {
                "id": f"at-{int(now_ts)}",
                "symbol": pos["symbol"],
                "interval": pos.get("interval", pb["interval"]),
                "rule": pos.get("rule", pb["champion_rule"]),
                "side": "long",
                "entry_price": round(float(pos["entry_price"]), 4),
                "stop_loss": round(float(pos["stop_loss"]), 4),
                "exit_price": round(exit_price, 4),
                "units": round(units, 6),
                "net_pnl": round(net_pnl, 2),
                "exit_reason": "STOP_LOSS" if stop_hit else ("SYMBOL_SWITCH" if symbol_changed else "SIGNAL_EXIT"),
                "closed_at": _utc_iso(),
                **autopsy,
            }
            closed = list(st.get("closed_trades") or [])
            closed.insert(0, trade_record)
            st["closed_trades"] = closed[:100]
            st["position"] = None
            pos = None
            action = "CLOSED_STOP" if stop_hit else "CLOSED_SIGNAL"
            note = f"平仓 {trade_record['symbol']} @ {exit_price:.2f} · 净盈亏 ${net_pnl:+.2f} · 解剖：{autopsy['diagnosis']}"
        else:
            unrealized = (last_close - float(pos["entry_price"])) * float(pos["units"])
            action = "HOLD_LONG"
            note = f"持仓 {pos['symbol']} {float(pos['units']):.4f} · 浮盈 ${unrealized:+.2f} · 止损 {float(pos['stop_loss']):.2f}"

    # Recompute mark-to-market equity before potential new entry
    mtm_equity = float(st["cash"])
    if pos is not None:
        mtm_equity += float(pos["notional"]) + (last_close - float(pos["entry_price"])) * float(pos["units"])
    st["equity"] = round(mtm_equity, 2)
    st["peak_equity"] = round(max(float(st.get("peak_equity") or mtm_equity), mtm_equity), 2)

    # 2. If flat and signal == 1, pass strictly through P0 Hard Risk Gate + 4 Kill Switches
    if pos is None and target_sig == 1:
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
            st["position"] = {
                "symbol": pb["symbol"],
                "interval": pb["interval"],
                "rule": pb["champion_rule"],
                "side": "long",
                "entry_price": round(last_close, 4),
                "stop_loss": round(stop_loss, 4),
                "units": round(units, 6),
                "notional": round(notional, 2),
                "entry_fee": round(entry_fee, 4),
                "best_price": round(last_close, 4),
                "worst_price": round(last_close, 4),
                "opened_at": _utc_iso(),
            }
            action = "OPENED_LONG"
            note = (
                f"硬风控放行 · 开多 {pb['symbol']} {units:.4f} @ {last_close:.2f} "
                f"(止损 {stop_loss:.2f}, 风险 ${pre.risk_usd:.2f}, 刹车 {pre.brake_scale}x)"
            )
        else:
            action = "BLOCKED_BY_RISK_GATE"
            reason = pre.reason or "触发硬熔断开关"
            note = f"硬风控拦截开仓：{reason}"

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
