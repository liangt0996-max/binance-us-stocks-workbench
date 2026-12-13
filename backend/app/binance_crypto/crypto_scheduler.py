"""24x7 Binance Crypto Auto-Rebalance Scheduler (Paper / Dry-Run / Live-Guarded).

Provides an embedded lightweight daemon thread inside FastAPI for scheduled multi-factor
rebalancing without modifying ``backend/frameworks/position_mgmt_trading/``:
- Defaults to ``enabled=False`` and ``mode="paper"`` (safe out of the box).
- Supports ``paper`` (executes 24x7 crypto paper rebalance), ``dry_run`` (computes target weights
  and live reconcile diff without placing orders), and ``live`` (requires configured Binance API
  keys and explicit ``allow_live_orders=True`` confirmation).
- Persists configuration and last 25 cycle logs to ``backend/data_cache/crypto_scheduler_state.json``.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .crypto_client import get_crypto_live_status, submit_crypto_live_order
from .crypto_paper import rebalance_crypto_paper_to_weights
from .multi_factor_backtest import CRYPTO_PRESETS, run_crypto_multi_factor_backtest
from .quantclass_bridge import build_live_reconcile_diff

STATE_PATH = Path(__file__).resolve().parents[2] / "data_cache" / "crypto_scheduler_state.json"

_LOCK = threading.Lock()
_WORKER_THREAD: Optional[threading.Thread] = None
_STOP_EVENT = threading.Event()


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _default_state() -> Dict[str, Any]:
    return {
        "enabled": False,
        "mode": "paper",  # paper | dry_run | live
        "preset_id": "crypto_82694_qinyueyin",
        "interval": "1h",
        "interval_hours": 1,
        "leverage": 0.5,
        "allow_live_orders": False,
        "last_run_at": None,
        "last_status": "idle",
        "last_message": "调度器未启动（默认安全关闭）",
        "logs": [],
    }


def _load_state() -> Dict[str, Any]:
    if STATE_PATH.exists():
        try:
            raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                merged = _default_state()
                merged.update(raw)
                return merged
        except Exception:
            pass
    return _default_state()


def _save_state(state: Dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    # Keep only latest 25 log entries
    state["logs"] = list(state.get("logs") or [])[:25]
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def run_scheduler_cycle_now(
    preset_id: Optional[str] = None,
    mode: Optional[str] = None,
    interval: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute one immediate rebalance/reconcile cycle and persist the execution log."""
    with _LOCK:
        state = _load_state()
        eff_preset = preset_id or state["preset_id"]
        eff_mode = (mode or state["mode"]).lower()
        eff_interval = (interval or state.get("interval") or "1h").lower()
        if eff_preset not in CRYPTO_PRESETS:
            raise ValueError(f"未知的加密货币预设策略: {eff_preset}")
        if eff_mode not in ("paper", "dry_run", "live"):
            raise ValueError("调度模式仅支持 paper / dry_run / live")
        if eff_interval not in ("1h", "4h", "1d"):
            raise ValueError("K 线周期仅支持 1h / 4h / 1d")

        preset = CRYPTO_PRESETS[eff_preset]
        ts = _utc_now()
        try:
            # Fast rolling lookback window tailored for 1h / 4h / 1d live & paper signals
            now_utc = datetime.now(timezone.utc)
            lookback_days = 35 if eff_interval == "1h" else (90 if eff_interval == "4h" else 180)
            start_str = (now_utc - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
            end_str = now_utc.strftime("%Y-%m-%d")
            bt = run_crypto_multi_factor_backtest(
                preset_id=eff_preset,
                interval=eff_interval,
                start_date=start_str,
                end_date=end_str,
                leverage=float(state.get("leverage") or preset.get("leverage", 0.5)),
            )
            target_weights = {
                p["symbol"]: float(p["weight"]) for p in bt.get("latest_positions", [])
            }
            executed_count = 0
            detail = ""

            if eff_mode == "paper":
                reb = rebalance_crypto_paper_to_weights(
                    target_weights=target_weights,
                    market_type=preset.get("market_type", "swap"),
                    leverage=float(state.get("leverage") or preset.get("leverage", 0.5)),
                    source_strategy=f"scheduler:{eff_preset}",
                )
                executed_count = int(reb.get("executed_count", len(reb.get("executed_trades", []))))
                detail = f"模拟盘自动调仓完成，执行 {executed_count} 笔，目标持仓 {len(target_weights)} 个币种"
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
                if not live_st.get("configured") or not state.get("allow_live_orders"):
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
                            leverage=max(1, int(round(float(state.get("leverage") or 1)))),
                            reduce_only=(item["suggested_action"] == "CLOSE"),
                            dry_run=False,
                        )
                        executed_count += 1
                    except Exception as oe:
                        order_errs.append(f"{item['symbol']}: {oe}")
                detail = f"实盘自动调仓执行 {executed_count}/{len(actionable)} 笔" + (f"，异常: {'; '.join(order_errs[:3])}" if order_errs else "")

            log_entry = {
                "time": ts,
                "preset_id": eff_preset,
                "interval": eff_interval,
                "mode": eff_mode,
                "status": "OK",
                "target_count": len(target_weights),
                "executed_orders": executed_count,
                "detail": detail,
            }
            state["last_run_at"] = ts
            state["last_status"] = "OK"
            state["last_message"] = detail
            state["logs"] = [log_entry] + list(state.get("logs") or [])
            _save_state(state)
            return {"log": log_entry, "status": get_scheduler_status_unlocked(state)}
        except Exception as exc:
            log_entry = {
                "time": ts,
                "preset_id": eff_preset,
                "interval": eff_interval,
                "mode": eff_mode,
                "status": "ERROR",
                "target_count": 0,
                "executed_orders": 0,
                "detail": str(exc),
            }
            state["last_run_at"] = ts
            state["last_status"] = "ERROR"
            state["last_message"] = str(exc)
            state["logs"] = [log_entry] + list(state.get("logs") or [])
            _save_state(state)
            return {"log": log_entry, "status": get_scheduler_status_unlocked(state)}


def _scheduler_loop() -> None:
    while not _STOP_EVENT.is_set():
        st = _load_state()
        if not st.get("enabled"):
            break
        interval_sec = max(300, int(st.get("interval_hours", 24)) * 3600)
        # Sleep in 1s chunks so stop signal is immediate
        for _ in range(interval_sec):
            if _STOP_EVENT.is_set():
                return
            time.sleep(1.0)
        st2 = _load_state()
        if st2.get("enabled") and not _STOP_EVENT.is_set():
            run_scheduler_cycle_now()


def _ensure_worker_state(enabled: bool) -> None:
    global _WORKER_THREAD
    if enabled:
        if _WORKER_THREAD is None or not _WORKER_THREAD.is_alive():
            _STOP_EVENT.clear()
            _WORKER_THREAD = threading.Thread(target=_scheduler_loop, name="crypto-auto-scheduler", daemon=True)
            _WORKER_THREAD.start()
    else:
        _STOP_EVENT.set()


def get_scheduler_status_unlocked(state: Dict[str, Any]) -> Dict[str, Any]:
    return {
        **state,
        "worker_alive": bool(_WORKER_THREAD and _WORKER_THREAD.is_alive() and state.get("enabled")),
    }


def get_scheduler_status() -> Dict[str, Any]:
    with _LOCK:
        state = _load_state()
        return get_scheduler_status_unlocked(state)


def update_scheduler_config(
    enabled: Optional[bool] = None,
    mode: Optional[str] = None,
    preset_id: Optional[str] = None,
    interval: Optional[str] = None,
    interval_hours: Optional[int] = None,
    leverage: Optional[float] = None,
    allow_live_orders: Optional[bool] = None,
) -> Dict[str, Any]:
    with _LOCK:
        state = _load_state()
        if preset_id is not None:
            if preset_id not in CRYPTO_PRESETS:
                raise ValueError(f"未知的加密货币预设策略: {preset_id}")
            state["preset_id"] = preset_id
        if mode is not None:
            m = mode.lower()
            if m not in ("paper", "dry_run", "live"):
                raise ValueError("调度模式仅支持 paper / dry_run / live")
            state["mode"] = m
        if interval is not None:
            iv = interval.lower()
            if iv not in ("1h", "4h", "1d"):
                raise ValueError("K 线周期仅支持 1h / 4h / 1d")
            state["interval"] = iv
        if interval_hours is not None:
            state["interval_hours"] = max(1, min(168, int(interval_hours)))
        if leverage is not None:
            state["leverage"] = max(0.1, min(3.0, float(leverage)))
        if allow_live_orders is not None:
            state["allow_live_orders"] = bool(allow_live_orders)
        if enabled is not None:
            if enabled and state["mode"] == "live":
                live_st = get_crypto_live_status()
                if not live_st.get("configured") or not state.get("allow_live_orders"):
                    raise ValueError("启用实盘自动调度前，必须先配置币安 API Key 并开启 allow_live_orders")
            state["enabled"] = bool(enabled)
            state["last_message"] = (
                f"调度器已启动（{state.get('interval', '1h')} K线 · 每 {state['interval_hours']} 小时执行一次 · 模式 {state['mode']}）"
                if state["enabled"]
                else "调度器已停止"
            )
        _save_state(state)
        _ensure_worker_state(bool(state["enabled"]))
        return get_scheduler_status_unlocked(state)
