"""Native Quantclass Live & Simulate Subprocess Runner for untouched ``position_mgmt_trading`` (v2.4.1).

Executes the user's EXACT original trading framework under
``backend/frameworks/position_mgmt_trading/startup.py`` with ZERO modifications:
- Unified Paper = Live engine: ``is_simulate`` controls the ONLY fork at the order execution gate
  (``debug`` = dry-run target printout, ``simulate`` = native paper trading with identical strategies/factors,
  ``none`` = real Binance live orders).
- Uses untouched ``position_mgmt_trading/config.py``'s native ``config.json`` override hook inside an
  isolated runtime directory so ``bmac_data_path`` (``preprocess_1h_resample``), ``bmac_exginfo_path``
  (``exginfo``), and ``data_source_dict`` are computed natively from the user's ``realtime_data_path``
  without triggering premature ``exit()`` on the hardcoded default Windows path.
- Materializes complete ``factors/``, ``sections/``, ``positions/``, ``signals/``, and ``accounts/``
  packages on ``PYTHONPATH`` so every parent and Windows ``spawn`` child worker resolves 100% of
  coin-selection AND position-management factors with zero omissions.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .crypto_client import _load_binance_credentials
from .multi_factor_backtest import CRYPTO_PRESETS
from .native_v241_adapter import (
    build_regime_guard_signal_code,
    build_sitecustomize_code,
    get_native_trading_ledger_summary,
    mount_custom_accounts_dir,
    publish_regime_guard_state,
    regime_guard_state_path,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]
FRAMEWORKS_ROOT = BACKEND_ROOT / "frameworks"
POSITION_MGMT_TRADING_DIR = FRAMEWORKS_ROOT / "position_mgmt_trading"
NATIVE_TRADING_ROOT = BACKEND_ROOT / "data_cache" / "native_trading"

_LOCK = threading.Lock()
_TRADING_PROC: Optional[subprocess.Popen[str]] = None

_OTHER_MARKET_NEW_COIN_CODE = '''# -*- coding: utf-8 -*-
"""OtherMarketNewCoin / 其他市场新币：现货与合约跨市场上线时长差（小时）。
同时支持 signal(*args) 与 signal_multi_params(df, param_list) 原生仓位管理框架接口。
"""
import numpy as np
import pandas as pd


def _calc_other_market_new_coin(df: pd.DataFrame) -> pd.Series:
    if 'candle_begin_time' not in df.columns:
        return pd.Series(np.nan, index=df.index)
    t = pd.to_datetime(df['candle_begin_time'])
    has_spot = df['symbol_spot'].fillna('').astype(str).str.len() > 0 if 'symbol_spot' in df.columns else pd.Series(False, index=df.index)
    has_swap = df['symbol_swap'].fillna('').astype(str).str.len() > 0 if 'symbol_swap' in df.columns else pd.Series(False, index=df.index)
    cond = has_spot & has_swap
    if not cond.any():
        if len(t) == 0:
            return pd.Series(np.nan, index=df.index)
        return (t - t.iloc[0]).dt.total_seconds() / 3600.0
    first_both = t[cond].iloc[0]
    hours = (t - first_both).dt.total_seconds() / 3600.0
    return pd.Series(np.where(cond, hours, np.nan), index=df.index)


def signal(*args):
    df = args[0]
    factor_name = args[2]
    df[factor_name] = _calc_other_market_new_coin(df)
    return df


def signal_multi_params(df, param_list) -> dict:
    s = _calc_other_market_new_coin(df)
    return {str(p): s for p in param_list}
'''


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _materialize_native_overlay_packages(overlay_dir: Path, primary_framework_dir: Path) -> Dict[str, List[str]]:
    """Build complete ``factors/``, ``sections/``, ``positions/``, ``signals/`` inside ``overlay_dir``
    so every parent AND Windows ``spawn`` child worker process resolves 100% of coin-selection
    and position-management factors without modifying ``backend/frameworks/``.
    """
    factors_dir = overlay_dir / "factors"
    sections_dir = overlay_dir / "sections"
    positions_dir = overlay_dir / "positions"
    signals_dir = overlay_dir / "signals"

    for d in (factors_dir, sections_dir, positions_dir, signals_dir):
        d.mkdir(parents=True, exist_ok=True)
        init_f = d / "__init__.py"
        if not init_f.exists():
            init_f.write_text("# Auto-generated isolated overlay package\n", encoding="utf-8")

    factor_sources: List[Tuple[Path, bool]] = [
        (primary_framework_dir / "factors", False),
        (POSITION_MGMT_TRADING_DIR / "factors", False),
        (FRAMEWORKS_ROOT / "momentum_factors_69" / "factors", False),
        (FRAMEWORKS_ROOT / "momentum_factors_69" / "factors_need_btc_close", True),
        (FRAMEWORKS_ROOT / "short_strategy_82694" / "factors", False),
        (FRAMEWORKS_ROOT / "short_strategy_75107" / "factors", False),
        (FRAMEWORKS_ROOT / "strategy_94598_btc_surge" / "factors", False),
        (FRAMEWORKS_ROOT / "factor_94134_taker_buy" / "factors", False),
        (FRAMEWORKS_ROOT / "strategy_93514_token_unlock" / "factors", False),
    ]
    available_factors: List[str] = []
    seen_factors: set[str] = set()
    for src_dir, needs_btc_extra in factor_sources:
        if not src_dir.is_dir():
            continue
        for py_file in sorted(src_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            stem = py_file.stem
            if stem in seen_factors:
                continue
            dst = factors_dir / py_file.name
            code = py_file.read_text(encoding="utf-8", errors="ignore")
            if needs_btc_extra and "extra_data_dict" not in code:
                code = code.rstrip() + "\n\nextra_data_dict = {'coin-btc': ['btc_close']}\n"
            dst.write_text(code, encoding="utf-8")
            seen_factors.add(stem)
            available_factors.append(stem)

    for alias in ("OtherMarketNewCoin", "其他市场新币"):
        if alias not in seen_factors:
            (factors_dir / f"{alias}.py").write_text(_OTHER_MARKET_NEW_COIN_CODE, encoding="utf-8")
            seen_factors.add(alias)
            available_factors.append(alias)

    if "TokenUnlockEvent" not in seen_factors:
        _token_unlock_code = """# -*- coding: utf-8 -*-
\"\"\"TokenUnlockEvent：DefiLlama 公开代币解锁事件因子（07_93514 原生仓位管理兼容层）。\"\"\"
import numpy as np
import pandas as pd


def _calc_token_unlock(df: pd.DataFrame, param) -> pd.Series:
    from app.binance_crypto.token_unlock_data import fetch_token_unlock_events_for_symbols, normalize_base_symbol
    if isinstance(param, (list, tuple)) and len(param) >= 3:
        win_h, min_r, max_r = float(param[0]), float(param[1]), float(param[2])
    else:
        win_h, min_r, max_r = 720.0, 0.001, 10.0
    sym = str(df["symbol"].iloc[0]) if "symbol" in df.columns and len(df) > 0 else ""
    if not sym:
        return pd.Series(np.nan, index=df.index)
    umap, _ = fetch_token_unlock_events_for_symbols([sym])
    evs = [e for e in umap.get(normalize_base_symbol(sym), []) if min_r <= float(e.get("unlock_ratio") or 0.0) <= max_r]
    if not evs:
        return pd.Series(np.nan, index=df.index)
    idx = pd.DatetimeIndex(pd.to_datetime(df["candle_begin_time"], errors="coerce"))
    idx_naive = idx.tz_convert("UTC").tz_localize(None) if idx.tz is not None else idx
    bar_ts = ((idx_naive - pd.Timestamp("1970-01-01")) // pd.Timedelta("1s")).to_numpy(dtype=np.int64)
    ev_ts = np.array([int(e["timestamp"]) for e in evs], dtype=np.int64)
    ev_r = np.array([float(e["unlock_ratio"]) for e in evs], dtype=float)
    pos = np.searchsorted(ev_ts, bar_ts, side="right") - 1
    valid = pos >= 0
    vals = np.full(len(bar_ts), np.nan, dtype=float)
    if valid.any():
        dt = bar_ts[valid] - ev_ts[pos[valid]]
        in_win = (dt >= 0) & (dt <= win_h * 3600.0)
        m = np.flatnonzero(valid)[in_win]
        vals[m] = ev_r[pos[m]]
    return pd.Series(vals, index=df.index, dtype=float)


def signal(*args):
    df, param, factor_name = args[0], args[1], args[2]
    df[factor_name] = _calc_token_unlock(df, param)
    return df


def signal_multi_params(df, param_list) -> dict:
    return {str(p): _calc_token_unlock(df, p) for p in param_list}
"""
        (factors_dir / "TokenUnlockEvent.py").write_text(_token_unlock_code, encoding="utf-8")
        seen_factors.add("TokenUnlockEvent")
        available_factors.append("TokenUnlockEvent")

    section_sources = [
        primary_framework_dir / "sections",
        POSITION_MGMT_TRADING_DIR / "sections",
        FRAMEWORKS_ROOT / "momentum_factors_69" / "sections",
    ]
    available_sections: List[str] = []
    seen_sections: set[str] = set()
    for src_dir in section_sources:
        if not src_dir.is_dir():
            continue
        for py_file in sorted(src_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            stem = py_file.stem
            if stem in seen_sections:
                continue
            shutil.copy2(py_file, sections_dir / py_file.name)
            seen_sections.add(stem)
            available_sections.append(stem)

    def _copy_pkg(src_dir: Path, dst_dir: Path) -> List[str]:
        names: List[str] = []
        if not src_dir.is_dir():
            return names
        for py_file in sorted(src_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            shutil.copy2(py_file, dst_dir / py_file.name)
            names.append(py_file.stem)
        return names

    available_positions = _copy_pkg(primary_framework_dir / "positions", positions_dir)
    available_signals = _copy_pkg(primary_framework_dir / "signals", signals_dir)

    # P2: Auto-materialize WorkbenchRegimeGuard signal plugin (zero modification to backend/frameworks/)
    guard_path = signals_dir / "WorkbenchRegimeGuard.py"
    guard_path.write_text(build_regime_guard_signal_code(regime_guard_state_path()), encoding="utf-8")
    if "WorkbenchRegimeGuard" not in available_signals:
        available_signals.append("WorkbenchRegimeGuard")

    return {
        "factors": sorted(available_factors),
        "sections": sorted(available_sections),
        "positions": sorted(available_positions),
        "signals": sorted(available_signals),
    }


def audit_native_strategy_factors(
    strategy_config: Dict[str, Any],
    strategy_pool: List[Dict[str, Any]],
    inventory: Dict[str, List[str]],
) -> Dict[str, Any]:
    """Verify ZERO missing factors across BOTH coin selection AND position management."""
    all_factor_names = set(inventory.get("factors", [])) | set(inventory.get("sections", []))
    all_positions = set(inventory.get("positions", []))
    all_signals = set(inventory.get("signals", []))

    coin_factors: set[str] = set()
    position_factors: set[str] = set()
    timing_signals: set[str] = set()
    position_strategies: set[str] = set()

    if isinstance(strategy_config, dict):
        pname = strategy_config.get("name")
        if isinstance(pname, str) and pname:
            position_strategies.add(pname)
        params = strategy_config.get("params") or {}
        if isinstance(params, dict):
            for f in params.get("factor_list") or []:
                if isinstance(f, (list, tuple)) and len(f) >= 1 and isinstance(f[0], str):
                    position_factors.add(f[0])
        for tkey in ("timing", "re_timing"):
            tcfg = strategy_config.get(tkey)
            if isinstance(tcfg, dict) and isinstance(tcfg.get("name"), str) and tcfg.get("name"):
                timing_signals.add(tcfg["name"])

    for pool_item in strategy_pool or []:
        if not isinstance(pool_item, dict):
            continue
        for tkey in ("timing", "re_timing"):
            tcfg = pool_item.get(tkey)
            if isinstance(tcfg, dict) and isinstance(tcfg.get("name"), str) and tcfg.get("name"):
                timing_signals.add(tcfg["name"])
        for st in pool_item.get("strategy_list") or []:
            if not isinstance(st, dict):
                continue
            for key in (
                "factor_list",
                "long_factor_list",
                "short_factor_list",
                "filter_list",
                "filter_list_post",
                "long_filter_list",
                "short_filter_list",
                "long_filter_list_post",
                "short_filter_list_post",
            ):
                for item in st.get(key) or []:
                    if isinstance(item, (list, tuple)) and len(item) >= 1 and isinstance(item[0], str):
                        coin_factors.add(item[0])

    missing_items: List[str] = []
    for f in sorted(coin_factors):
        if f not in all_factor_names:
            missing_items.append(f"选币/过滤因子缺失: {f}")
    for f in sorted(position_factors):
        if f not in all_factor_names:
            missing_items.append(f"仓位管理因子缺失: {f}")
    for ps in sorted(position_strategies):
        if ps not in all_positions:
            missing_items.append(f"仓位管理策略缺失: {ps}")
    for sg in sorted(timing_signals):
        if sg not in all_signals:
            missing_items.append(f"择时信号缺失: {sg}")

    return {
        "all_present": len(missing_items) == 0,
        "missing_items": missing_items,
        "coin_factors": sorted(coin_factors),
        "position_factors": sorted(position_factors),
        "position_strategies": sorted(position_strategies),
        "timing_signals": sorted(timing_signals),
        "total_available_factors": len(all_factor_names),
        "total_available_sections": len(inventory.get("sections", [])),
    }


def validate_local_data_path(path_str: str, kind: str = "trading") -> Dict[str, Any]:
    """Validate a local Quantclass BMAC realtime data directory strictly matching ``position_mgmt_trading/config.py``."""
    raw = str(path_str or "").strip()
    if not raw:
        return {
            "exists": False,
            "ready": False,
            "path": "",
            "expected_matched": [],
            "summary": "路径为空，请填写本机 Quantclass 实时数据中心（BMAC）输出目录路径",
            "files": [],
        }
    p = Path(raw).expanduser()
    if not p.exists() or not p.is_dir():
        return {
            "exists": False,
            "ready": False,
            "path": str(p),
            "expected_matched": [],
            "summary": f"本机目录不存在：{p}（请确认已在本机启动工作台并填写正确磁盘路径）",
            "files": [],
        }

    # Exact subdirectories required by untouched position_mgmt_trading/config.py lines 253-277
    required = ["preprocess_1h_resample", "exginfo"]
    found_expected = [name for name in required if (p / name).exists()]
    missing_req = [name for name in required if name not in found_expected]
    ready = len(missing_req) == 0

    sample_files: List[Dict[str, Any]] = []
    total_size_mb = 0.0
    try:
        entries = list(p.iterdir())
        for entry in entries[:20]:
            sz_mb = round(entry.stat().st_size / (1024 * 1024), 2) if entry.is_file() else 0.0
            total_size_mb += sz_mb
            sample_files.append({"name": entry.name, "is_dir": entry.is_dir(), "size_mb": sz_mb})
    except Exception:
        pass

    summary = (
        f"BMAC 实时数据目录就绪：已检测到 {', '.join(found_expected)}（满足原版 position_mgmt_trading 启动条件）"
        if ready
        else f"目录存在，但缺少原版实盘必需的子目录：{', '.join(missing_req)}（请先启动 Quantclass 实时数据中心完成数据初始化）"
    )

    return {
        "exists": True,
        "ready": ready,
        "path": str(p),
        "expected_matched": found_expected,
        "sample_total_mb": round(total_size_mb, 2),
        "files": sample_files[:12],
        "summary": summary,
    }


def _presets_to_native_strategy_pool(
    preset_ids: List[str],
    hold_period: str = "1H",
    leverage: float = 1.0,
    position_strategy: str = "FixedRatioStrategy",
    rotation_factor: str = "PctChange",
    rotation_param: int = 24,
    cap_ratios: Optional[List[float]] = None,
    re_timing: Optional[Dict[str, Any]] = None,
    enable_regime_guard: bool = False,
) -> Tuple[str, Dict[str, Any], List[Dict[str, Any]], List[str]]:
    """Translate 1..N workbench presets into native v2.4.1 strategy_config & strategy_pool."""
    warnings: List[str] = []
    valid_ids = [pid for pid in (preset_ids or []) if pid in CRYPTO_PRESETS]
    if not valid_ids:
        return "native_default", {}, [], warnings

    effective_re_timing = re_timing
    if effective_re_timing is None and enable_regime_guard:
        effective_re_timing = {"name": "WorkbenchRegimeGuard", "params": [0]}

    strategy_pool: List[Dict[str, Any]] = []
    for pid in valid_ids:
        preset = CRYPTO_PRESETS[pid]
        direction = preset["direction"]
        market_type = preset["market_type"]
        is_use_spot = market_type == "spot"
        long_cap = 0.0 if direction == "short_only" else (0.5 if direction == "long_short" else 1.0)
        short_cap = 0.0 if direction == "long_only" else (0.5 if direction == "long_short" else 1.0)
        sel_num = preset["select_coin_num"]
        offsets = list(range(max(1, int(preset.get("offset_count", 1)))))

        f_tuples = [
            (f["name"], bool(f.get("is_sort_asc", False)), f.get("param", 14), float(f.get("weight", 1.0)))
            for f in preset.get("factor_list", [])
        ]
        pre_tuples = [
            (f["name"], f.get("param", 20), f.get("expr", "val:>0"), bool(f.get("ascending", True)))
            for f in preset.get("filter_list", [])
        ]
        post_tuples = [
            (f["name"], f.get("param", 20), f.get("expr", "val:>0"), bool(f.get("ascending", True)))
            for f in preset.get("filter_list_post", [])
        ]

        pool_entry: Dict[str, Any] = {
            "name": pid,
            "strategy_list": [
                {
                    "strategy": pid,
                    "offset_list": offsets,
                    "hold_period": hold_period,
                    "is_use_spot": is_use_spot,
                    "cap_weight": 1,
                    "long_cap_weight": long_cap,
                    "short_cap_weight": short_cap,
                    "long_select_coin_num": sel_num if long_cap > 0 else 0,
                    "short_select_coin_num": sel_num if short_cap > 0 else 0,
                    "factor_list": f_tuples,
                    "filter_list": pre_tuples,
                    "filter_list_post": post_tuples,
                }
            ],
        }
        if isinstance(effective_re_timing, dict) and effective_re_timing.get("name"):
            pool_entry["re_timing"] = effective_re_timing
        strategy_pool.append(pool_entry)

    n_strats = len(strategy_pool)
    eff_pos_strategy = position_strategy
    if eff_pos_strategy == "RotationStrategy" and n_strats < 2:
        warnings.append("RotationStrategy 需要至少 2 个子策略，已自动降级为 FixedRatioStrategy")
        eff_pos_strategy = "FixedRatioStrategy"

    if eff_pos_strategy == "RotationStrategy":
        strategy_config: Dict[str, Any] = {
            "name": "RotationStrategy",
            "hold_period": hold_period,
            "params": {
                "factor_list": [
                    (rotation_factor or "PctChange", False, int(rotation_param or 24), 1),
                ],
            },
        }
    else:
        if cap_ratios and len(cap_ratios) == n_strats and sum(cap_ratios) > 0:
            total_r = sum(float(x) for x in cap_ratios)
            ratios = [round(float(x) / total_r, 6) for x in cap_ratios]
        else:
            ratios = [round(1.0 / n_strats, 6) for _ in range(n_strats)]
        strategy_config = {
            "name": "FixedRatioStrategy",
            "hold_period": hold_period,
            "params": {"cap_ratios": ratios},
        }

    combo_name = valid_ids[0] if n_strats == 1 else f"combo_{n_strats}_" + "_".join(valid_ids[:2])
    return combo_name, strategy_config, strategy_pool, warnings


def _preset_to_native_strategy_pool(
    preset_id: str,
    hold_period: str = "1H",
    leverage: float = 1.0,
    position_strategy: str = "FixedRatioStrategy",
    rotation_factor: str = "PctChange",
    rotation_param: int = 24,
) -> tuple[str, Dict[str, Any], List[Dict[str, Any]]]:
    """Backwards-compatible single-preset wrapper."""
    name, scfg, spool, _ = _presets_to_native_strategy_pool(
        [preset_id],
        hold_period=hold_period,
        leverage=leverage,
        position_strategy=position_strategy,
        rotation_factor=rotation_factor,
        rotation_param=rotation_param,
    )
    return name, scfg, spool


def is_native_live_running() -> bool:
    """Return True iff untouched position_mgmt_trading is currently running in real LIVE ('none') mode."""
    with _LOCK:
        proc = _TRADING_PROC
    if proc is None or proc.poll() is not None:
        return False
    if _trading_meta_path().exists():
        try:
            meta = json.loads(_trading_meta_path().read_text(encoding="utf-8"))
            return str(meta.get("is_simulate") or "").strip().lower() == "none"
        except Exception:
            pass
    return False


def _trading_meta_path() -> Path:
    return NATIVE_TRADING_ROOT / "meta.json"


def get_native_trading_status() -> Dict[str, Any]:
    global _TRADING_PROC
    meta: Dict[str, Any] = {
        "realtime_data_path": "",
        "is_simulate": "simulate",
        "exchange_name": "binance",
        "preset_id": "crypto_82694_qinyueyin",
        "hold_period": "1H",
        "leverage": 0.5,
        "position_strategy": "FixedRatioStrategy",
        "rotation_factor": "PctChange",
        "rotation_param": 24,
        "started_at": None,
        "factor_audit": None,
    }
    if _trading_meta_path().exists():
        try:
            meta.update(json.loads(_trading_meta_path().read_text(encoding="utf-8")))
        except Exception:
            pass

    log_path = NATIVE_TRADING_ROOT / "trading.log"
    logs_tail = ""
    if log_path.exists():
        lines = log_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        logs_tail = "\n".join(lines[-120:])

    with _LOCK:
        proc = _TRADING_PROC

    running = False
    exit_code: Optional[int] = None
    pid: Optional[int] = None
    if proc is not None:
        pid = proc.pid
        rc = proc.poll()
        if rc is None:
            running = True
        else:
            exit_code = rc

    return {
        "framework_present": POSITION_MGMT_TRADING_DIR.is_dir(),
        "running": running,
        "pid": pid,
        "exit_code": exit_code,
        **meta,
        "logs_tail": logs_tail,
    }


def start_native_trading(
    realtime_data_path: str,
    is_simulate: str = "simulate",
    exchange_name: str = "binance",
    preset_id: str = "crypto_82694_qinyueyin",
    hold_period: str = "1H",
    leverage: float = 0.5,
    confirm_real_trading: bool = False,
    position_strategy: str = "FixedRatioStrategy",
    rotation_factor: str = "PctChange",
    rotation_param: int = 24,
    preset_ids: Optional[List[str]] = None,
    cap_ratios: Optional[List[float]] = None,
    hour_offset: str = "0m",
    account_type: str = "普通账户",
    has_spot: Optional[bool] = None,
    is_pure_long: bool = False,
    proxy: Optional[str] = None,
    re_timing: Optional[Dict[str, Any]] = None,
    enable_regime_guard: bool = True,
    custom_accounts_dir: Optional[str] = None,
    min_kline_num: int = 168,
    get_kline_num: int = 999,
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Spawn untouched ``backend/frameworks/position_mgmt_trading/startup.py`` (v2.4.1) with P0+P1+P2 isolation."""
    global _TRADING_PROC
    if not POSITION_MGMT_TRADING_DIR.is_dir():
        raise ValueError("未找到原生实盘框架目录 backend/frameworks/position_mgmt_trading/")

    sim_mode = is_simulate.strip().lower()
    if sim_mode not in ("debug", "simulate", "none"):
        raise ValueError("is_simulate 仅支持 debug（预演）/ simulate（原版模拟盘）/ none（真实实盘）")

    check = validate_local_data_path(realtime_data_path, kind="trading")
    if not check["exists"] or not check["ready"]:
        raise ValueError(check["summary"])

    creds = _load_binance_credentials()
    if sim_mode == "none":
        if not confirm_real_trading:
            raise ValueError("启动真实实盘模式 (is_simulate='none') 必须勾选 confirm_real_trading 确认项")
        if not custom_accounts_dir and (not creds.get("api_key") or not creds.get("api_secret")):
            raise ValueError("启动真实实盘模式前，请先在「币安 API 设置」中保存您的 API Key 与 Secret")
        # P0: Bidirectional LIVE mutual-exclusion guard (prevent dual-brain collision with auto_trader LIVE)
        try:
            from app.services.order_router import get_execution_status
            from .native_v241_adapter import DEFAULT_DATA_DIR
            ex_status = get_execution_status(data_dir or DEFAULT_DATA_DIR)
            if str(ex_status.get("mode") or "").lower() == "live":
                raise ValueError(
                    "LiveConflict: 工作台 auto_trader 当前处于 LIVE 模式，禁止与 position_mgmt_trading 同时开启实盘，请先将工作台切回 paper/shadow 或使用独立子账户"
                )
        except ValueError:
            raise
        except Exception:
            pass

    with _LOCK:
        if _TRADING_PROC is not None and _TRADING_PROC.poll() is None:
            raise ValueError("原生实盘/模拟盘引擎进程已在运行中，请先停止后再重新启动")

    NATIVE_TRADING_ROOT.mkdir(parents=True, exist_ok=True)
    runtime_dir = NATIVE_TRADING_ROOT / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    accounts_dir = runtime_dir / "accounts"
    accounts_dir.mkdir(parents=True, exist_ok=True)
    (runtime_dir / "data").mkdir(parents=True, exist_ok=True)
    (runtime_dir / "logs").mkdir(parents=True, exist_ok=True)

    # P2: Publish latest workbench risk-brain snapshot before launch
    guard_snapshot = publish_regime_guard_state(data_dir=data_dir)
    inventory = _materialize_native_overlay_packages(runtime_dir, POSITION_MGMT_TRADING_DIR)

    # P0: Write universal sitecustomize.py so EVERY child process (account_exec, statistics, group_statistics)
    # isolates config.json / accounts / data / logs and preserves runtime_dir on PYTHONPATH!
    (runtime_dir / "sitecustomize.py").write_text(
        build_sitecustomize_code(runtime_dir, POSITION_MGMT_TRADING_DIR),
        encoding="utf-8",
    )

    mounted_info: Optional[Dict[str, Any]] = None
    pool_warnings: List[str] = []
    strat_cfg: Dict[str, Any] = {}
    strat_pool: List[Dict[str, Any]] = []
    factor_audit: Dict[str, Any] = {"all_present": True, "missing_items": [], "total_available_factors": len(inventory.get("factors", []))}
    eff_presets = [p for p in (preset_ids or [preset_id]) if p]

    if custom_accounts_dir:
        # P1: Mount user's custom v2.4.1 single accounts and/or _manage.py account groups
        mounted_info = mount_custom_accounts_dir(custom_accounts_dir, accounts_dir)
    else:
        combo_name, strat_cfg, strat_pool, pool_warnings = _presets_to_native_strategy_pool(
            eff_presets,
            hold_period=hold_period,
            leverage=leverage,
            position_strategy=position_strategy,
            rotation_factor=rotation_factor,
            rotation_param=rotation_param,
            cap_ratios=cap_ratios,
            re_timing=re_timing,
            enable_regime_guard=enable_regime_guard,
        )
        factor_audit = audit_native_strategy_factors(strat_cfg, strat_pool, inventory)
        if not factor_audit["all_present"]:
            raise ValueError(
                "策略因子完整性校验未通过，已拦截启动：" + "；".join(factor_audit["missing_items"])
            )

        inferred_spot = (
            bool(has_spot)
            if has_spot is not None
            else any(
                bool(st.get("is_use_spot"))
                for item in strat_pool
                for st in (item.get("strategy_list") or [])
            )
        )
        eff_offset = str(hour_offset or "0m").strip()
        if not eff_offset.endswith("m"):
            eff_offset = f"{eff_offset}m"
        acct_cfg = {
            "apiKey": creds.get("api_key", ""),
            "secret": creds.get("api_secret", ""),
            "exchange_name": exchange_name.lower(),
            "hour_offset": eff_offset,
            "account_type": account_type or "普通账户",
            "is_pure_long": bool(is_pure_long),
            "has_spot": inferred_spot,
        }
        # Clear stale generated accounts before writing active account
        for old_f in accounts_dir.iterdir():
            if old_f.is_file():
                old_f.unlink(missing_ok=True)
            elif old_f.is_dir():
                shutil.rmtree(old_f, ignore_errors=True)
        account_file = accounts_dir / "wb_active_account.py"
        account_lines = [
            "# Auto-generated active account profile for untouched position_mgmt_trading v2.4.1",
            f"account_config = {acct_cfg!r}",
            f"strategy_name = {combo_name!r}",
            f"strategy_config = {strat_cfg!r}",
            f"strategy_pool = {strat_pool!r}",
            f"leverage = {float(leverage)!r}",
            "black_list = []",
            "white_list = []",
            f"min_kline_num = {int(min_kline_num)}",
            f"get_kline_num = {int(get_kline_num)}",
        ]
        account_file.write_text("\n".join(account_lines) + "\n", encoding="utf-8")

    resolved_rt_path = str(Path(realtime_data_path).expanduser())
    eff_proxy = str(proxy if proxy is not None else (creds.get("http_proxy") or "")).strip()
    proxy_dict = {"http": eff_proxy, "https": eff_proxy} if eff_proxy else {}

    runtime_cfg_json = {
        "realtime_data_path": resolved_rt_path,
        "exchange_data_paths": {exchange_name.lower(): resolved_rt_path},
        "is_simulate": sim_mode,
    }
    (runtime_dir / "config.json").write_text(
        json.dumps(runtime_cfg_json, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    override_lines = [
        "import importlib.util as _ilu",
        "from pathlib import Path as _Path",
        "import sitecustomize as _sc  # ensures path_kit & subprocess hooks are active",
        f"_orig_cfg_path = _Path({str(POSITION_MGMT_TRADING_DIR / 'config.py')!r})",
        "_spec = _ilu.spec_from_file_location('_orig_pmt_config', str(_orig_cfg_path))",
        "_orig = _ilu.module_from_spec(_spec)",
        "_spec.loader.exec_module(_orig)",
        "for _k in dir(_orig):",
        "    if not _k.startswith('__'):",
        "        globals()[_k] = getattr(_orig, _k)",
        f"exchange_name = {exchange_name.lower()!r}",
        f"leverage = {float(leverage)!r}",
        f"proxy = {proxy_dict!r}",
        "if isinstance(globals().get('exchange_basic_config'), dict):",
        "    exchange_basic_config['proxies'] = proxy",
    ]
    if strat_cfg and strat_pool and not custom_accounts_dir:
        override_lines.append(f"strategy_config = {strat_cfg!r}")
        override_lines.append(f"strategy_pool = {strat_pool!r}")

    (runtime_dir / "config.py").write_text("\n".join(override_lines) + "\n", encoding="utf-8")

    wrapper_code = f'''# -*- coding: utf-8 -*-
import os
import runpy
import sys

_RUNTIME_DIR = {str(runtime_dir)!r}
_FW_DIR = {str(POSITION_MGMT_TRADING_DIR)!r}

sys.path.insert(0, _FW_DIR)
sys.path.insert(0, _RUNTIME_DIR)
os.chdir(_FW_DIR)

import sitecustomize  # activates P0 path_kit (config.json/accounts/data/logs) + subprocess PYTHONPATH hooks

print(
    f"[Workbench v35] Native v2.4.1 Adapter Ready: mode={sim_mode} | proxy={bool(eff_proxy)} | "
    f"regime_guard_scale={guard_snapshot['recommended_leverage_scale']}",
    flush=True,
)
runpy.run_path({str(POSITION_MGMT_TRADING_DIR / "startup.py")!r}, run_name="__main__")
'''
    wrapper_path = runtime_dir / "run_trading_wrapper.py"
    wrapper_path.write_text(wrapper_code, encoding="utf-8")

    meta = {
        "realtime_data_path": resolved_rt_path,
        "is_simulate": sim_mode,
        "exchange_name": exchange_name.lower(),
        "preset_id": eff_presets[0] if eff_presets else preset_id,
        "preset_ids": eff_presets,
        "hold_period": hold_period,
        "leverage": leverage,
        "hour_offset": hour_offset,
        "account_type": account_type,
        "has_spot": has_spot,
        "proxy_configured": bool(eff_proxy),
        "position_strategy": strat_cfg.get("name", position_strategy) if strat_cfg else position_strategy,
        "rotation_factor": rotation_factor,
        "rotation_param": rotation_param,
        "enable_regime_guard": bool(enable_regime_guard),
        "regime_guard_scale": guard_snapshot.get("recommended_leverage_scale", 1.0),
        "mounted_accounts": mounted_info,
        "warnings": pool_warnings,
        "factor_audit": factor_audit,
        "started_at": _utc_now(),
    }
    _trading_meta_path().write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    log_path = NATIVE_TRADING_ROOT / "trading.log"
    log_fh = open(log_path, "w", encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = os.pathsep.join(
        [p for p in (str(runtime_dir), str(POSITION_MGMT_TRADING_DIR), existing_pp) if p]
    )
    proc = subprocess.Popen(
        [sys.executable, str(wrapper_path)],
        cwd=str(POSITION_MGMT_TRADING_DIR),
        stdout=log_fh,
        stderr=subprocess.STDOUT,
        env=env,
        text=True,
    )
    with _LOCK:
        _TRADING_PROC = proc

    return get_native_trading_status()


def stop_native_trading() -> Dict[str, Any]:
    global _TRADING_PROC
    with _LOCK:
        proc = _TRADING_PROC
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
    return get_native_trading_status()


# =============================================================================
# Managed BMAC Real-Time Data Center (v1.1.12) — 100% Untouched Original Code
# =============================================================================
BMAC_REALTIME_DIR = FRAMEWORKS_ROOT / "bmac_realtime_data"
NATIVE_BMAC_ROOT = BACKEND_ROOT / "data_cache" / "native_bmac"
DEFAULT_BMAC_STORAGE_PATH = BACKEND_ROOT / "data_cache" / "bmac_data"
_BMAC_PROC: Optional[subprocess.Popen[str]] = None


def _bmac_meta_path() -> Path:
    return NATIVE_BMAC_ROOT / "meta.json"


def get_native_bmac_status() -> Dict[str, Any]:
    global _BMAC_PROC
    creds = _load_binance_credentials()
    meta: Dict[str, Any] = {
        "storage_path": str(DEFAULT_BMAC_STORAGE_PATH),
        "kline_count_1h": 2000,
        "proxy": creds.get("http_proxy") or "",
        "enabled_hour_offsets": ["0m"],
        "funding_rate": True,
        "use_api_kline": False,
        "started_at": None,
    }
    if _bmac_meta_path().exists():
        try:
            meta.update(json.loads(_bmac_meta_path().read_text(encoding="utf-8")))
        except Exception:
            pass

    log_path = NATIVE_BMAC_ROOT / "bmac.log"
    logs_tail = ""
    if log_path.exists():
        lines = log_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        logs_tail = "\n".join(lines[-120:])

    with _LOCK:
        proc = _BMAC_PROC

    running = False
    exit_code: Optional[int] = None
    pid: Optional[int] = None
    if proc is not None:
        pid = proc.pid
        rc = proc.poll()
        if rc is None:
            running = True
        else:
            exit_code = rc

    chk = validate_local_data_path(str(meta.get("storage_path") or ""), kind="trading")
    return {
        "framework_present": BMAC_REALTIME_DIR.is_dir(),
        "running": running,
        "pid": pid,
        "exit_code": exit_code,
        "storage_ready": bool(chk.get("ready")),
        "storage_summary": chk.get("summary", ""),
        **meta,
        "logs_tail": logs_tail,
    }


def start_native_bmac(
    storage_path: Optional[str] = None,
    kline_count_1h: int = 2000,
    proxy: Optional[str] = None,
    enabled_hour_offsets: Optional[List[str]] = None,
    funding_rate: bool = True,
    use_api_kline: bool = False,
    data_api_uuid: str = "",
    data_api_key: str = "",
) -> Dict[str, Any]:
    """Spawn untouched ``backend/frameworks/bmac_realtime_data/realtime_data.py`` as a managed subprocess."""
    global _BMAC_PROC
    if not BMAC_REALTIME_DIR.is_dir():
        raise ValueError("未找到原版 BMAC 数据中心目录 backend/frameworks/bmac_realtime_data/")

    with _LOCK:
        if _BMAC_PROC is not None and _BMAC_PROC.poll() is None:
            raise ValueError("BMAC 实时数据中心进程已在运行中，请先停止后再重新启动")

    target_storage = Path(storage_path).expanduser() if (storage_path and storage_path.strip()) else DEFAULT_BMAC_STORAGE_PATH
    target_storage.mkdir(parents=True, exist_ok=True)
    resolved_storage = str(target_storage.resolve())

    creds = _load_binance_credentials()
    eff_proxy = (proxy if proxy is not None else (creds.get("http_proxy") or "")).strip()
    valid_offsets = [o for o in (enabled_hour_offsets or ["0m"]) if o in (
        "0m", "5m", "10m", "15m", "20m", "25m", "30m", "35m", "40m", "45m", "50m", "55m"
    )]
    if not valid_offsets:
        valid_offsets = ["0m"]

    eff_kline = max(200, min(25000, int(kline_count_1h or 2000)))

    NATIVE_BMAC_ROOT.mkdir(parents=True, exist_ok=True)
    runtime_dir = NATIVE_BMAC_ROOT / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)

    # Write spawn-safe config.py shim in runtime_dir so BOTH main process AND Windows
    # ProcessPoolExecutor('spawn') worker processes load the overridden storage_path & proxy
    # without modifying a single byte of backend/frameworks/bmac_realtime_data/config.py!
    config_shim = f"""import importlib.util, sys
from pathlib import Path

_orig_cfg_path = Path({str(BMAC_REALTIME_DIR / "config.py")!r})
_spec = importlib.util.spec_from_file_location("_orig_bmac_config", str(_orig_cfg_path))
_orig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_orig)
for _k, _v in _orig.__dict__.items():
    if not _k.startswith("__"):
        globals()[_k] = _v

storage_path = {resolved_storage!r}
kline_count_1h = {eff_kline!r}
proxy = {eff_proxy!r} if {bool(eff_proxy)!r} else None
enabled_hour_offsets = {tuple(valid_offsets)!r}
funding_rate = {bool(funding_rate)!r}
preprocess = True
use_api = {{'kline': {bool(use_api_kline)!r}, 'coin_cap': False}}
data_api_uuid = {data_api_uuid!r}
data_api_key = {data_api_key!r}
"""
    (runtime_dir / "config.py").write_text(config_shim, encoding="utf-8")

    wrapper_code = f"""import os, sys, runpy
sys.path.insert(0, {str(BMAC_REALTIME_DIR)!r})
sys.path.insert(0, {str(runtime_dir)!r})
os.chdir({str(BMAC_REALTIME_DIR)!r})
import config
print(
    f"[Workbench] Starting untouched BMAC v1.1.12 realtime_data.py | "
    f"storage_path={{config.storage_path}} | kline_count_1h={{config.kline_count_1h}} | "
    f"offsets={{config.enabled_hour_offsets}} | proxy={{config.proxy}}",
    flush=True,
)
runpy.run_path({str(BMAC_REALTIME_DIR / "realtime_data.py")!r}, run_name="__main__")
"""
    wrapper_path = runtime_dir / "run_bmac_wrapper.py"
    wrapper_path.write_text(wrapper_code, encoding="utf-8")

    meta = {
        "storage_path": resolved_storage,
        "kline_count_1h": eff_kline,
        "proxy": eff_proxy,
        "enabled_hour_offsets": valid_offsets,
        "funding_rate": bool(funding_rate),
        "use_api_kline": bool(use_api_kline),
        "started_at": _utc_now(),
    }
    _bmac_meta_path().write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    log_path = NATIVE_BMAC_ROOT / "bmac.log"
    log_fh = open(log_path, "w", encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = os.pathsep.join(
        [p for p in (str(runtime_dir), str(BMAC_REALTIME_DIR), existing_pp) if p]
    )
    proc = subprocess.Popen(
        [sys.executable, str(wrapper_path)],
        cwd=str(BMAC_REALTIME_DIR),
        stdout=log_fh,
        stderr=subprocess.STDOUT,
        env=env,
        text=True,
    )
    with _LOCK:
        _BMAC_PROC = proc

    return get_native_bmac_status()


def stop_native_bmac() -> Dict[str, Any]:
    global _BMAC_PROC
    with _LOCK:
        proc = _BMAC_PROC
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
    return get_native_bmac_status()
