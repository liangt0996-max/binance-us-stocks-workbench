"""24×7 美股代币化模拟盘策略调度与一键选策略运行引擎。

对齐加密货币模拟盘 (`crypto_scheduler.py`) 的交互体验：
- 支持在美股 24×7 模拟盘中直接自由选择全部内置美股仓位管理预设（含巴比Q轮动 QQQ ↔ BRK.B、
  美股科技+防御回撤加仓、多子策略强弱轮动、美股七巨头定时定投）及可选自定义标的覆盖；
- 支持「立即计算最新信号并调仓一次」与「后台按间隔自动定时调仓」；
- 状态与最近运行日志持久化至 ``backend/data_cache/us_paper_scheduler.json``。
"""
from __future__ import annotations

import copy
import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.binance_equity.position_mgmt_engine import (
    DEFAULT_PRESETS,
    run_position_mgmt_backtest,
)
from app.binance_equity.tokenized_paper import (
    get_tokenized_paper_account,
    rebalance_tokenized_paper,
)

logger = logging.getLogger(__name__)

_CACHE_DIR = Path(__file__).resolve().parents[2] / "data_cache"
_STATE_PATH = _CACHE_DIR / "us_paper_scheduler.json"

_LOCK = threading.RLock()
_STOP_EVENT = threading.Event()
_THREAD: threading.Thread | None = None

_DEFAULT_STATE: dict[str, Any] = {
    "running": False,
    "preset_id": "babiq_qqq_brkb_rotation",
    "preset_name": "巴比Q轮动 (QQQ ↔ BRK.B · 9组Bias多因子轮动)",
    "rebalance_interval_hours": 24,
    "custom_symbols": [],
    "days": 365,
    "last_run_at": None,
    "next_run_at": None,
    "last_error": None,
    "last_fills_count": 0,
    "last_holdings": [],
    "last_metrics": None,
    "run_count": 0,
    "recent_logs": [],
}


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def _get_preset(preset_id: str) -> dict[str, Any]:
    for p in DEFAULT_PRESETS:
        if p["id"] == preset_id:
            return copy.deepcopy(p)
    valid = ", ".join(p["id"] for p in DEFAULT_PRESETS)
    raise ValueError(f"未知美股策略预设 '{preset_id}'，可选：{valid}")


def _load_state_unlocked() -> dict[str, Any]:
    state = copy.deepcopy(_DEFAULT_STATE)
    if _STATE_PATH.exists():
        try:
            raw = json.loads(_STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                state.update(raw)
        except Exception as exc:
            logger.debug("Failed to read us_paper_scheduler.json: %s", exc)
    # Process restart safety: background thread is only alive if _THREAD is running
    if _THREAD is None or not _THREAD.is_alive():
        state["running"] = False
    return state


def _save_state_unlocked(state: dict[str, Any]) -> None:
    try:
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        logger.debug("Failed to write us_paper_scheduler.json: %s", exc)


def _parse_custom_symbols(raw: list[str] | str | None) -> list[str]:
    if not raw:
        return []
    items = raw.split(",") if isinstance(raw, str) else list(raw)
    out: list[str] = []
    seen: set[str] = set()
    for s in items:
        sym = str(s or "").strip().upper()
        if sym and sym not in seen:
            seen.add(sym)
            out.append(sym)
    return out


def get_us_paper_scheduler_status() -> dict[str, Any]:
    with _LOCK:
        return _load_state_unlocked()


def run_us_paper_strategy_once(
    preset_id: str = "babiq_qqq_brkb_rotation",
    custom_symbols: list[str] | str | None = None,
    days: int = 365,
    rebalance: bool = True,
    trigger: str = "manual",
) -> dict[str, Any]:
    """Compute latest target holdings for the chosen US strategy preset and optionally rebalance 24×7 paper."""
    preset = _get_preset(preset_id)
    syms = _parse_custom_symbols(custom_symbols)
    pool = copy.deepcopy(preset["strategy_pool"])

    if syms:
        if preset["position_strategy"] == "MultiRotationStrategy" and len(syms) >= 2:
            # Build one single-symbol sleeve per custom symbol for multi-rotation
            w = round(1.0 / len(syms), 4)
            pool = [
                {
                    "name": f"{sym}单标的",
                    "factor_type": "only_symbol",
                    "lookback_days": 20,
                    "hold_days": 2,
                    "top_n": 1,
                    "cap_weight": w,
                    "exit_cooldown": 0,
                    "max_hold_days": 0,
                    "re_timing_ma": 0,
                    "symbols": [sym],
                }
                for sym in syms
            ]
        else:
            for sub in pool:
                sub["symbols"] = list(syms)

    eff_days = max(60, min(1825, int(days or preset.get("days", 365))))
    now = _now_utc()

    try:
        report = run_position_mgmt_backtest(
            strategy_pool=pool,
            position_strategy=preset["position_strategy"],
            rotation_lookback=int(preset.get("rotation_lookback", 20)),
            rate_limit=float(preset.get("rate_limit", 1.0)),
            initial_cash_usdc=float(preset.get("initial_cash_usdc", 10000.0)),
            fee_bps=float(preset.get("fee_bps", 6.0)),
            slippage_bps=float(preset.get("slippage_bps", 4.0)),
            days=eff_days,
            capital_flow=preset.get("capital_flow"),
        )
        holdings = report.get("latest_holdings") or []
        metrics = report.get("metrics") or {}

        rebalance_res: dict[str, Any] | None = None
        fills_count = 0
        if rebalance:
            targets = [
                {"symbol": h["symbol"], "weight_pct": float(h["weight_pct"])}
                for h in holdings
                if float(h.get("weight_pct") or 0.0) > 0
            ]
            rebalance_res = rebalance_tokenized_paper(
                targets=targets,
                reason=f"us_strategy_{preset_id}",
            )
            fills_count = int(rebalance_res.get("fills_count") or 0)
            account = rebalance_res.get("account") or get_tokenized_paper_account()
        else:
            account = get_tokenized_paper_account()

        summary_str = (
            ", ".join(f"{h['symbol']} {h['weight_pct']:.1f}%" for h in holdings)
            if holdings
            else "空仓观望 (0%)"
        )
        log_entry = {
            "timestamp": _iso(now),
            "trigger": trigger,
            "preset_id": preset_id,
            "preset_name": preset["name"],
            "status": "ok",
            "fills_count": fills_count,
            "summary": summary_str,
        }

        with _LOCK:
            st = _load_state_unlocked()
            st["preset_id"] = preset_id
            st["preset_name"] = preset["name"]
            st["custom_symbols"] = syms
            st["days"] = eff_days
            st["last_run_at"] = _iso(now)
            st["last_error"] = None
            st["last_fills_count"] = fills_count
            st["last_holdings"] = holdings
            st["last_metrics"] = {
                "total_return_pct": metrics.get("total_return_pct"),
                "annual_return_pct": metrics.get("annual_return_pct"),
                "max_drawdown_pct": metrics.get("max_drawdown_pct"),
                "sharpe_ratio": metrics.get("sharpe_ratio"),
            }
            st["run_count"] = int(st.get("run_count") or 0) + 1
            if st.get("running"):
                interval_h = max(1, int(st.get("rebalance_interval_hours") or 24))
                st["next_run_at"] = _iso(now + timedelta(hours=interval_h))
            logs = [log_entry] + list(st.get("recent_logs") or [])
            st["recent_logs"] = logs[:30]
            _save_state_unlocked(st)
            status_copy = copy.deepcopy(st)

        return {
            "status": status_copy,
            "account": account,
            "latest_holdings": holdings,
            "metrics": metrics,
            "fills_count": fills_count,
            "rebalance": rebalance_res,
        }
    except Exception as exc:
        err_msg = str(exc)
        log_entry = {
            "timestamp": _iso(now),
            "trigger": trigger,
            "preset_id": preset_id,
            "preset_name": preset["name"],
            "status": "error",
            "fills_count": 0,
            "summary": err_msg[:200],
        }
        with _LOCK:
            st = _load_state_unlocked()
            st["last_run_at"] = _iso(now)
            st["last_error"] = err_msg
            logs = [log_entry] + list(st.get("recent_logs") or [])
            st["recent_logs"] = logs[:30]
            _save_state_unlocked(st)
        raise


def _scheduler_loop() -> None:
    while not _STOP_EVENT.is_set():
        try:
            should_run = False
            preset_id = "babiq_qqq_brkb_rotation"
            custom_syms: list[str] = []
            days = 365
            with _LOCK:
                st = _load_state_unlocked()
                if not st.get("running"):
                    break
                next_iso = st.get("next_run_at")
                preset_id = str(st.get("preset_id") or "babiq_qqq_brkb_rotation")
                custom_syms = list(st.get("custom_symbols") or [])
                days = int(st.get("days") or 365)
                if next_iso:
                    try:
                        next_dt = datetime.fromisoformat(next_iso)
                        if _now_utc() >= next_dt:
                            should_run = True
                    except Exception:
                        should_run = True
                else:
                    should_run = True

            if should_run:
                try:
                    run_us_paper_strategy_once(
                        preset_id=preset_id,
                        custom_symbols=custom_syms,
                        days=days,
                        rebalance=True,
                        trigger="scheduled",
                    )
                except Exception as exc:
                    logger.warning("Scheduled US paper run failed: %s", exc)
                    with _LOCK:
                        st = _load_state_unlocked()
                        if st.get("running"):
                            interval_h = max(1, int(st.get("rebalance_interval_hours") or 24))
                            st["next_run_at"] = _iso(_now_utc() + timedelta(hours=interval_h))
                            _save_state_unlocked(st)
        except Exception as exc:
            logger.debug("US paper scheduler loop error: %s", exc)
        _STOP_EVENT.wait(30.0)


def start_us_paper_scheduler(
    preset_id: str = "babiq_qqq_brkb_rotation",
    rebalance_interval_hours: int = 24,
    custom_symbols: list[str] | str | None = None,
    days: int = 365,
    run_immediately: bool = True,
) -> dict[str, Any]:
    """Start (or reconfigure) automated 24×7 US tokenized paper strategy execution."""
    global _THREAD
    preset = _get_preset(preset_id)
    syms = _parse_custom_symbols(custom_symbols)
    interval_h = max(1, min(168, int(rebalance_interval_hours or 24)))
    eff_days = max(60, min(1825, int(days or preset.get("days", 365))))
    now = _now_utc()

    with _LOCK:
        st = _load_state_unlocked()
        st["running"] = True
        st["preset_id"] = preset_id
        st["preset_name"] = preset["name"]
        st["rebalance_interval_hours"] = interval_h
        st["custom_symbols"] = syms
        st["days"] = eff_days
        st["last_error"] = None
        st["next_run_at"] = _iso(now + timedelta(hours=interval_h))
        _save_state_unlocked(st)

        if _THREAD is None or not _THREAD.is_alive():
            _STOP_EVENT.clear()
            _THREAD = threading.Thread(target=_scheduler_loop, name="us-paper-scheduler", daemon=True)
            _THREAD.start()

    if run_immediately:
        return run_us_paper_strategy_once(
            preset_id=preset_id,
            custom_symbols=syms,
            days=eff_days,
            rebalance=True,
            trigger="start_immediate",
        )

    return {
        "status": get_us_paper_scheduler_status(),
        "account": get_tokenized_paper_account(),
        "latest_holdings": get_us_paper_scheduler_status().get("last_holdings") or [],
        "fills_count": 0,
    }


def stop_us_paper_scheduler() -> dict[str, Any]:
    global _THREAD
    _STOP_EVENT.set()
    with _LOCK:
        st = _load_state_unlocked()
        st["running"] = False
        st["next_run_at"] = None
        _save_state_unlocked(st)
        out = copy.deepcopy(st)
    _THREAD = None
    return out
