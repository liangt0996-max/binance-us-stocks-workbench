"""Mode A Deterministic Auto-Paper Trader (Phase 1+2 First-Principles Edition).

Backed by ACID SQLite WAL (`workbench_db.py`), unified execution physics
(`execution_core.py`), and portfolio-level risk controls (`risk_gate.py`):
  - Full multi-position mark-to-market equity across ALL open symbols
  - Real dynamic slippage, gap-through stop fills, conservative SL-over-TP tie-break,
    and 8h crypto perpetual funding accrual
  - Real bar-timestamp data age & OHLCV spread proxy (zero hardcoded fake telemetry)
  - Portfolio-level hard gates: 2.5% total open risk cap, 80% correlated directional
    bucket cap, 1.5x gross leverage cap
"""
from __future__ import annotations

import datetime
import json
import time
from pathlib import Path
from typing import Any

from app.services.execution_core import (
    FrictionModel,
    apply_entry_slippage,
    apply_tp1_breakeven_and_trailing,
    calc_atr,
    compute_bar_exit,
    compute_dynamic_slippage_bps,
    compute_funding_cost,
    estimate_telemetry,
    interval_seconds,
)
from app.services.risk_gate import (
    PORTFOLIO_LIMITS,
    compute_portfolio_mtm,
    drawdown_brake,
    evaluate_kill_switches,
    evaluate_portfolio_risk,
    evaluate_pre_trade,
    evaluate_trade_autopsy,
)
from app.services.trial_governance import ALL_STRATEGY_RULES, generate_rule_signals
from app.services.workbench_db import (
    get_ledger_stats,
    load_paper_state_db,
    record_audit_db,
    reset_paper_state_db,
    save_full_paper_state_db,
)

ALLOWED_RULES = ALL_STRATEGY_RULES

DEFAULT_PLAYBOOK: dict[str, Any] = {
    "enabled": False,
    "symbol": "BTCUSDT",
    "symbols": ["BTCUSDT", "ETHUSDT", "NVDA"],
    "market": "crypto",
    "interval": "1h",
    "champion_rule": "trend50",
    "stop_atr_mult": 2.0,
    "risk_per_trade": 0.005,
    "fee_bps": 10.0,
    "max_spread_bps": 25.0,
    "poll_interval_sec": 300,
    "allow_us_short": False,
    "crypto_leverage": 1.5,
    "updated_at": "",
    "last_promotion_at": None,
    "promotions_this_week": 0,
    "notes": "初始冠军规则（纯代码盘中执行，零 AI 调用）",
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


def _infer_market(symbol: str, default_market: str = "crypto") -> str:
    sym = str(symbol or "").upper()
    if sym.endswith(("USDT", "USDC", "PERP")):
        return "crypto"
    if sym.isalpha() and 1 <= len(sym) <= 5:
        return "us"
    return default_market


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
    if "symbols" in patch and isinstance(patch["symbols"], list):
        cleaned = [str(s).strip().upper() for s in patch["symbols"] if str(s).strip()]
        if cleaned:
            pb["symbols"] = list(dict.fromkeys(cleaned))[:12]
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
    if "notes" in patch and patch["notes"] is not None:
        pb["notes"] = str(patch["notes"])[:500]
    pb["updated_at"] = _utc_iso()
    _atomic_write_json(_playbook_path(data_dir), pb)
    return pb


def _normalize_position(raw: dict[str, Any]) -> dict[str, Any]:
    entry = float(raw.get("entry_price") or 0.0)
    expected = float(raw.get("expected_fill") or entry)
    units = float(raw.get("units") if raw.get("units") is not None else (raw.get("qty") or 0.0))
    stop = float(raw.get("stop_loss") if raw.get("stop_loss") is not None else (raw.get("stop_price") or 0.0))
    tp = float(raw.get("take_profit") if raw.get("take_profit") is not None else (raw.get("take_profit_price") or 0.0))
    notional = float(raw.get("notional") or (entry * units))
    leverage = max(1.0, float(raw.get("leverage") or 1.0))
    margin_used = float(raw.get("margin_used") or 0.0)
    if margin_used <= 0:
        margin_used = round(notional / leverage, 2) if leverage > 1.0 else round(notional, 2)
    sym = str(raw.get("symbol") or "").upper()
    return {
        "id": str(raw.get("id") or f"POS_{sym or 'UNK'}"),
        "source": str(raw.get("source") or "auto_trader"),
        "plan_id": str(raw.get("plan_id") or ""),
        "symbol": sym,
        "market": str(raw.get("market") or _infer_market(sym)),
        "interval": str(raw.get("interval") or "1h"),
        "rule": str(raw.get("rule") or raw.get("source") or "event_state_machine"),
        "side": "short" if str(raw.get("side") or "long").lower() == "short" else "long",
        "entry_price": round(entry, 4),
        "expected_fill": round(expected, 4),
        "stop_loss": round(stop, 4),
        "take_profit": round(tp, 4),
        "tp1_price": round(float(raw.get("tp1_price") or 0.0), 4),
        "tp1_hit": bool(raw.get("tp1_hit", False)),
        "units": round(units, 6),
        "notional": round(notional, 2),
        "margin_used": round(margin_used, 2),
        "leverage": round(leverage, 2),
        "entry_fee": round(float(raw.get("entry_fee") or 0.0), 4),
        "funding_accrued": round(float(raw.get("funding_accrued") or 0.0), 4),
        "best_price": round(float(raw.get("best_price") or entry), 4),
        "worst_price": round(float(raw.get("worst_price") or entry), 4),
        "last_mark_price": round(float(raw.get("last_mark_price") or entry), 4),
        "opened_at": raw.get("opened_at") or _utc_iso(),
        "note": str(raw.get("note") or ""),
    }


def _sync_positions_container(st: dict[str, Any], *, migrate_legacy: bool = False) -> dict[str, Any]:
    raw_list = list(st.get("positions") or [])
    legacy = st.get("position")
    if migrate_legacy and isinstance(legacy, dict) and not raw_list:
        raw_list = [legacy]
    normalized = [
        _normalize_position(p)
        for p in raw_list
        if isinstance(p, dict) and float(p.get("units") or p.get("qty") or 0.0) > 0
    ]
    st["positions"] = normalized
    st["position"] = normalized[0] if normalized else None
    st.setdefault("orders", [])
    return st


def load_paper_state(data_dir: Path) -> dict[str, Any]:
    """Load unified paper state from SQLite WAL ledger (auto-migrates legacy JSON once)."""
    raw = load_paper_state_db(data_dir, {**DEFAULT_PAPER_STATE, "day_date": _utc_day()})
    return _sync_positions_container(raw, migrate_legacy=False)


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
    slippage_bps: float = 3.0,
    tp1_price: float = 0.0,
    source: str = "event_state_machine",
    market: str = "",
    interval: str = "1h",
    rule: str = "event_wave_plan",
    expected_fill_override: float | None = None,
    already_slipped: bool = False,
    leverage: float = 1.0,
) -> tuple[dict[str, Any], bool]:
    """Atomically record a paper position into the SQLite ledger via unified OrderRouter."""
    st = load_paper_state(data_dir)
    sym = symbol.upper().strip()
    existing_orders = list(st.get("orders") or [])
    if plan_id and any(str(o.get("plan_id") or "") == plan_id for o in existing_orders):
        for p in st["positions"]:
            if p.get("plan_id") == plan_id:
                return p, True
        return existing_orders[0], True

    now_ts = time.time()
    fee_rate = float(fee_bps) / 1e4
    eff_market = str(market or _infer_market(sym)).lower()
    eff_leverage = max(1.0, min(1.5, float(leverage or 1.0))) if eff_market == "crypto" else 1.0
    expected_fill = float(expected_fill_override) if expected_fill_override else float(entry_price)
    actual_fill = float(entry_price) if already_slipped else apply_entry_slippage(expected_fill, side, slippage_bps)

    cash = float(st.get("cash") or 0.0)
    raw_notional = float(units) * actual_fill
    max_affordable_notional = max(0.0, cash * 0.95 * eff_leverage) if cash > 0 else raw_notional
    capped_notional = min(raw_notional, max_affordable_notional)
    final_units = (capped_notional / actual_fill) if actual_fill > 0 else float(units)
    margin_used = round(capped_notional / eff_leverage, 2)
    entry_fee = capped_notional * fee_rate
    st["cash"] = round(max(0.0, cash - margin_used - entry_fee), 2)

    id_prefix = "AT" if source == "auto_trader" else "EVP"
    entry = _normalize_position({
        "id": f"{id_prefix}_{int(now_ts)}_{sym}",
        "source": source,
        "plan_id": plan_id,
        "symbol": sym,
        "market": eff_market,
        "interval": interval,
        "rule": rule,
        "side": side,
        "entry_price": actual_fill,
        "expected_fill": expected_fill,
        "stop_loss": stop_loss,
        "take_profit": take_profit,
        "tp1_price": tp1_price if tp1_price > 0 else round(
            (actual_fill - 1.5 * abs(actual_fill - stop_loss))
            if str(side).lower() == "short"
            else (actual_fill + 1.5 * abs(actual_fill - stop_loss)),
            4,
        ),
        "tp1_hit": False,
        "units": final_units,
        "notional": capped_notional,
        "margin_used": margin_used,
        "leverage": eff_leverage,
        "entry_fee": entry_fee,
        "funding_accrued": 0.0,
        "best_price": actual_fill,
        "worst_price": actual_fill,
        "last_mark_price": actual_fill,
        "opened_at": _utc_iso(),
        "note": note,
    })
    st["positions"].append(entry)
    st["orders"].insert(
        0,
        {
            **entry,
            "requested_price": round(expected_fill, 4),
            "fee_usd": round(entry_fee, 4),
            "slippage_bps": round(float(slippage_bps), 2),
            "status": "open",
            "created_at": entry["opened_at"],
        },
    )
    st["orders"] = st["orders"][:200]

    mtm = compute_portfolio_mtm(cash=float(st["cash"]), positions=st["positions"])
    st["equity"] = mtm["equity"]
    st["peak_equity"] = round(max(float(st.get("peak_equity") or mtm["equity"]), mtm["equity"]), 2)
    st["last_action"] = "EVENT_OPENED"
    st["last_action_note"] = (
        f"事件计划入模拟盘：{entry['side']} {sym} {entry['units']:.4f} @ {entry['entry_price']:.4f} "
        f"(SL {entry['stop_loss']:.4f} / TP {entry['take_profit']:.4f}, 滑点 {slippage_bps:.1f}bps)"
    )
    _sync_positions_container(st)
    save_full_paper_state_db(
        data_dir,
        st,
        snapshot_source="event_open",
        open_risk_usd=mtm["open_risk_usd"],
        open_risk_pct=mtm["open_risk_pct"],
    )
    record_audit_db(
        data_dir,
        kind="event_open",
        symbol=sym,
        ok=True,
        summary=st["last_action_note"],
        detail={"plan_id": plan_id, "open_risk_pct": mtm["open_risk_pct"]},
    )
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
        "last_action_note": f"模拟盘已重置为 ${eq:,.2f}（SQLite 账本已清空，trials.csv 保持只增不删）",
    }
    reset_paper_state_db(data_dir, st)
    return st


def build_state_summary(
    data_dir: Path,
    *,
    mark_prices: dict[str, float] | None = None,
) -> dict[str, Any]:
    pb = load_playbook(data_dir)
    st = load_paper_state(data_dir)
    mtm = compute_portfolio_mtm(
        cash=float(st.get("cash") or 0.0),
        positions=list(st.get("positions") or []),
        mark_prices=mark_prices,
    )
    equity = mtm["equity"] if st.get("positions") else float(st.get("equity") or 100000.0)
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
        "equity": equity,
        "unrealized_pnl": mtm["unrealized_pnl"],
        "open_risk_usd": mtm["open_risk_usd"],
        "open_risk_pct": mtm["open_risk_pct"],
        "max_portfolio_risk_pct": round(PORTFOLIO_LIMITS["max_portfolio_risk_pct"] * 100.0, 2),
        "gross_leverage": mtm["gross_leverage"],
        "bucket_net_notional": mtm["bucket_net_notional"],
        "drawdown_pct": round(dd * 100.0, 2),
        "brake_scale": scale,
        "brake_label": brake_label,
        "day_pnl_pct": round(day_pnl_pct * 100.0, 2),
        "total_return_pct": round(
            ((equity / max(float(st.get("initial_equity") or 100000.0), 1e-9)) - 1.0) * 100.0, 2
        ),
        "kill_switches": switches,
        "tripped_count": len(tripped),
        "trading_allowed": bool(scale > 0.0 and len(tripped) == 0),
        "ledger_backend": "sqlite_wal",
        "db_stats": get_ledger_stats(data_dir)["counts"],
    }


def run_auto_paper_tick(
    data_dir: Path,
    bars: list[dict[str, Any]],
    *,
    symbol: str | None = None,
    spread_bps: float | None = None,
    data_age_ms: float | None = None,
    mark_prices: dict[str, float] | None = None,
    funding_rate: float | None = None,
    oi_change_pct: float | None = None,
    earnings_override: dict[str, Any] | None = None,
    fetch_live_funding: bool = False,
) -> dict[str, Any]:
    """Execute one pure-code deterministic paper tick using unified execution physics & portfolio MTM."""
    pb = load_playbook(data_dir)
    st = load_paper_state(data_dir)
    tick_sym = (symbol or pb["symbol"]).upper().strip()
    now_ts = time.time()
    today = _utc_day()

    if len(bars) < 60:
        raise ValueError(f"可用 K 线不足（仅 {len(bars)} 根，至少需要 60 根）")

    if st.get("day_date") != today:
        st["day_date"] = today
        st["day_start_equity"] = float(st.get("equity") or 100000.0)

    last_bar = bars[-1]
    last_open = float(last_bar.get("open") or last_bar["close"])
    last_close = float(last_bar["close"])
    last_high = float(last_bar["high"])
    last_low = float(last_bar["low"])
    atr = calc_atr(bars, 14)
    if atr <= 0:
        atr = last_close * 0.015

    # Real telemetry derived from bar timestamps & OHLCV range unless live quote overrides are passed
    telemetry = estimate_telemetry(
        bars,
        interval=str(pb.get("interval") or "1h"),
        now_ts=now_ts,
        live_spread_bps=spread_bps,
        live_data_age_ms=data_age_ms,
    )
    eff_spread_bps = float(telemetry["spread_bps"])
    eff_data_age_ms = float(telemetry["data_age_ms"])

    friction = FrictionModel(fee_bps=float(pb.get("fee_bps", 10.0)))
    slip_bps = compute_dynamic_slippage_bps(atr=atr, price=last_close, friction=friction)
    bar_hours = interval_seconds(str(pb.get("interval") or "1h")) / 3600.0

    # Strictly causal signal: use previous closed bar's signal (shift 1)
    sig_series = generate_rule_signals(bars, pb["champion_rule"])
    target_sig = int(sig_series[-2]) if len(sig_series) >= 2 else 0

    fee_rate = friction.fee_bps / 1e4
    action = "HOLD_FLAT"
    note = f"当前空仓 · 冠军规则 {pb['champion_rule']} 信号={target_sig}"
    risk_verdict: dict[str, Any] | None = None

    # Build combined live mark-price map across all symbols
    all_marks: dict[str, float] = {
        str(k).upper(): float(v) for k, v in (mark_prices or {}).items() if float(v or 0.0) > 0
    }
    all_marks[tick_sym] = last_close

    # 1. Manage all open positions matching tick_sym (both auto_trader & event_state_machine)
    remaining: list[dict[str, Any]] = []
    closed_notes: list[str] = []
    for p in list(st.get("positions") or []):
        psym = str(p.get("symbol") or "").upper()
        if psym in all_marks:
            p["last_mark_price"] = round(all_marks[psym], 4)

        if psym != tick_sym:
            remaining.append(p)
            continue

        is_short = p.get("side") == "short"
        sign = -1.0 if is_short else 1.0
        p["best_price"] = (
            min(float(p.get("best_price", p["entry_price"])), last_low)
            if is_short
            else max(float(p.get("best_price", p["entry_price"])), last_high)
        )
        p["worst_price"] = (
            max(float(p.get("worst_price", p["entry_price"])), last_high)
            if is_short
            else min(float(p.get("worst_price", p["entry_price"])), last_low)
        )
        # Accrue crypto perpetual funding cost for this bar
        p["funding_accrued"] = round(
            float(p.get("funding_accrued") or 0.0)
            + compute_funding_cost(
                notional=float(p["notional"]),
                side=p["side"],
                elapsed_hours=bar_hours,
                market=str(p.get("market") or _infer_market(psym)),
                friction=friction,
            ),
            4,
        )

        # Phase 4: 1.5R partial TP1 (50%) + Breakeven stop + ATR trailing runner
        partial = apply_tp1_breakeven_and_trailing(
            pos=p,
            bar_high=last_high,
            bar_low=last_low,
            bar_close=last_close,
            atr=atr,
            fee_bps=friction.fee_bps,
        )
        if partial is not None:
            orig_margin = float(p.get("margin_used") or (partial["close_notional"] + float(p.get("notional") or 0.0)))
            close_margin = round(orig_margin * 0.5, 2)
            p["margin_used"] = round(max(0.0, orig_margin - close_margin), 2)
            st["cash"] = round(float(st["cash"]) + close_margin + partial["net_pnl"], 2)
            orig_units_at = float(p.get("units") or 0.0) + float(partial["close_units"])
            orig_stop_dist_at = abs(float(partial["exit_price"]) - float(p["entry_price"])) / 1.5
            part_pnl_r_at = round(float(partial["net_pnl"]) / max(orig_units_at * orig_stop_dist_at, 1e-6), 2)
            closed_list = list(st.get("closed_trades") or [])
            closed_list.insert(
                0,
                {
                    "id": f"tp1-{int(now_ts)}-{psym}",
                    "position_id": p.get("id", ""),
                    "source": p.get("source", "auto_trader"),
                    "plan_id": p.get("plan_id", ""),
                    "symbol": psym,
                    "market": str(p.get("market") or _infer_market(psym)),
                    "interval": p.get("interval", pb["interval"]),
                    "rule": p.get("rule", pb["champion_rule"]),
                    "side": p["side"],
                    "entry_price": round(float(p["entry_price"]), 4),
                    "stop_loss": partial["new_stop_loss"],
                    "take_profit": round(float(p.get("take_profit") or 0.0), 4),
                    "exit_price": partial["exit_price"],
                    "units": partial["close_units"],
                    "gross_pnl": partial["gross_pnl"],
                    "fee_usd": partial["exit_fee"],
                    "funding_usd": 0.0,
                    "net_pnl": partial["net_pnl"],
                    "exit_reason": "PARTIAL_TP1",
                    "slippage_bps": 0.0,
                    "mae_r": 0.0,
                    "mfe_r": 1.5,
                    "pnl_r": part_pnl_r_at,
                    "costs": partial["exit_fee"],
                    "diagnosis": "1.5R半仓锁利+保本移损",
                    "opened_at": p.get("opened_at", ""),
                    "closed_at": _utc_iso(),
                },
            )
            st["closed_trades"] = closed_list[:200]
            closed_notes.append(
                f"1.5R半仓锁利 {psym} @ {partial['exit_price']:.2f} 净盈亏 ${partial['net_pnl']:+.2f}（余仓止损移至保本 {partial['new_stop_loss']:.2f}）"
            )

        sl = float(p.get("stop_loss") or 0.0)
        tp = float(p.get("take_profit") or 0.0)
        is_event = p.get("source") == "event_state_machine"
        want_dir = -1 if is_short else 1
        sig_exit = (not is_event) and (target_sig != want_dir)

        exited, exit_reason, exit_price = compute_bar_exit(
            side=p["side"],
            bar_open=last_open,
            bar_high=last_high,
            bar_low=last_low,
            bar_close=last_close,
            stop_loss=sl,
            take_profit=tp,
            signal_exit=sig_exit,
            slip_bps=slip_bps,
        )

        if exited and exit_reason:
            units = float(p["units"])
            gross_pnl = (exit_price - float(p["entry_price"])) * units * sign
            exit_fee = exit_price * units * fee_rate
            funding_cost = float(p.get("funding_accrued") or 0.0)
            total_costs = float(p.get("entry_fee", 0.0)) + exit_fee + funding_cost
            net_pnl = gross_pnl - exit_fee - funding_cost

            released_margin = float(p.get("margin_used") or p["notional"])
            st["cash"] = round(float(st["cash"]) + released_margin + net_pnl, 2)
            autopsy = evaluate_trade_autopsy(
                side=p["side"],
                expected_fill=float(p.get("expected_fill") or p["entry_price"]),
                actual_fill=float(p["entry_price"]),
                stop_loss=sl if sl > 0 else float(p["entry_price"]) * (1.02 if is_short else 0.98),
                exit_price=exit_price,
                worst_price=float(p["worst_price"]),
                best_price=float(p["best_price"]),
                costs=total_costs,
            )
            trade_record = {
                "id": f"at-{int(now_ts)}-{psym}",
                "position_id": p.get("id", ""),
                "source": p.get("source", "auto_trader"),
                "plan_id": p.get("plan_id", ""),
                "symbol": psym,
                "market": str(p.get("market") or _infer_market(psym)),
                "interval": p.get("interval", pb["interval"]),
                "rule": p.get("rule", pb["champion_rule"]),
                "side": p["side"],
                "entry_price": round(float(p["entry_price"]), 4),
                "stop_loss": round(sl, 4),
                "take_profit": round(tp, 4),
                "exit_price": round(exit_price, 4),
                "units": round(units, 6),
                "gross_pnl": round(gross_pnl, 2),
                "fee_usd": round(float(p.get("entry_fee", 0.0)) + exit_fee, 4),
                "funding_usd": round(funding_cost, 4),
                "net_pnl": round(net_pnl, 2),
                "exit_reason": exit_reason,
                "opened_at": p.get("opened_at", ""),
                "closed_at": _utc_iso(),
                **autopsy,
            }
            closed = list(st.get("closed_trades") or [])
            closed.insert(0, trade_record)
            st["closed_trades"] = closed[:200]
            action = "CLOSED_TP" if exit_reason == "TAKE_PROFIT" else ("CLOSED_STOP" if exit_reason == "STOP_LOSS" else "CLOSED_SIGNAL")
            closed_notes.append(f"平仓 {psym}({exit_reason}) @ {exit_price:.2f} 净盈亏 ${net_pnl:+.2f}")
        else:
            remaining.append(p)
            unrealized = (last_close - float(p["entry_price"])) * float(p["units"]) * sign - float(p.get("funding_accrued") or 0.0)
            action = "HOLD_SHORT" if is_short else "HOLD_LONG"
            note = f"持仓 {psym} {float(p['units']):.4f} · 浮盈 ${unrealized:+.2f} · 止损 {sl:.2f}"

    st["positions"] = remaining
    if closed_notes:
        note = "；".join(closed_notes)

    # Full portfolio mark-to-market across ALL open positions (no frozen static notional!)
    mtm = compute_portfolio_mtm(cash=float(st["cash"]), positions=remaining, mark_prices=all_marks)
    st["equity"] = mtm["equity"]
    st["peak_equity"] = round(max(float(st.get("peak_equity") or mtm["equity"]), mtm["equity"]), 2)

    # 2. Open rule position for any symbol in watchlist (`pb["symbols"]` or `pb["symbol"]`)
    watchlist_syms = set(str(s).upper() for s in (pb.get("symbols") or [pb["symbol"]])) | {str(pb["symbol"]).upper()}
    has_rule_pos = any(p.get("symbol") == tick_sym and p.get("source") != "event_state_machine" for p in remaining)
    if tick_sym in watchlist_syms and (not has_rule_pos) and (not closed_notes) and target_sig in (1, -1):
        from app.services.event_engine import get_active_regime_bias
        from app.services.workbench_db import connect_db, _get_kv

        from app.services.microstructure_gates import (
            evaluate_crypto_crowding_gate,
            evaluate_us_earnings_blackout,
        )

        side = "long" if target_sig == 1 else "short"
        pos_market = _infer_market(tick_sym, str(pb.get("market") or "crypto"))
        us_short_blocked = (pos_market == "us") and (side == "short") and (not bool(pb.get("allow_us_short", False)))
        if pos_market == "crypto":
            micro_gate = evaluate_crypto_crowding_gate(
                symbol=tick_sym,
                side=side,
                funding_rate=funding_rate,
                oi_change_pct=oi_change_pct,
                fetch_live=fetch_live_funding,
            )
            earnings_gate = {"allowed": True, "reason": ""}
        else:
            micro_gate = {"allowed": True, "size_mult": 1.0, "reason": ""}
            earnings_gate = evaluate_us_earnings_blackout(
                data_dir,
                symbol=tick_sym,
                now_ts=now_ts,
                earnings_override=earnings_override,
            )
        micro_blocked = (not micro_gate.get("allowed", True)) or (not earnings_gate.get("allowed", True))
        micro_size_mult = float(micro_gate.get("size_mult") or 1.0)
        regime_info = get_active_regime_bias(data_dir, tick_sym)
        regime_dir = int(regime_info.get("direction") or 0)
        regime_conflict = (regime_dir != 0) and (regime_dir != target_sig)
        with connect_db(data_dir) as _c:
            reconcile_locked = bool(_get_kv(_c, "reconcile_locked", False))
        actual_entry = apply_entry_slippage(last_close, side, slip_bps)
        if side == "long":
            stop_loss = max(actual_entry - float(pb.get("stop_atr_mult", 2.0)) * atr, actual_entry * 0.5)
        else:
            stop_loss = actual_entry + float(pb.get("stop_atr_mult", 2.0)) * atr

        rt_cost_bps = (2.0 * (float(friction.fee_bps) + float(slip_bps))) if bool(pb.get("enforce_friction_gate", True)) else 0.0
        pre = evaluate_pre_trade(
            equity=float(st["equity"]),
            peak=float(st["peak_equity"]),
            entry=actual_entry,
            stop=stop_loss,
            spread_bps=eff_spread_bps,
            data_age_ms=eff_data_age_ms,
            round_trip_cost_bps=rt_cost_bps,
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
        port_gate = evaluate_portfolio_risk(
            equity=float(st["equity"]),
            positions=remaining,
            candidate_symbol=tick_sym,
            candidate_side=side,
            candidate_notional=pre.recommended_notional,
            candidate_risk_usd=pre.risk_usd,
            mark_prices=all_marks,
        )

        overall_ok = bool(
            pre.allowed
            and port_gate["allowed"]
            and len(tripped) == 0
            and (not regime_conflict)
            and (not reconcile_locked)
            and (not us_short_blocked)
            and (not micro_blocked)
        )
        risk_verdict = {
            "overall_allowed": overall_ok,
            "pre_trade": pre.to_dict(),
            "portfolio_gate": port_gate,
            "regime_gate": {**regime_info, "conflict": regime_conflict},
            "microstructure_gate": micro_gate,
            "earnings_gate": earnings_gate,
            "reconcile_locked": reconcile_locked,
            "us_short_blocked": us_short_blocked,
            "telemetry": telemetry,
            "tripped_count": len(tripped),
        }
        if overall_ok and pre.recommended_units > 0:
            from app.services.order_router import route_order

            eff_leverage = max(1.0, min(1.5, float(pb.get("crypto_leverage") or 1.5))) if pos_market == "crypto" else 1.0
            notional = min(pre.recommended_notional * micro_size_mult, float(st["cash"]) * 0.95 * eff_leverage)
            units = notional / actual_entry
            # Persist any exit/funding state before routing through single OrderRouter gateway
            _sync_positions_container(st)
            save_full_paper_state_db(
                data_dir,
                st,
                snapshot_source="pre_route",
                open_risk_usd=mtm["open_risk_usd"],
                open_risk_pct=mtm["open_risk_pct"],
            )
            routed = route_order(
                data_dir,
                symbol=tick_sym,
                market=pos_market,
                side=side,
                entry_price=round(actual_entry, 4),
                expected_fill=round(last_close, 4),
                already_slipped=True,
                stop_loss=round(stop_loss, 4),
                take_profit=0.0,
                units=round(units, 6),
                source="auto_trader",
                interval=pb["interval"],
                rule=pb["champion_rule"],
                fee_bps=float(friction.fee_bps),
                slippage_bps=slip_bps,
                leverage=eff_leverage,
                confirm_live=bool(pb.get("confirm_live", False)),
                note=(
                    f"硬风控放行 · 开{'空' if side == 'short' else '多'} {tick_sym} {units:.4f} @ {actual_entry:.2f} "
                    f"(止损 {stop_loss:.2f}, 滑点 {slip_bps:.1f}bps, 杠杆 {eff_leverage:.1f}x, 组合风险 {port_gate['projected_risk_pct']:.2f}%)"
                ),
            )
            risk_verdict["router"] = {"ok": routed.get("ok"), "mode": routed.get("mode"), "reason": routed.get("reason")}
            if routed.get("ok"):
                r_mode = str(routed.get("mode") or "paper")
                if r_mode == "paper":
                    st = load_paper_state(data_dir)
                    action = "OPENED_SHORT" if side == "short" else "OPENED_LONG"
                    note = (
                        f"硬风控放行 · 开{'空' if side == 'short' else '多'} {tick_sym} {units:.4f} @ {actual_entry:.2f} "
                        f"(止损 {stop_loss:.2f}, 滑点 {slip_bps:.1f}bps, 组合风险 {port_gate['projected_risk_pct']:.2f}%)"
                    )
                elif r_mode == "shadow":
                    action = "SHADOW_SIGNAL"
                    note = f"SHADOW 模式仅记录信号 · {side} {tick_sym} @ {actual_entry:.2f}（不扣减模拟资金）"
                else:
                    action = "OPENED_LIVE"
                    note = f"LIVE Bracket 已提交 · {side} {tick_sym} {units:.4f} @ {actual_entry:.2f} (SL {stop_loss:.2f})"
            else:
                action = "BLOCKED_BY_ROUTER"
                note = f"执行网关拦截开仓：{routed.get('reason') or 'router_rejected'}"
        else:
            action = "BLOCKED_BY_RISK_GATE"
            if reconcile_locked:
                reason = "ReconcileLocked: 持仓对账锁定，禁止开新仓"
            elif us_short_blocked:
                reason = "UsEquityShortBlocked: 美股现货/代币化标的默认禁止裸空（需在剧本显式开启融券）"
            elif micro_blocked:
                reason = str(micro_gate.get("reason") or earnings_gate.get("reason") or "微结构闸门拦截")
            elif regime_conflict:
                reason = f"RegimeConflict: 逆事件主线方向拦截（{regime_info.get('label')}）"
            else:
                reason = pre.reason or port_gate.get("reason") or "触发硬熔断开关" 
            note = f"硬风控拦截开仓：{reason}"

    _sync_positions_container(st)
    mtm_final = compute_portfolio_mtm(cash=float(st["cash"]), positions=st["positions"], mark_prices=all_marks)
    st["equity"] = mtm_final["equity"]
    st["peak_equity"] = round(max(float(st.get("peak_equity") or mtm_final["equity"]), mtm_final["equity"]), 2)
    st["last_heartbeat_ts"] = now_ts
    st["last_tick_at"] = _utc_iso()
    st["last_action"] = action
    st["last_action_note"] = note
    st["last_risk_verdict"] = risk_verdict
    st["tick_count"] = int(st.get("tick_count") or 0) + 1

    save_full_paper_state_db(
        data_dir,
        st,
        snapshot_source="tick",
        open_risk_usd=mtm_final["open_risk_usd"],
        open_risk_pct=mtm_final["open_risk_pct"],
    )
    if closed_notes:
        try:
            from app.services.microstructure_gates import evaluate_alpha_decay_and_demote
            evaluate_alpha_decay_and_demote(data_dir)
        except Exception:
            pass

    return {
        "action": action,
        "note": note,
        "target_signal": target_sig,
        "last_close": round(last_close, 4),
        "atr_14": round(atr, 4),
        "spread_bps": round(eff_spread_bps, 2),
        "data_age_ms": round(eff_data_age_ms, 1),
        "telemetry": telemetry,
        "slippage_bps": slip_bps,
        "playbook": pb,
        "state": build_state_summary(data_dir, mark_prices=all_marks),
    }


def run_multi_symbol_paper_tick(
    data_dir: Path,
    bars_by_symbol: dict[str, list[dict[str, Any]]],
    *,
    fetch_live_funding: bool = False,
) -> dict[str, Any]:
    """Phase 5: Execute coordinated multi-symbol tick with shared live mark-to-market prices."""
    mark_prices: dict[str, float] = {}
    for sym, bars in bars_by_symbol.items():
        if bars:
            c = float(bars[-1].get("close") or 0.0)
            if c > 0:
                mark_prices[sym.upper()] = c

    results: list[dict[str, Any]] = []
    for sym, bars in bars_by_symbol.items():
        if len(bars) < 60:
            results.append({"symbol": sym.upper(), "action": "SKIPPED", "note": f"K 线不足({len(bars)})"})
            continue
        r = run_auto_paper_tick(data_dir, bars, symbol=sym.upper(), mark_prices=mark_prices, fetch_live_funding=fetch_live_funding)
        results.append({
            "symbol": sym.upper(),
            "action": r["action"],
            "note": r["note"],
            "target_signal": r["target_signal"],
            "last_close": r["last_close"],
        })
    return {
        "symbols_processed": len(results),
        "mark_prices": mark_prices,
        "results": results,
        "state": build_state_summary(data_dir, mark_prices=mark_prices),
    }
