"""Modular sub-router for Event State Machine, Unified Daily Brief, Risk Policy & Workbench Summary.

Mounted under `equity_audit.router` (`/api/equity-audit`) to keep all existing URLs 100% compatible
while breaking up the monolithic `equity_audit.py` router by domain.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.auto_trader import (
    build_state_summary,
    load_paper_state,
    load_playbook,
    open_event_paper_position,
    run_multi_symbol_paper_tick,
)
from app.services.order_router import (
    get_execution_status,
    reconcile_positions,
    route_order,
    set_execution_mode,
)
from app.services.trial_governance import ALL_STRATEGY_RULES, calc_trade_stats, compare_rules_walk_forward
from app.services.workbench_db import get_ledger_stats
from app.services.daily_brief import (
    collect_unified_snapshot,
    load_daily_briefs,
    run_unified_daily_brief,
)
from app.services.event_engine import (
    POLICY as EVENT_POLICY,
    append_audit,
    compute_bar_structure as event_compute_bar_structure,
    get_public_event_state as event_get_public_state,
    ingest_manual_headline as event_ingest_manual_headline,
    list_active_regime_biases,
    load_event_state,
    reset_event_state as event_reset_state,
    run_event_cycle as event_run_cycle,
    run_scheduler_tick,
    save_event_config as event_save_config,
    save_event_state,
)
from app.services.job_runner import start_job
from app.services.risk_gate import (
    DEFAULT_LIMITS as RISK_LIMITS,
    PORTFOLIO_LIMITS,
    evaluate_kill_switches,
    evaluate_portfolio_risk,
    evaluate_pre_trade,
)

router = APIRouter()
_EVENT_JOBS: dict[str, dict[str, Any]] = {}


def _data_dir() -> Path:
    from app.api import equity_audit as _ea
    return Path(_ea._app_settings.data_dir)


def _safe_fetch_bars_for_event(symbol: str, market: str, interval: str, limit: int = 120) -> list[dict[str, Any]]:
    try:
        from app.api import equity_audit as _ea
        k_res = _ea.equity_audit_klines(symbol.upper(), market.lower(), interval, limit)
        bars = k_res.get("bars") or []
        return bars if isinstance(bars, list) else []
    except Exception:
        return []


class EventConfigRequest(BaseModel):
    channels: str | None = None
    max_daily_calls: int | None = Field(default=None, ge=1, le=200)
    enabled: bool | None = None
    auto_patrol_enabled: bool | None = None
    patrol_interval_min: int | None = Field(default=None, ge=15, le=720)
    daily_review_enabled: bool | None = None
    daily_review_hour_bjt: int | None = Field(default=None, ge=0, le=23)
    jin10_api_key: str | None = None


class EventRunRequest(BaseModel):
    symbol: str = Field(default="BTCUSDT", min_length=1, max_length=24)
    market: str = Field(default="crypto", min_length=1, max_length=16)
    interval: str = Field(default="1h", min_length=1, max_length=10)
    limit: int = Field(default=120, ge=30, le=300)
    force: bool = True


class EventIngestRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=240)
    symbol: str = Field(default="", max_length=24)
    channel: str = Field(default="manual", max_length=32)


class EventApplyPaperRequest(BaseModel):
    plan_id: str | None = None
    symbol: str | None = None
    equity_usd: float = Field(default=100000.0, ge=100.0, le=1e9)


class EventTickRequest(BaseModel):
    force_patrol: bool = False
    force_review: bool = False


# ── Unified Risk Policy, Workbench Status Bar & 3-in-1 Daily Brief (P1) ──────
@router.get("/risk-gate/policy")
def equity_audit_risk_gate_policy() -> dict[str, Any]:
    """Single source of truth for P0 risk limits, drawdown brake curve, and event POLICY."""
    return {
        "limits": RISK_LIMITS,
        "portfolio_limits": PORTFOLIO_LIMITS,
        "drawdown_tiers": [
            {"min_dd_pct": 0.0, "max_dd_pct": 5.0, "scale": 1.0, "label": "正常全速 (1.0x)"},
            {"min_dd_pct": 5.0, "max_dd_pct": 10.0, "scale": 0.5, "label": "一级降档 (0.5x)"},
            {"min_dd_pct": 10.0, "max_dd_pct": 15.0, "scale": 0.25, "label": "二级降档 (0.25x)"},
            {"min_dd_pct": 15.0, "max_dd_pct": 100.0, "scale": 0.0, "label": "强制空仓 (0x · 需人工解锁)"},
        ],
        "event_policy": EVENT_POLICY,
    }


@router.get("/workbench/summary")
def equity_audit_workbench_summary() -> dict[str, Any]:
    """Ultra-fast (<2ms) summary for the persistent status bar above the main K-line chart."""
    d = _data_dir()
    snap = collect_unified_snapshot(d)
    paper_summary = build_state_summary(d)
    exec_st = get_execution_status(d)
    pb = load_playbook(d)
    pb_syms = list(pb.get("symbols") or [pb.get("symbol", "BTCUSDT")])
    active_regimes = [r for r in list_active_regime_biases(d, pb_syms) if r.get("direction", 0) != 0]
    briefs = load_daily_briefs(d, limit=1)
    latest_brief = briefs[-1] if briefs else None
    return {
        **snap,
        "open_risk_usd": paper_summary.get("open_risk_usd", 0.0),
        "open_risk_pct": paper_summary.get("open_risk_pct", 0.0),
        "max_portfolio_risk_pct": paper_summary.get("max_portfolio_risk_pct", 2.5),
        "gross_leverage": paper_summary.get("gross_leverage", 0.0),
        "ledger_backend": paper_summary.get("ledger_backend", "sqlite_wal"),
        "db_stats": paper_summary.get("db_stats", {}),
        "execution_mode": exec_st["mode"],
        "reconcile_locked": exec_st["reconcile_locked"],
        "playbook_symbols": pb_syms,
        "active_regimes": active_regimes,
        "last_brief": {
            "bjt_time": latest_brief.get("bjt_time"),
            "summary": latest_brief.get("summary"),
            "next_action": latest_brief.get("next_action"),
        } if latest_brief else None,
    }


@router.get("/workbench/ledger")
def equity_audit_workbench_ledger() -> dict[str, Any]:
    """ACID SQLite WAL ledger inspection: portfolio MTM, open risk, correlated buckets & trade stats."""
    d = _data_dir()
    paper_summary = build_state_summary(d)
    ledger = get_ledger_stats(d)
    trade_stats = calc_trade_stats(list(paper_summary.get("closed_trades") or []))
    return {
        "ledger": ledger,
        "portfolio": {
            "equity": paper_summary.get("equity"),
            "cash": paper_summary.get("cash"),
            "unrealized_pnl": paper_summary.get("unrealized_pnl"),
            "drawdown_pct": paper_summary.get("drawdown_pct"),
            "brake_label": paper_summary.get("brake_label"),
            "open_risk_usd": paper_summary.get("open_risk_usd"),
            "open_risk_pct": paper_summary.get("open_risk_pct"),
            "max_portfolio_risk_pct": paper_summary.get("max_portfolio_risk_pct"),
            "gross_leverage": paper_summary.get("gross_leverage"),
            "bucket_net_notional": paper_summary.get("bucket_net_notional"),
        },
        "trade_stats": trade_stats,
        "positions": paper_summary.get("positions") or [],
    }


@router.get("/daily-brief")
def equity_audit_get_daily_briefs(limit: int = 7) -> dict[str, Any]:
    d = _data_dir()
    briefs = load_daily_briefs(d, limit=max(1, min(30, limit)))
    return {
        "briefs": list(reversed(briefs)),
        "latest": briefs[-1] if briefs else None,
        "snapshot": collect_unified_snapshot(d),
    }


@router.post("/daily-brief/run")
async def equity_audit_run_daily_brief(async_mode: bool = True) -> dict[str, Any]:
    d = _data_dir()

    async def _do_brief() -> dict[str, Any]:
        brief = await run_unified_daily_brief(d)
        return {"brief": brief, "briefs": list(reversed(load_daily_briefs(d, limit=7)))}

    if async_mode:
        return start_job("daily_brief", _do_brief, stage="三合一每日复盘生成中...")
    return await _do_brief()


# ── Event State Machine Routes ───────────────────────────────────────────────
@router.get("/events/state")
async def equity_audit_events_state(
    symbol: str = "BTCUSDT",
    market: str = "crypto",
    interval: str = "1h",
) -> dict[str, Any]:
    sym = symbol.upper().strip()
    mkt = market.lower().strip()
    bars = await asyncio.to_thread(_safe_fetch_bars_for_event, sym, mkt, interval, 120)
    structure = event_compute_bar_structure(bars, symbol=sym, market=mkt) if len(bars) >= 20 else None
    return event_get_public_state(
        _data_dir(),
        symbol=sym,
        market=mkt,
        structure=structure,
    )


@router.post("/events/config")
def equity_audit_events_config(req: EventConfigRequest) -> dict[str, Any]:
    patch = {k: v for k, v in req.model_dump().items() if v is not None}
    return event_save_config(_data_dir(), patch)


@router.post("/events/run")
async def equity_audit_events_run(req: EventRunRequest) -> dict[str, Any]:
    """Kick off async event-intelligence cycle (returns job_id in <5ms to avoid Muse proxy timeout)."""
    sym = req.symbol.upper().strip()
    mkt = req.market.lower().strip()
    job_id = uuid.uuid4().hex[:12]
    _EVENT_JOBS[job_id] = {
        "job_id": job_id,
        "status": "running",
        "stage": "正在拉取方程式新闻与金十快讯...",
        "created_at": time.time(),
        "result": None,
        "error": None,
    }
    if len(_EVENT_JOBS) > 32:
        oldest = sorted(_EVENT_JOBS.items(), key=lambda kv: kv[1].get("created_at", 0))[:-24]
        for k, _ in oldest:
            _EVENT_JOBS.pop(k, None)

    async def _worker() -> None:
        try:
            bars = await asyncio.to_thread(_safe_fetch_bars_for_event, sym, mkt, req.interval, req.limit)
            _EVENT_JOBS[job_id]["stage"] = "正在执行实体别名过滤、指纹去重与空间模型研判..."
            res = await event_run_cycle(
                _data_dir(),
                symbol=sym,
                market=mkt,
                interval=req.interval,
                bars=bars,
                force=req.force,
            )
            _EVENT_JOBS[job_id]["status"] = "done"
            _EVENT_JOBS[job_id]["stage"] = "研判完成"
            _EVENT_JOBS[job_id]["result"] = res
        except Exception as exc:
            _EVENT_JOBS[job_id]["status"] = "error"
            _EVENT_JOBS[job_id]["error"] = str(exc) or type(exc).__name__

    asyncio.create_task(_worker())
    return {
        "job_id": job_id,
        "status": "running",
        "stage": _EVENT_JOBS[job_id]["stage"],
    }


@router.get("/events/job/{job_id}")
def equity_audit_events_job(job_id: str) -> dict[str, Any]:
    job = _EVENT_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="事件研判任务不存在或已过期")
    return job


@router.post("/events/ingest")
def equity_audit_events_ingest(req: EventIngestRequest) -> dict[str, Any]:
    return event_ingest_manual_headline(
        _data_dir(),
        title=req.title,
        symbol=req.symbol,
        channel=req.channel,
    )


@router.post("/events/reset")
def equity_audit_events_reset() -> dict[str, Any]:
    event_reset_state(_data_dir())
    return {"ok": True}


@router.post("/events/apply-paper")
def equity_audit_events_apply_paper(req: EventApplyPaperRequest) -> dict[str, Any]:
    """Validate an armed wave plan through P0 hard risk gate and log it to unified paper ledger."""
    data_dir = _data_dir()
    ev_state = load_event_state(data_dir)
    plans = ev_state.get("plans", {})
    target = None
    if req.plan_id:
        for p in plans.values():
            if p.get("id") == req.plan_id:
                target = p
                break
    if not target and req.symbol:
        target = plans.get(req.symbol.upper().strip())
    if not target:
        raise HTTPException(status_code=404, detail="未找到对应的已装配波段计划")

    zone = target.get("entry_zone") or [0.0, 0.0]
    mid_entry = (float(zone[0]) + float(zone[1])) / 2.0
    stop_px = float(target.get("stop_price") or 0.0)
    tp_px = float(target.get("take_profit_price") or 0.0)
    sym = str(target.get("symbol") or "").upper()
    side = str(target.get("side") or "long")

    paper = load_paper_state(data_dir)
    plan_id = str(target.get("id") or "")
    existing_orders = list(paper.get("orders") or [])
    if target.get("status") == "paper_submitted" or (
        plan_id and any(str(o.get("plan_id") or "") == plan_id for o in existing_orders)
    ):
        return {"ok": True, "allowed": True, "duplicate": True, "plan": target}

    def _block(reason_txt: str) -> dict[str, Any]:
        append_audit(
            ev_state,
            ts=time.time(),
            category="paper_blocked",
            action="P0 风控拦截模拟单",
            symbol=sym,
            detail=reason_txt,
            ok=False,
        )
        save_event_state(data_dir, ev_state)
        return {"ok": False, "allowed": False, "gate": {"allowed": False, "reason": reason_txt}, "plan": target}

    if side == "long" and not (stop_px > 0 and stop_px < mid_entry and (tp_px <= 0 or tp_px > mid_entry)):
        return _block(f"多单价位方向错误: entry={mid_entry:.4f}, stop={stop_px:.4f}, tp={tp_px:.4f}")
    if side == "short" and not (stop_px > mid_entry and (tp_px <= 0 or tp_px < mid_entry)):
        return _block(f"空单价位方向错误: entry={mid_entry:.4f}, stop={stop_px:.4f}, tp={tp_px:.4f}")

    cur_positions = list(paper.get("positions") or [])
    max_pos = int(EVENT_POLICY.get("max_positions", 5))
    if len(cur_positions) >= max_pos:
        return _block(f"MaxPositions: 当前模拟盘持仓 {len(cur_positions)} 已达上限 {max_pos}")

    daily_pnl_pct = float(paper.get("daily_pnl_pct") or 0.0)
    tripped = [sw["label"] for sw in evaluate_kill_switches(day_pnl_pct=daily_pnl_pct) if sw.get("tripped")]
    if tripped:
        return _block(f"KillSwitch: {'; '.join(tripped)}")

    cur_equity = float(paper.get("equity") or req.equity_usd)
    peak_eq = float(paper.get("peak_equity") or cur_equity)

    gate = evaluate_pre_trade(
        equity=cur_equity,
        peak=peak_eq,
        entry=mid_entry,
        stop=stop_px,
        spread_bps=0.0,
        data_age_ms=0.0,
    )
    gate_dict = gate.to_dict() if hasattr(gate, "to_dict") else dict(gate)
    if not gate.allowed:
        return _block(str(gate.reason or "未通过 P0 风控"))

    port_gate = evaluate_portfolio_risk(
        equity=cur_equity,
        positions=cur_positions,
        candidate_symbol=sym,
        candidate_side=side,
        candidate_notional=float(gate.recommended_notional or 0.0),
        candidate_risk_usd=float(gate.risk_usd or 0.0),
    )
    gate_dict["portfolio_gate"] = port_gate
    if not port_gate.get("allowed"):
        return _block(str(port_gate.get("reason") or "未通过组合级风控"))

    now_ts = time.time()
    qty = float(gate.recommended_units or 0.0)
    routed = route_order(
        data_dir,
        symbol=sym,
        market="crypto" if sym.endswith(("USDT", "USDC")) else "us",
        side=side,
        entry_price=mid_entry,
        stop_loss=stop_px,
        take_profit=tp_px,
        tp1_price=float(target.get("tp1_price") or 0.0),
        units=qty,
        plan_id=plan_id,
        source="event_state_machine",
        note=str(target.get("reason") or ""),
        mode_override="paper",
    )
    if not routed.get("allowed"):
        return _block(str(routed.get("reason") or "执行路由拦截"))
    paper_entry = routed["order"]
    is_dup = bool(routed.get("duplicate", False))
    paper_entry_compat = {**paper_entry, "qty": paper_entry["units"]}

    target["status"] = "paper_submitted"
    append_audit(
        ev_state,
        ts=now_ts,
        category="paper_submitted",
        action="波段计划提交模拟盘",
        symbol=sym,
        detail=f"{side} {sym} @ {mid_entry:.4f} | SL {stop_px:.4f} | TP {tp_px:.4f} | qty {paper_entry['units']:.6f}",
        ok=True,
    )
    save_event_state(data_dir, ev_state)
    return {"ok": True, "allowed": True, "duplicate": is_dup, "order": paper_entry_compat, "gate": gate_dict, "plan": target}


@router.post("/events/tick")
async def equity_audit_events_tick(req: EventTickRequest, async_mode: bool = True) -> dict[str, Any]:
    """Run scheduler check for hourly patrol and 08:00 BJT unified daily brief (async job by default)."""
    async def _do_tick() -> dict[str, Any]:
        return await run_scheduler_tick(
            _data_dir(),
            fetch_bars_fn=_safe_fetch_bars_for_event,
            force_patrol=req.force_patrol,
            force_review=req.force_review,
        )

    if async_mode:
        stage = "正在执行三合一每日复盘..." if req.force_review else "正在执行自动巡检..."
        return start_job("events_tick", _do_tick, stage=stage)
    return await _do_tick()


class WalkForwardRequest(BaseModel):
    symbol: str = Field(default="BTCUSDT", min_length=1, max_length=24)
    market: str = Field(default="crypto", min_length=1, max_length=16)
    interval: str = Field(default="1h", min_length=1, max_length=10)
    limit: int = Field(default=300, ge=100, le=1000)
    folds: int = Field(default=3, ge=2, le=5)
    fee_bps: float = Field(default=10.0, ge=0.0, le=100.0)
    stop_atr_mult: float = Field(default=2.0, ge=0.8, le=6.0)
    rules: list[str] | None = None


@router.post("/walk-forward/run")
def equity_audit_walk_forward_run(req: WalkForwardRequest) -> dict[str, Any]:
    """Pure-code 3-fold rolling Walk-Forward OOS falsification across all strategy rules (<1s, zero LLM)."""
    bars = _safe_fetch_bars_for_event(req.symbol, req.market, req.interval, req.limit)
    if len(bars) < 90:
        raise HTTPException(status_code=400, detail=f"可用 K 线不足（仅 {len(bars)} 根，至少需要 90 根）")
    rules = [r for r in (req.rules or list(ALL_STRATEGY_RULES)) if r in ALL_STRATEGY_RULES]
    res = compare_rules_walk_forward(
        bars,
        rules=rules or list(ALL_STRATEGY_RULES),
        folds=req.folds,
        fee_bps=req.fee_bps,
        stop_atr_mult=req.stop_atr_mult,
        market=req.market,
        interval=req.interval,
    )
    return {
        "symbol": req.symbol.upper(),
        "market": req.market.lower(),
        "interval": req.interval,
        **res,
    }


class ExecutionModeRequest(BaseModel):
    mode: str = Field(..., min_length=3, max_length=16)


class ReconcileRequest(BaseModel):
    force_unlock: bool = False
    exchange_positions: list[dict[str, Any]] | None = None


class MultiTickRequest(BaseModel):
    symbols: list[str] | None = None
    interval: str = Field(default="1h", min_length=1, max_length=10)
    limit: int = Field(default=120, ge=60, le=300)


@router.get("/execution/status")
def equity_audit_execution_status() -> dict[str, Any]:
    """Return unified OrderRouter mode, reconcile lock status, watchlist symbols & active Regimes."""
    d = _data_dir()
    exec_st = get_execution_status(d)
    pb = load_playbook(d)
    syms = list(pb.get("symbols") or [pb.get("symbol", "BTCUSDT")])
    from app.services.microstructure_gates import get_earnings_calendar
    from app.services.workbench_db import connect_db, _get_kv

    with connect_db(d) as _c:
        last_decay = _get_kv(_c, "last_alpha_decay", None)
    return {
        **exec_st,
        "playbook_symbols": syms,
        "playbook_auto_enabled": bool(pb.get("enabled", False)),
        "poll_interval_sec": int(pb.get("poll_interval_sec") or 300),
        "allow_us_short": bool(pb.get("allow_us_short", False)),
        "crypto_leverage": float(pb.get("crypto_leverage") or 1.5),
        "active_regimes": list_active_regime_biases(d, syms),
        "alpha_decay": last_decay,
        "earnings_calendar": get_earnings_calendar(d),
    }


@router.post("/execution/mode")
def equity_audit_set_execution_mode(req: ExecutionModeRequest) -> dict[str, Any]:
    try:
        return set_execution_mode(_data_dir(), req.mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/execution/reconcile")
def equity_audit_run_reconcile(req: ReconcileRequest) -> dict[str, Any]:
    return reconcile_positions(
        _data_dir(),
        exchange_positions=req.exchange_positions,
        force_unlock=req.force_unlock,
    )


@router.post("/auto-trader/multi-tick")
def equity_audit_auto_trader_multi_tick(req: MultiTickRequest) -> dict[str, Any]:
    """Phase 5: Coordinated multi-symbol tick with shared live MTM, Regime Gate & 1.5R TP1/BE."""
    d = _data_dir()
    pb = load_playbook(d)
    syms = [str(s).upper().strip() for s in (req.symbols or pb.get("symbols") or [pb.get("symbol", "BTCUSDT")]) if str(s).strip()]
    bars_by_sym: dict[str, list[dict[str, Any]]] = {}
    for sym in syms[:10]:
        mkt = "crypto" if sym.endswith(("USDT", "USDC")) else "us"
        bars_by_sym[sym] = _safe_fetch_bars_for_event(sym, mkt, req.interval, req.limit)
    return run_multi_symbol_paper_tick(d, bars_by_sym, fetch_live_funding=True)


class AblationRequest(BaseModel):
    symbol: str = Field(default="BTCUSDT", min_length=1, max_length=32)
    market: str = Field(default="crypto", min_length=2, max_length=16)
    interval: str = Field(default="1h", min_length=1, max_length=10)
    rule: str = Field(default="trend50", min_length=2, max_length=40)
    limit: int = Field(default=240, ge=100, le=500)
    folds: int = Field(default=3, ge=2, le=5)
    fee_bps: float = Field(default=10.0, ge=0.0, le=100.0)
    stop_atr_mult: float = Field(default=2.0, ge=0.5, le=6.0)


class AlphaDecayCheckRequest(BaseModel):
    min_trades: int = Field(default=20, ge=5, le=100)
    oos_baseline_r: float = Field(default=0.20, ge=-1.0, le=3.0)
    oos_baseline_slip_bps: float = Field(default=6.0, ge=0.5, le=50.0)
    auto_demote: bool = True


class EarningsCalendarRequest(BaseModel):
    entries: dict[str, str] = Field(default_factory=dict)


@router.post("/walk-forward/ablation")
def equity_audit_walk_forward_ablation(req: AblationRequest) -> dict[str, Any]:
    """Phase 7: 3-arm OOS Ablation comparing Baseline vs +1.5R TP1/Trailing vs +Regime Gate."""
    from app.api.equity_audit import _safe_fetch_bars_for_event
    from app.services.trial_governance import run_walk_forward_ablation

    bars = _safe_fetch_bars_for_event(req.symbol.upper(), req.market.lower(), req.interval, req.limit)
    if len(bars) < 90:
        raise HTTPException(status_code=400, detail=f"可用 K 线不足 90 根（仅 {len(bars)} 根），无法执行三组消融验证")
    return run_walk_forward_ablation(
        bars,
        req.rule,
        folds=req.folds,
        fee_bps=req.fee_bps,
        stop_atr_mult=req.stop_atr_mult,
        market=req.market.lower(),
        interval=req.interval,
    )


@router.post("/execution/alpha-decay/check")
def equity_audit_alpha_decay_check(req: AlphaDecayCheckRequest) -> dict[str, Any]:
    """Phase 7: Evaluate rolling realized pnl_r & slippage vs OOS baseline; auto-demote to SHADOW on decay."""
    from app.services.microstructure_gates import evaluate_alpha_decay_and_demote

    return evaluate_alpha_decay_and_demote(
        _data_dir(),
        min_trades=req.min_trades,
        oos_baseline_r=req.oos_baseline_r,
        oos_baseline_slip_bps=req.oos_baseline_slip_bps,
        auto_demote=req.auto_demote,
    )


@router.post("/execution/earnings-calendar")
def equity_audit_set_earnings_calendar(req: EarningsCalendarRequest) -> dict[str, Any]:
    """Phase 7: Register or clear upcoming US equity earnings dates for 24h blackout protection."""
    from app.services.microstructure_gates import set_earnings_calendar

    cal = set_earnings_calendar(_data_dir(), req.entries)
    return {"ok": True, "earnings_calendar": cal}
