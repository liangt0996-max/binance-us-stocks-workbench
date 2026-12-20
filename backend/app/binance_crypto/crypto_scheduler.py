"""24x7 Binance Crypto Multi-Strategy Auto-Rebalance Scheduler (Paper / Dry-Run / Live-Guarded).

Provides an embedded lightweight daemon thread inside FastAPI for scheduled multi-factor
rebalancing without modifying ``backend/frameworks/position_mgmt_trading/``:
- Supports multiple concurrent isolated strategy sub-accounts (keyed by ``account_id``),
  so running multiple strategies never overwrites each other's positions, cash, PnL, or logs.
- Defaults to ``enabled=False`` and ``mode="paper"`` (safe out of the box).
- Supports ``paper`` (executes 24x7 crypto paper rebalance into that account's isolated ledger),
  ``dry_run`` (computes target weights and live reconcile diff without placing orders), and
  ``live`` (requires configured Binance API keys and explicit ``allow_live_orders=True`` confirmation).
- Persists per-account configuration and last 25 cycle logs to ``backend/data_cache/crypto_scheduler_state.json``.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .crypto_client import get_crypto_live_status, submit_crypto_live_order
from .crypto_paper import (
    _sanitize_account_id,
    get_crypto_paper_account_meta,
    infer_preset_id_from_identity,
    rebalance_crypto_paper_to_weights,
    update_crypto_paper_account_meta,
)
from .multi_factor_backtest import CRYPTO_PRESETS, run_crypto_multi_factor_backtest
from .monitor_bridge import emit_crypto_rebalance_events
from .quantclass_bridge import build_live_reconcile_diff, enrich_symbols_for_preset, fetch_active_usdt_universe
from .signal_scorecard import record_signal_observation

STATE_PATH = Path(__file__).resolve().parents[2] / "data_cache" / "crypto_scheduler_state.json"

_LOCK = threading.Lock()
_WORKER_THREAD: Optional[threading.Thread] = None
_STOP_EVENT = threading.Event()


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def compute_next_candle_close_utc(
    interval: str = "1h",
    interval_hours: int = 1,
    now_utc: Optional[datetime] = None,
    buffer_sec: int = 20,
) -> datetime:
    """Compute the next strict UTC candle-close execution timestamp (+buffer_sec for bar settlement).

    Examples (buffer_sec=20):
    - 1h (interval_hours=1) at 14:35:00 UTC -> 15:00:20 UTC
    - 4h (interval_hours=4) at 14:35:00 UTC -> 16:00:20 UTC
    - 1d (interval_hours=24) at 14:35:00 UTC -> next day 00:00:20 UTC
    """
    ref = now_utc or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    else:
        ref = ref.astimezone(timezone.utc)

    iv = (interval or "1h").lower()
    if iv == "1d":
        step_hours = max(24, int(interval_hours or 24))
    elif iv == "4h":
        step_hours = max(4, int(interval_hours or 4))
    else:
        step_hours = max(1, int(interval_hours or 1))

    if step_hours >= 24:
        day_start = ref.replace(hour=0, minute=0, second=0, microsecond=0)
        candidate = day_start + timedelta(seconds=buffer_sec)
        if candidate <= ref:
            candidate = day_start + timedelta(days=1, seconds=buffer_sec)
        return candidate

    day_start = ref.replace(hour=0, minute=0, second=0, microsecond=0)
    hours_since_midnight = ref.hour
    next_slot_hour = ((hours_since_midnight // step_hours) + 1) * step_hours
    candidate = day_start + timedelta(hours=next_slot_hour, seconds=buffer_sec)
    # If we are still before the current slot's buffer (e.g. 14:00:05 < 14:00:20), run at 14:00:20
    curr_slot_hour = (hours_since_midnight // step_hours) * step_hours
    curr_candidate = day_start + timedelta(hours=curr_slot_hour, seconds=buffer_sec)
    if curr_candidate > ref:
        return curr_candidate
    return candidate


def _resolve_initial_task_defaults(account_id: str = "default") -> tuple[str, str, int, float]:
    aid = _sanitize_account_id(account_id)
    valid_ids = list(CRYPTO_PRESETS.keys())
    preset_id = "crypto_82694_qinyueyin"
    interval = "1h"
    leverage = 0.5

    if aid != "default":
        meta = get_crypto_paper_account_meta(aid)
        if meta:
            mp = str(meta.get("preset_id") or "").strip()
            if mp in CRYPTO_PRESETS:
                preset_id = mp
            miv = str(meta.get("interval") or "").lower().strip()
            if miv in ("1h", "4h", "1d"):
                interval = miv
            try:
                mlev = float(meta.get("leverage") or 0)
                if mlev > 0:
                    leverage = max(0.1, min(5.0, mlev))
            except Exception:
                pass
        else:
            inferred = infer_preset_id_from_identity(aid, valid_presets=valid_ids)
            if inferred and inferred in CRYPTO_PRESETS:
                preset_id = inferred
                leverage = float(CRYPTO_PRESETS[inferred].get("leverage") or 1.0)

    iv_hours = 1 if interval == "1h" else (4 if interval == "4h" else 24)
    return preset_id, interval, iv_hours, leverage


def _default_task_state(account_id: str = "default") -> Dict[str, Any]:
    preset_id, interval, iv_hours, leverage = _resolve_initial_task_defaults(account_id)
    return {
        "account_id": account_id,
        "enabled": False,
        "mode": "paper",  # paper | dry_run | live
        "preset_id": preset_id,
        "interval": interval,
        "interval_hours": iv_hours,
        "leverage": leverage,
        "allow_live_orders": False,
        "schedule_mode": "candle_close_utc",
        "next_run_at": None,
        "last_run_at": None,
        "last_status": "idle",
        "last_message": "调度器未启动（默认安全关闭）",
        "last_signal_audit": None,
        "logs": [],
    }


def _load_store_unlocked() -> Dict[str, Any]:
    """Load v2 multi-task store, auto-migrating legacy flat v1 state into tasks['default']."""
    if STATE_PATH.exists():
        try:
            raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                if isinstance(raw.get("tasks"), dict):
                    tasks: Dict[str, Dict[str, Any]] = {}
                    for k, v in raw["tasks"].items():
                        aid = _sanitize_account_id(k)
                        if isinstance(v, dict):
                            merged = _default_task_state(aid)
                            merged.update(v)
                            merged["account_id"] = aid
                            tasks[aid] = merged
                    if "default" not in tasks:
                        tasks["default"] = _default_task_state("default")
                    return {"version": 2, "tasks": tasks}
                # Legacy v1 flat state migration
                legacy = _default_task_state("default")
                legacy.update(raw)
                legacy["account_id"] = "default"
                return {"version": 2, "tasks": {"default": legacy}}
        except Exception:
            pass
    return {"version": 2, "tasks": {"default": _default_task_state("default")}}


def _save_store_unlocked(store: Dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tasks = store.get("tasks") or {}
    for aid, task in tasks.items():
        task["account_id"] = aid
        task["logs"] = list(task.get("logs") or [])[:25]
    STATE_PATH.write_text(json.dumps({"version": 2, "tasks": tasks}, ensure_ascii=False, indent=2), encoding="utf-8")


def _get_or_init_task_unlocked(store: Dict[str, Any], account_id: Optional[str]) -> Dict[str, Any]:
    aid = _sanitize_account_id(account_id)
    tasks = store.setdefault("tasks", {})
    if aid not in tasks:
        tasks[aid] = _default_task_state(aid)
    return tasks[aid]


def _any_task_enabled(store: Dict[str, Any]) -> bool:
    return any(bool(t.get("enabled")) for t in (store.get("tasks") or {}).values())


def get_scheduler_status_unlocked(task: Dict[str, Any]) -> Dict[str, Any]:
    next_run_str = None
    if task.get("enabled"):
        nxt = compute_next_candle_close_utc(
            interval=str(task.get("interval") or "1h"),
            interval_hours=int(task.get("interval_hours") or 1),
        )
        next_run_str = nxt.strftime("%Y-%m-%d %H:%M:%S UTC")
    return {
        **task,
        "schedule_mode": "candle_close_utc",
        "next_run_at": next_run_str,
        "worker_alive": bool(_WORKER_THREAD and _WORKER_THREAD.is_alive() and task.get("enabled")),
    }


def get_scheduler_status(account_id: str = "default") -> Dict[str, Any]:
    with _LOCK:
        store = _load_store_unlocked()
        task = _get_or_init_task_unlocked(store, account_id)
        return get_scheduler_status_unlocked(task)


def list_scheduler_tasks() -> Dict[str, Dict[str, Any]]:
    with _LOCK:
        store = _load_store_unlocked()
        return {
            aid: get_scheduler_status_unlocked(task)
            for aid, task in (store.get("tasks") or {}).items()
        }


def delete_scheduler_task(account_id: str) -> None:
    aid = _sanitize_account_id(account_id)
    if aid == "default":
        return
    with _LOCK:
        store = _load_store_unlocked()
        tasks = store.get("tasks") or {}
        if aid in tasks:
            del tasks[aid]
            _save_store_unlocked(store)
            _ensure_worker_state(_any_task_enabled(store))


def run_scheduler_cycle_now(
    preset_id: Optional[str] = None,
    mode: Optional[str] = None,
    interval: Optional[str] = None,
    leverage: Optional[float] = None,
    account_id: str = "default",
) -> Dict[str, Any]:
    """Execute one immediate rebalance/reconcile cycle for a specific isolated strategy account."""
    aid = _sanitize_account_id(account_id)
    with _LOCK:
        store = _load_store_unlocked()
        task = _get_or_init_task_unlocked(store, aid)
        eff_preset = preset_id or task["preset_id"]
        eff_mode = (mode or task["mode"]).lower()
        eff_interval = (interval or task.get("interval") or "1h").lower()
        eff_leverage = float(leverage if leverage is not None else (task.get("leverage") or 1.0))

        if eff_preset not in CRYPTO_PRESETS:
            raise ValueError(f"未知的加密货币预设策略: {eff_preset}")
        if eff_mode not in ("paper", "dry_run", "live"):
            raise ValueError("调度模式仅支持 paper / dry_run / live")
        if eff_interval not in ("1h", "4h", "1d"):
            raise ValueError("K 线周期仅支持 1h / 4h / 1d")

        task["preset_id"] = eff_preset
        task["mode"] = eff_mode
        task["interval"] = eff_interval
        task["leverage"] = max(0.1, min(5.0, eff_leverage))

        preset = CRYPTO_PRESETS[eff_preset]
        ts = _utc_now()
        try:
            # Rolling lookback window: 45d (~1080 bars) on 1h so 600H factors (UpVolumeRatio/CorrBTC) have full warm-up
            now_utc = datetime.now(timezone.utc)
            lookback_days = 45 if eff_interval == "1h" else (90 if eff_interval == "4h" else 180)
            start_str = (now_utc - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
            end_str = now_utc.strftime("%Y-%m-%d")
            # Use dynamic active USDT universe (top 60) + event-driven full-market enrichment
            eff_mtype = str(preset.get("market_type") or "swap")
            uni_res = fetch_active_usdt_universe(top_n=60, market_type=eff_mtype)
            dyn_symbols = list(uni_res.get("symbols") or [])
            dyn_symbols, enrich_meta = enrich_symbols_for_preset(eff_preset, dyn_symbols, market_type=eff_mtype)
            if dyn_symbols and "BTC-USDT" not in dyn_symbols:
                dyn_symbols.insert(0, "BTC-USDT")
            bt = run_crypto_multi_factor_backtest(
                preset_id=eff_preset,
                interval=eff_interval,
                start_date=start_str,
                end_date=end_str,
                symbols=dyn_symbols or None,
                leverage=task["leverage"],
            )
            target_weights = {
                p["symbol"]: float(p["weight"]) for p in bt.get("latest_positions", [])
            }
            if target_weights:
                try:
                    entry_px = {
                        p["symbol"]: float(p.get("close") or p.get("price") or 0.0)
                        for p in bt.get("latest_positions", [])
                        if float(p.get("close") or p.get("price") or 0.0) > 0
                    }
                    record_signal_observation(
                        account_id=aid,
                        preset_id=eff_preset,
                        interval=eff_interval,
                        target_weights=target_weights,
                        entry_prices=entry_px or None,
                    )
                except Exception:
                    pass
            signal_audit = dict(bt.get("signal_audit") or {
                "latest_bar_time": "",
                "interval": eff_interval,
                "market_type": preset.get("market_type", "swap"),
                "sources": list((bt.get("data_audit") or {}).get("sources") or []),
                "universe_count": int((bt.get("config") or {}).get("symbols_count", 0)),
                "pre_filter_passed_count": 0,
                "post_filter_passed_count": 0,
                "post_filter_passed": True,
                "selected_count": len(target_weights),
                "selected_symbols": list(target_weights.keys()),
                "is_flat_cash": len(target_weights) == 0,
            })
            if enrich_meta.get("added_count", 0) > 0 or enrich_meta.get("reason") != "none":
                signal_audit["universe_enrichment"] = enrich_meta
            executed_count = 0
            detail = ""

            if eff_mode == "paper":
                reb = rebalance_crypto_paper_to_weights(
                    target_weights=target_weights,
                    market_type=preset.get("market_type", "swap"),
                    leverage=task["leverage"],
                    source_strategy=f"scheduler:{eff_preset}",
                    account_id=aid,
                )
                update_crypto_paper_account_meta(
                    account_id=aid,
                    preset_id=eff_preset,
                    interval=eff_interval,
                    leverage=task["leverage"],
                )
                executed_count = int(reb.get("executed_count", len(reb.get("executed_trades", []))))
                if not target_weights:
                    reason = "BTCBias 择时拦截" if not signal_audit.get("post_filter_passed", True) else "无符合原版因子条件币种"
                    detail = f"模拟盘空仓观望（{reason}，已平仓/调仓 {executed_count} 笔）"
                else:
                    detail = f"模拟盘整点调仓完成，执行 {executed_count} 笔，目标持仓 {len(target_weights)} 个币种"
            elif eff_mode == "dry_run":
                diff = build_live_reconcile_diff(target_weights)
                actionable = [d for d in diff.get("diffs", []) if d["suggested_action"] != "HOLD"]
                executed_count = len(actionable)
                if diff.get("configured"):
                    detail = f"演练模式：已对账币安实盘账户（权益 ${diff['equity_usdt']}），建议调仓 {executed_count} 笔（未实际下单）"
                else:
                    detail = f"演练模式：已生成 {len(target_weights)} 个目标仓位权重（未配置币安 API Key，仅记录日志）"
            else:
                live_st = get_crypto_live_status()
                if not live_st.get("configured") or not task.get("allow_live_orders"):
                    raise ValueError("实盘自动模式需要同时配置币安 API Key 并显式勾选 allow_live_orders=true")
                diff = build_live_reconcile_diff(target_weights)
                actionable = [d for d in diff.get("diffs", []) if d["suggested_action"] in ("BUY", "SELL", "CLOSE")]
                order_errs = []
                for item in actionable:
                    side = "BUY" if item["delta_usdt"] > 0 else "SELL"
                    try:
                        submit_crypto_live_order(
                            symbol=item["symbol"],
                            market_type=preset.get("market_type", "swap"),
                            side=side,
                            order_type="MARKET",
                            quote_order_qty=abs(float(item["delta_usdt"])),
                            leverage=max(1, int(round(float(task.get("leverage") or 1)))),
                            reduce_only=(item["suggested_action"] == "CLOSE"),
                            dry_run=False,
                        )
                        executed_count += 1
                    except Exception as oe:
                        order_errs.append(f"{item['symbol']}: {oe}")
                detail = f"实盘自动调仓执行 {executed_count}/{len(actionable)} 笔" + (
                    f"，异常: {'; '.join(order_errs[:3])}" if order_errs else ""
                )

            log_entry = {
                "time": ts,
                "account_id": aid,
                "preset_id": eff_preset,
                "interval": eff_interval,
                "mode": eff_mode,
                "status": "OK",
                "target_count": len(target_weights),
                "executed_orders": executed_count,
                "detail": detail,
                "signal_audit": signal_audit,
            }
            task["last_run_at"] = ts
            task["last_status"] = "OK"
            task["last_message"] = detail
            task["last_signal_audit"] = signal_audit
            task["logs"] = [log_entry] + list(task.get("logs") or [])
            _save_store_unlocked(store)
            try:
                emit_crypto_rebalance_events(
                    account_id=aid,
                    preset_id=eff_preset,
                    mode=eff_mode,
                    selected_symbols=list(target_weights.keys()),
                    orders_count=executed_count,
                    signal_audit=signal_audit,
                )
            except Exception:
                pass
            return {"log": log_entry, "status": get_scheduler_status_unlocked(task)}
        except Exception as exc:
            log_entry = {
                "time": ts,
                "account_id": aid,
                "preset_id": eff_preset,
                "interval": eff_interval,
                "mode": eff_mode,
                "status": "ERROR",
                "target_count": 0,
                "executed_orders": 0,
                "detail": str(exc),
            }
            task["last_run_at"] = ts
            task["last_status"] = "ERROR"
            task["last_message"] = str(exc)
            task["logs"] = [log_entry] + list(task.get("logs") or [])
            _save_store_unlocked(store)
            try:
                emit_crypto_rebalance_events(
                    account_id=aid,
                    preset_id=eff_preset,
                    mode=eff_mode,
                    selected_symbols=[],
                    orders_count=0,
                    error=str(exc),
                )
            except Exception:
                pass
            return {"log": log_entry, "status": get_scheduler_status_unlocked(task)}


def _scheduler_loop() -> None:
    # Map account_id -> next UTC epoch timestamp aligned strictly to candle close + 20s
    next_run_epoch: Dict[str, float] = {}
    while not _STOP_EVENT.is_set():
        with _LOCK:
            store = _load_store_unlocked()
            tasks = store.get("tasks") or {}
            enabled_tasks = {aid: dict(t) for aid, t in tasks.items() if t.get("enabled")}

        if not enabled_tasks:
            break

        now_utc = datetime.now(timezone.utc)
        now_ts = now_utc.timestamp()
        # Clean up disabled/deleted tasks
        for aid in list(next_run_epoch.keys()):
            if aid not in enabled_tasks:
                del next_run_epoch[aid]

        due_accounts: List[str] = []
        for aid, t in enabled_tasks.items():
            iv = str(t.get("interval") or "1h")
            iv_hours = int(t.get("interval_hours", 1))
            if aid not in next_run_epoch:
                next_run_epoch[aid] = compute_next_candle_close_utc(iv, iv_hours, now_utc=now_utc).timestamp()
            elif now_ts >= next_run_epoch[aid]:
                due_accounts.append(aid)
                next_run_epoch[aid] = compute_next_candle_close_utc(
                    iv, iv_hours, now_utc=now_utc + timedelta(seconds=2)
                ).timestamp()

        for aid in due_accounts:
            if _STOP_EVENT.is_set():
                return
            try:
                run_scheduler_cycle_now(account_id=aid)
            except Exception:
                pass

        # Sleep in 1s chunks so stop signal is immediate
        for _ in range(5):
            if _STOP_EVENT.is_set():
                return
            time.sleep(1.0)


def _ensure_worker_state(any_enabled: bool) -> None:
    global _WORKER_THREAD
    if any_enabled:
        if _WORKER_THREAD is None or not _WORKER_THREAD.is_alive():
            _STOP_EVENT.clear()
            _WORKER_THREAD = threading.Thread(target=_scheduler_loop, name="crypto-auto-scheduler", daemon=True)
            _WORKER_THREAD.start()
    else:
        _STOP_EVENT.set()


def update_scheduler_config(
    enabled: Optional[bool] = None,
    mode: Optional[str] = None,
    preset_id: Optional[str] = None,
    interval: Optional[str] = None,
    interval_hours: Optional[int] = None,
    leverage: Optional[float] = None,
    allow_live_orders: Optional[bool] = None,
    account_id: str = "default",
) -> Dict[str, Any]:
    aid = _sanitize_account_id(account_id)
    with _LOCK:
        store = _load_store_unlocked()
        task = _get_or_init_task_unlocked(store, aid)
        if preset_id is not None:
            if preset_id not in CRYPTO_PRESETS:
                raise ValueError(f"未知的加密货币预设策略: {preset_id}")
            task["preset_id"] = preset_id
        if mode is not None:
            m = mode.lower()
            if m not in ("paper", "dry_run", "live"):
                raise ValueError("调度模式仅支持 paper / dry_run / live")
            task["mode"] = m
        if interval is not None:
            iv = interval.lower()
            if iv not in ("1h", "4h", "1d"):
                raise ValueError("K 线周期仅支持 1h / 4h / 1d")
            task["interval"] = iv
        if interval_hours is not None:
            task["interval_hours"] = max(1, min(168, int(interval_hours)))
        if leverage is not None:
            task["leverage"] = max(0.1, min(5.0, float(leverage)))
        if allow_live_orders is not None:
            task["allow_live_orders"] = bool(allow_live_orders)
        if enabled is not None:
            if enabled and task["mode"] == "live":
                live_st = get_crypto_live_status()
                if not live_st.get("configured") or not task.get("allow_live_orders"):
                    raise ValueError("启用实盘自动调度前，必须先配置币安 API Key 并开启 allow_live_orders")
            task["enabled"] = bool(enabled)
            if task["enabled"]:
                nxt_str = compute_next_candle_close_utc(
                    interval=str(task.get("interval") or "1h"),
                    interval_hours=int(task.get("interval_hours") or 1),
                ).strftime("%H:%M:%S UTC")
                task["last_message"] = (
                    f"整点调度已启动（{task.get('interval', '1h')} K线收盘对齐 · 下次触发 {nxt_str} · 模式 {task['mode']}）"
                )
            else:
                task["last_message"] = "调度器已停止"
        _save_store_unlocked(store)
        _ensure_worker_state(_any_task_enabled(store))
        update_crypto_paper_account_meta(
            account_id=aid,
            preset_id=task.get("preset_id"),
            interval=task.get("interval"),
            leverage=task.get("leverage"),
        )
        return get_scheduler_status_unlocked(task)
