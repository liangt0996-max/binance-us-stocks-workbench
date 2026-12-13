"""Native Quantclass Subprocess Runner for untouched ``position_mgmt`` (v2.3.0) & ``position_mgmt_trading`` (v2.4.1).

Executes the user's EXACT original frameworks under ``backend/frameworks/`` with ZERO modifications:
- Reads multi-GB local Quantclass preprocessed data (``pre_data_path`` / ``realtime_data_path``)
  directly from local disk (0 MB network transfer, never blocks FastAPI).
- Materializes a complete isolated overlay directory containing unified ``factors/``, ``sections/``,
  ``positions/``, ``signals/``, and ``capital_flows/`` packages from ALL uploaded Quantclass bundles
  (including ``PctChange``, all 69 momentum factors, ``08_82694``, ``06_75107``, ``OtherMarketNewCoin`` /
  ``其他市场新币``, and ``ClassicTwoRiskResidual``) and exports it on ``PYTHONPATH`` so every
  ``ProcessPoolExecutor`` worker and child subprocess on Windows/macOS/Linux resolves 100% of
  coin-selection AND position-management factors with zero omissions.
- Runs a strict pre-flight zero-omission dependency audit across ``factor_list``, ``filter_list``,
  ``filter_list_post``, position-management ``strategy_config`` factors, and timing signals before
  spawning either backtest or live trading.
"""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from .crypto_client import _load_binance_credentials
from .multi_factor_backtest import CRYPTO_PRESETS

BACKEND_ROOT = Path(__file__).resolve().parents[2]
FRAMEWORKS_ROOT = BACKEND_ROOT / "frameworks"
POSITION_MGMT_DIR = FRAMEWORKS_ROOT / "position_mgmt"
POSITION_MGMT_TRADING_DIR = FRAMEWORKS_ROOT / "position_mgmt_trading"
NATIVE_RUNS_ROOT = BACKEND_ROOT / "data_cache" / "native_runs"
NATIVE_TRADING_ROOT = BACKEND_ROOT / "data_cache" / "native_trading"

_LOCK = threading.Lock()
_BACKTEST_PROCS: Dict[str, subprocess.Popen[str]] = {}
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
        # Fallback: hours since first listing bar for swap-only symbols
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
    """Build complete ``factors/``, ``sections/``, ``positions/``, ``signals/``, ``capital_flows/``
    inside ``overlay_dir`` so every parent AND Windows ``spawn`` child worker process resolves
    100% of coin-selection and position-management factors without modifying ``backend/frameworks/``.
    """
    factors_dir = overlay_dir / "factors"
    sections_dir = overlay_dir / "sections"
    positions_dir = overlay_dir / "positions"
    signals_dir = overlay_dir / "signals"
    capflow_dir = overlay_dir / "capital_flows"

    for d in (factors_dir, sections_dir, positions_dir, signals_dir, capflow_dir):
        d.mkdir(parents=True, exist_ok=True)
        init_f = d / "__init__.py"
        if not init_f.exists():
            init_f.write_text("# Auto-generated isolated overlay package\n", encoding="utf-8")

    # 1. Merge ALL time-series / OHLCV / BTC-relative / filter factors
    factor_sources: List[Tuple[Path, bool]] = [
        (primary_framework_dir / "factors", False),
        (POSITION_MGMT_DIR / "factors", False),
        (POSITION_MGMT_TRADING_DIR / "factors", False),  # ensures PctChange.py is available in backtest too
        (FRAMEWORKS_ROOT / "momentum_factors_69" / "factors", False),
        (FRAMEWORKS_ROOT / "momentum_factors_69" / "factors_need_btc_close", True),
        (FRAMEWORKS_ROOT / "short_strategy_82694" / "factors", False),
        (FRAMEWORKS_ROOT / "short_strategy_75107" / "factors", False),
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

    # Synthesize OtherMarketNewCoin.py AND its Chinese alias 其他市场新币.py (used by 06_75107)
    for alias in ("OtherMarketNewCoin", "其他市场新币"):
        if alias not in seen_factors:
            (factors_dir / f"{alias}.py").write_text(_OTHER_MARKET_NEW_COIN_CODE, encoding="utf-8")
            seen_factors.add(alias)
            available_factors.append(alias)

    # 2. Merge ALL cross-sectional factors into sections/
    section_sources = [
        primary_framework_dir / "sections",
        POSITION_MGMT_DIR / "sections",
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

    # 3. Copy positions/, signals/, capital_flows/ from primary framework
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
    available_capflows = _copy_pkg(primary_framework_dir / "capital_flows", capflow_dir)

    return {
        "factors": sorted(available_factors),
        "sections": sorted(available_sections),
        "positions": sorted(available_positions),
        "signals": sorted(available_signals),
        "capital_flows": sorted(available_capflows),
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

    # 1. Position-management level (strategy_config)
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

    # 2. Sub-strategy coin-selection & filter level (strategy_pool)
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
            for key in ("factor_list", "long_factor_list", "short_factor_list", "filter_list", "filter_list_post", "long_filter_list", "short_filter_list", "long_filter_list_post", "short_filter_list_post"):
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


def _extract_orig_config_strategies(config_py: Path) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Safely parse literal ``strategy_config`` and ``strategy_pool`` from original config.py for audit."""
    try:
        tree = ast.parse(config_py.read_text(encoding="utf-8", errors="ignore"))
        s_cfg: Dict[str, Any] = {}
        s_pool: List[Dict[str, Any]] = []
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                if name == "strategy_config":
                    val = ast.literal_eval(node.value)
                    if isinstance(val, dict):
                        s_cfg = val
                elif name == "strategy_pool":
                    val = ast.literal_eval(node.value)
                    if isinstance(val, list):
                        s_pool = val
        return s_cfg, s_pool
    except Exception:
        return {}, []


def validate_local_data_path(path_str: str, kind: str = "backtest") -> Dict[str, Any]:
    """Validate a local Quantclass preprocess or realtime data directory without loading it into RAM."""
    raw = str(path_str or "").strip()
    if not raw:
        return {"exists": False, "path": "", "summary": "路径为空，请填写本机 Quantclass 数据目录路径", "files": []}
    p = Path(raw).expanduser()
    if not p.exists() or not p.is_dir():
        return {
            "exists": False,
            "path": str(p),
            "summary": f"本机目录不存在：{p}（请确认已在本机启动工作台并填写正确磁盘路径）",
            "files": [],
        }

    expected = (
        ["market_pivot_spot.pkl", "market_pivot_swap.pkl", "spot_dict.pkl", "swap_dict.pkl"]
        if kind == "backtest"
        else ["spot", "swap", "data_ready"]
    )
    found_expected = [name for name in expected if (p / name).exists()]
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

    return {
        "exists": True,
        "path": str(p),
        "expected_matched": found_expected,
        "ready": len(found_expected) > 0 or len(sample_files) > 0,
        "sample_total_mb": round(total_size_mb, 2),
        "files": sample_files[:12],
        "summary": (
            f"目录有效，已检测到核心预处理文件: {', '.join(found_expected)}（本机直读，零网络上传）"
            if found_expected
            else f"目录存在（含 {len(sample_files)} 项），请确认目录内包含 Quantclass 预处理数据"
        ),
    }


def _preset_to_native_strategy_pool(
    preset_id: str,
    hold_period: str = "1H",
    leverage: float = 1.0,
    position_strategy: str = "FixedRatioStrategy",
    rotation_factor: str = "PctChange",
    rotation_param: int = 24,
) -> tuple[str, Dict[str, Any], List[Dict[str, Any]]]:
    """Translate a workbench preset into native position_mgmt strategy_config & strategy_pool."""
    preset = CRYPTO_PRESETS.get(preset_id)
    if not preset:
        return "native_default", {}, []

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

    if position_strategy == "RotationStrategy":
        strategy_config = {
            "name": "RotationStrategy",
            "hold_period": hold_period,
            "params": {
                "factor_list": [
                    (rotation_factor or "PctChange", False, int(rotation_param or 24), 1),
                ],
            },
        }
    else:
        strategy_config = {
            "name": "FixedRatioStrategy",
            "hold_period": hold_period,
            "params": {"cap_ratios": [1.0]},
        }

    strategy_pool = [
        {
            "strategy_list": [
                {
                    "strategy": preset_id,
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
            ]
        }
    ]
    return preset_id, strategy_config, strategy_pool


def start_native_backtest(
    pre_data_path: str,
    preset_id: str = "crypto_82694_qinyueyin",
    start_date: str = "2024-01-01 00:00:00",
    end_date: str = "2026-06-01",
    hold_period: str = "1H",
    leverage: float = 1.0,
    backtest_name: Optional[str] = None,
    use_original_config_only: bool = False,
) -> Dict[str, Any]:
    """Spawn the untouched ``backend/frameworks/position_mgmt/backtest.py`` in an async subprocess."""
    if not POSITION_MGMT_DIR.is_dir():
        raise ValueError("未找到原生回测框架目录 backend/frameworks/position_mgmt/")

    check = validate_local_data_path(pre_data_path, kind="backtest")
    if not check["exists"]:
        raise ValueError(check["summary"])

    run_id = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:6]
    run_dir = NATIVE_RUNS_ROOT / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    # Materialize unified factors/, sections/, positions/, signals/, capital_flows/ in run_dir
    inventory = _materialize_native_overlay_packages(run_dir, POSITION_MGMT_DIR)

    eff_name = (backtest_name or f"wb_{preset_id}_{run_id[-6:]}").strip()
    if use_original_config_only:
        audit_cfg, audit_pool = _extract_orig_config_strategies(POSITION_MGMT_DIR / "config.py")
        strat_cfg, strat_pool = {}, []
    else:
        _, strat_cfg, strat_pool = _preset_to_native_strategy_pool(
            preset_id, hold_period=hold_period, leverage=leverage
        )
        audit_cfg, audit_pool = strat_cfg, strat_pool

    # Zero-omission pre-flight factor & position-management audit
    factor_audit = audit_native_strategy_factors(audit_cfg, audit_pool, inventory)
    if not factor_audit["all_present"]:
        shutil.rmtree(run_dir, ignore_errors=True)
        raise ValueError(
            "策略因子完整性校验未通过，已拦截启动以避免遗漏：" + "；".join(factor_audit["missing_items"])
        )

    # Generate isolated overlay config.py inheriting untouched position_mgmt/config.py
    override_lines = [
        "import importlib.util as _ilu",
        "from pathlib import Path as _Path",
        f"_orig_cfg_path = _Path({str(POSITION_MGMT_DIR / 'config.py')!r})",
        "_spec = _ilu.spec_from_file_location('_orig_pm_config', str(_orig_cfg_path))",
        "_orig = _ilu.module_from_spec(_spec)",
        "_spec.loader.exec_module(_orig)",
        "for _k in dir(_orig):",
        "    if not _k.startswith('__'):",
        "        globals()[_k] = getattr(_orig, _k)",
        f"pre_data_path = {str(Path(pre_data_path).expanduser())!r}",
        "raw_data_path = _Path(pre_data_path)",
        "spot_path = raw_data_path / 'spot_dict.pkl'",
        "swap_path = raw_data_path / 'swap_dict.pkl'",
        f"start_date = {start_date!r}",
        f"end_date = {end_date!r}",
        f"backtest_name = {eff_name!r}",
        f"leverage = {float(leverage)!r}",
    ]
    if not use_original_config_only and strat_cfg and strat_pool:
        override_lines.append(f"strategy_config = {strat_cfg!r}")
        override_lines.append(f"strategy_pool = {strat_pool!r}")

    (run_dir / "config.py").write_text("\n".join(override_lines) + "\n", encoding="utf-8")

    wrapper_code = f'''# -*- coding: utf-8 -*-
import os
import runpy
import sys

# Overlay dir FIRST so config, factors.*, sections.*, positions.*, signals.* resolve cleanly
# in both main process AND every ProcessPoolExecutor child worker (Windows spawn safe)
sys.path.insert(0, {str(POSITION_MGMT_DIR)!r})
sys.path.insert(0, {str(run_dir)!r})
os.chdir({str(POSITION_MGMT_DIR)!r})

print(
    f"[Workbench] Factor & Position-Mgmt Audit OK: "
    f"available_factors={factor_audit['total_available_factors']}, "
    f"coin_factors={factor_audit['coin_factors']}, "
    f"position_factors={factor_audit['position_factors']}",
    flush=True,
)

# Prevent blocking browser popup in headless/web mode while still generating all CSV/HTML reports
import core.backtest as _cb
_orig_step6 = _cb.step6_simulate_performance
def _headless_step6(*args, **kwargs):
    kwargs["if_show_plot"] = False
    return _orig_step6(*args, **kwargs)
_cb.step6_simulate_performance = _headless_step6

print("[Workbench] Starting native backend/frameworks/position_mgmt/backtest.py ...", flush=True)
runpy.run_path({str(POSITION_MGMT_DIR / "backtest.py")!r}, run_name="__main__")
print("[Workbench] Native position_mgmt backtest finished cleanly.", flush=True)
'''
    wrapper_path = run_dir / "run_wrapper.py"
    wrapper_path.write_text(wrapper_code, encoding="utf-8")

    log_path = run_dir / "run.log"
    meta = {
        "run_id": run_id,
        "backtest_name": eff_name,
        "preset_id": preset_id,
        "pre_data_path": str(Path(pre_data_path).expanduser()),
        "start_date": start_date,
        "end_date": end_date,
        "hold_period": hold_period,
        "leverage": leverage,
        "use_original_config_only": use_original_config_only,
        "factor_audit": factor_audit,
        "started_at": _utc_now(),
        "started_ts": time.time(),
    }
    (run_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    log_fh = open(log_path, "w", encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    # Critical for Windows ProcessPoolExecutor ('spawn'): every child worker inherits PYTHONPATH
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = os.pathsep.join(
        [p for p in (str(run_dir), str(POSITION_MGMT_DIR), existing_pp) if p]
    )
    proc = subprocess.Popen(
        [sys.executable, str(wrapper_path)],
        cwd=str(POSITION_MGMT_DIR),
        stdout=log_fh,
        stderr=subprocess.STDOUT,
        env=env,
        text=True,
    )
    with _LOCK:
        _BACKTEST_PROCS[run_id] = proc

    return get_native_backtest_status(run_id)


def _try_parse_native_backtest_outputs(backtest_name: str) -> Optional[Dict[str, Any]]:
    """Locate and parse native position_mgmt CSV results (资金曲线.csv & 策略评价.csv)."""
    search_roots = [
        POSITION_MGMT_DIR / "data" / "回测结果" / backtest_name,
        POSITION_MGMT_DIR / "data" / backtest_name,
    ]
    target_dir: Optional[Path] = None
    for cand in search_roots:
        if cand.is_dir():
            target_dir = cand
            break
    if target_dir is None:
        return None

    out: Dict[str, Any] = {"output_dir": str(target_dir), "metrics": {}, "equity_curve": []}
    for eval_name in ("策略评价.csv", "evaluate.csv"):
        ep = target_dir / eval_name
        if ep.exists():
            try:
                edf = pd.read_csv(ep, encoding="utf-8-sig")
                if not edf.empty:
                    out["metrics"] = {str(k): str(v) for k, v in edf.iloc[0].to_dict().items()}
            except Exception:
                pass
            break

    for eq_name in ("资金曲线.csv", "资金曲线_再择时.csv", "资金曲线_加减仓.csv"):
        qp = target_dir / eq_name
        if qp.exists():
            try:
                qdf = pd.read_csv(qp, encoding="utf-8-sig")
                if not qdf.empty and "净值" in qdf.columns:
                    date_col = "candle_begin_time" if "candle_begin_time" in qdf.columns else qdf.columns[0]
                    step = max(1, len(qdf) // 600)
                    sampled = qdf.iloc[::step]
                    if len(qdf) > 1 and sampled.index[-1] != qdf.index[-1]:
                        sampled = pd.concat([sampled, qdf.iloc[[-1]]])
                    peak = 1.0
                    curve = []
                    for _, row in sampled.iterrows():
                        nav = float(row["净值"])
                        peak = max(peak, nav)
                        dd = (nav / peak - 1.0) * 100.0 if peak > 0 else 0.0
                        curve.append(
                            {
                                "date": str(row[date_col])[:16],
                                "nav": round(nav, 4),
                                "benchmark_nav": 1.0,
                                "drawdown": round(dd, 2),
                            }
                        )
                    out["equity_curve"] = curve
            except Exception:
                pass
            break
    return out


def get_native_backtest_status(run_id: str) -> Dict[str, Any]:
    run_dir = NATIVE_RUNS_ROOT / run_id
    meta_path = run_dir / "meta.json"
    if not meta_path.exists():
        raise ValueError(f"未找到原生回测任务: {run_id}")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    log_path = run_dir / "run.log"
    logs_tail = ""
    if log_path.exists():
        lines = log_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        logs_tail = "\n".join(lines[-120:])

    with _LOCK:
        proc = _BACKTEST_PROCS.get(run_id)

    exit_code: Optional[int] = None
    if proc is not None:
        rc = proc.poll()
        if rc is None:
            status = "running"
        elif rc == 0:
            status = "completed"
            exit_code = 0
        else:
            status = "failed"
            exit_code = rc
    else:
        status = "completed" if "finished cleanly" in logs_tail else "stopped"

    parsed = _try_parse_native_backtest_outputs(meta["backtest_name"]) if status == "completed" else None

    return {
        **meta,
        "status": status,
        "exit_code": exit_code,
        "pid": proc.pid if proc else None,
        "elapsed_sec": round(time.time() - float(meta.get("started_ts", time.time())), 1),
        "logs_tail": logs_tail,
        "parsed_output": parsed,
    }


def stop_native_backtest(run_id: str) -> Dict[str, Any]:
    with _LOCK:
        proc = _BACKTEST_PROCS.get(run_id)
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
    return get_native_backtest_status(run_id)


def list_native_backtest_runs() -> List[Dict[str, Any]]:
    if not NATIVE_RUNS_ROOT.exists():
        return []
    runs = []
    for d in sorted(NATIVE_RUNS_ROOT.iterdir(), reverse=True)[:15]:
        if d.is_dir() and (d / "meta.json").exists():
            try:
                runs.append(get_native_backtest_status(d.name))
            except Exception:
                continue
    return runs


# ==============================================================================
# Native position_mgmt_trading v2.4.1 Runner (startup.py)
# ==============================================================================

def _trading_meta_path() -> Path:
    return NATIVE_TRADING_ROOT / "meta.json"


def get_native_trading_status() -> Dict[str, Any]:
    global _TRADING_PROC
    meta: Dict[str, Any] = {
        "realtime_data_path": "",
        "is_simulate": "debug",
        "exchange_name": "binance",
        "preset_id": "crypto_82694_qinyueyin",
        "hold_period": "1H",
        "leverage": 0.5,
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
    is_simulate: str = "debug",
    exchange_name: str = "binance",
    preset_id: str = "crypto_82694_qinyueyin",
    hold_period: str = "1H",
    leverage: float = 0.5,
    confirm_real_trading: bool = False,
) -> Dict[str, Any]:
    """Spawn the untouched ``backend/frameworks/position_mgmt_trading/startup.py`` as a managed subprocess."""
    global _TRADING_PROC
    if not POSITION_MGMT_TRADING_DIR.is_dir():
        raise ValueError("未找到原生实盘框架目录 backend/frameworks/position_mgmt_trading/")

    sim_mode = is_simulate.strip().lower()
    if sim_mode not in ("debug", "simulate", "none"):
        raise ValueError("is_simulate 仅支持 debug（预演）/ simulate（模拟盘）/ none（实盘）")

    check = validate_local_data_path(realtime_data_path, kind="trading")
    if not check["exists"]:
        raise ValueError(check["summary"])

    creds = _load_binance_credentials()
    if sim_mode == "none":
        if not confirm_real_trading:
            raise ValueError("启动真实实盘模式 (is_simulate='none') 必须勾选 confirm_real_trading 确认项")
        if not creds.get("api_key") or not creds.get("api_secret"):
            raise ValueError("启动真实实盘模式前，请先在「币安 API 设置」中保存您的 API Key 与 Secret")

    with _LOCK:
        if _TRADING_PROC is not None and _TRADING_PROC.poll() is None:
            raise ValueError("原生实盘引擎进程已在运行中，请先停止后再重新启动")

    NATIVE_TRADING_ROOT.mkdir(parents=True, exist_ok=True)
    runtime_dir = NATIVE_TRADING_ROOT / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    accounts_dir = runtime_dir / "accounts"
    accounts_dir.mkdir(parents=True, exist_ok=True)

    # Materialize unified factors/, sections/, positions/, signals/ in runtime_dir
    inventory = _materialize_native_overlay_packages(runtime_dir, POSITION_MGMT_TRADING_DIR)
    _, strat_cfg, strat_pool = _preset_to_native_strategy_pool(preset_id, hold_period=hold_period, leverage=leverage)

    # Strict zero-omission audit for BOTH coin selection and position management
    factor_audit = audit_native_strategy_factors(strat_cfg, strat_pool, inventory)
    if not factor_audit["all_present"]:
        raise ValueError(
            "实盘策略因子完整性校验未通过，已拦截启动：" + "；".join(factor_audit["missing_items"])
        )

    # Generate active account file under runtime_dir/accounts/ so startup.py load_account_units() finds it
    acct_cfg = {
        "apiKey": creds.get("api_key", ""),
        "secret": creds.get("api_secret", ""),
        "exchange_name": exchange_name.lower(),
        "hour_offset": "0m",
        "account_type": "普通账户",
        "is_pure_long": False,
        "has_spot": False,
    }
    account_file = accounts_dir / "wb_active_account.py"
    account_lines = [
        "# Auto-generated active account profile for untouched position_mgmt_trading",
        f"account_config = {acct_cfg!r}",
        f"strategy_name = {preset_id!r}",
        f"strategy_config = {strat_cfg!r}",
        f"strategy_pool = {strat_pool!r}",
        f"leverage = {float(leverage)!r}",
        "black_list = []",
        "white_list = []",
        "min_kline_num = 168",
        "get_kline_num = 999",
    ]
    account_file.write_text("\n".join(account_lines) + "\n", encoding="utf-8")

    # Generate isolated overlay config.py inheriting untouched position_mgmt_trading/config.py
    override_lines = [
        "import importlib.util as _ilu",
        "from pathlib import Path as _Path",
        f"_orig_cfg_path = _Path({str(POSITION_MGMT_TRADING_DIR / 'config.py')!r})",
        "_spec = _ilu.spec_from_file_location('_orig_pmt_config', str(_orig_cfg_path))",
        "_orig = _ilu.module_from_spec(_spec)",
        "_spec.loader.exec_module(_orig)",
        "for _k in dir(_orig):",
        "    if not _k.startswith('__'):",
        "        globals()[_k] = getattr(_orig, _k)",
        f"realtime_data_path = {str(Path(realtime_data_path).expanduser())!r}",
        f"is_simulate = {sim_mode!r}",
        f"is_debug = {sim_mode != 'none'!r}",
        f"exchange_name = {exchange_name.lower()!r}",
        f"leverage = {float(leverage)!r}",
    ]
    if strat_cfg and strat_pool:
        override_lines.append(f"strategy_config = {strat_cfg!r}")
        override_lines.append(f"strategy_pool = {strat_pool!r}")

    (runtime_dir / "config.py").write_text("\n".join(override_lines) + "\n", encoding="utf-8")

    # Wrapper patches PROJECT_ROOT for accounts/ discovery and ensures child account_exec.py
    # keeps runtime_dir ahead of POSITION_MGMT_TRADING_DIR on PYTHONPATH
    wrapper_code = f'''# -*- coding: utf-8 -*-
import os
import runpy
import subprocess
import sys
from pathlib import Path as _Path

_RUNTIME_DIR = {str(runtime_dir)!r}
_FW_DIR = {str(POSITION_MGMT_TRADING_DIR)!r}
_COMBINED_PP = os.pathsep.join([_RUNTIME_DIR, _FW_DIR])

sys.path.insert(0, _FW_DIR)
sys.path.insert(0, _RUNTIME_DIR)
os.chdir(_FW_DIR)

import core.utils.path_kit as _pk
_orig_get_folder_path = _pk.get_folder_path
def _overlay_get_folder_path(*paths, as_path_type=False, **kwargs):
    if paths and paths[0] == "accounts":
        p = _Path(_RUNTIME_DIR).joinpath(*paths)
        return p if as_path_type else str(p)
    return _orig_get_folder_path(*paths, as_path_type=as_path_type, **kwargs)
_pk.get_folder_path = _overlay_get_folder_path

import core.account_manager as _am
_am.get_folder_path = _overlay_get_folder_path
def _overlay_run_account_exec(account_path, run_time, *args):
    env = {{**os.environ, "X3S_TRADING_ACCOUNT": str(account_path), "PYTHONPATH": _COMBINED_PP}}
    subprocess.run(
        [sys.executable, _pk.get_file_path("core", "account_exec.py"), f"{{int(run_time.timestamp())}}", *args],
        check=True,
        env=env,
    )
_am.run_account_exec = _overlay_run_account_exec

print(
    f"[Workbench] Live Factor & Position-Mgmt Audit OK: "
    f"available_factors={factor_audit['total_available_factors']}, "
    f"coin_factors={factor_audit['coin_factors']}, "
    f"position_factors={factor_audit['position_factors']}",
    flush=True,
)
print("[Workbench] Starting native backend/frameworks/position_mgmt_trading/startup.py ...", flush=True)
runpy.run_path({str(POSITION_MGMT_TRADING_DIR / "startup.py")!r}, run_name="__main__")
'''
    wrapper_path = runtime_dir / "run_trading_wrapper.py"
    wrapper_path.write_text(wrapper_code, encoding="utf-8")

    meta = {
        "realtime_data_path": str(Path(realtime_data_path).expanduser()),
        "is_simulate": sim_mode,
        "exchange_name": exchange_name.lower(),
        "preset_id": preset_id,
        "hold_period": hold_period,
        "leverage": leverage,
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
