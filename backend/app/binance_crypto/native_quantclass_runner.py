"""Native Quantclass Subprocess Runner for untouched ``position_mgmt`` (v2.3.0) & ``position_mgmt_trading`` (v2.4.1).

Executes the user's EXACT original frameworks under ``backend/frameworks/`` with ZERO modifications:
- Reads multi-GB local Quantclass preprocessed data (``pre_data_path`` / ``realtime_data_path``)
  directly from local disk (0 MB network transfer, never blocks FastAPI).
- Uses an isolated per-run overlay directory under ``backend/data_cache/native_runs/`` (or
  ``native_trading/``) so ``import config`` resolves our generated config while all ``core/``
  modules run straight from ``backend/frameworks/position_mgmt/`` or ``position_mgmt_trading/``.
- Pre-registers all 75 Quantclass factors (``momentum_factors_69``, ``short_strategy_82694``,
  ``short_strategy_75107``) into ``FactorHub._factor_cache`` at subprocess startup so any
  uploaded strategy runs natively on full-market 400~800+ coins (including delisted coins).
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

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


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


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
) -> tuple[str, Dict[str, Any], List[Dict[str, Any]]]:
    """Translate a workbench preset (or 'default_config') into native position_mgmt strategy_config & strategy_pool."""
    preset = CRYPTO_PRESETS.get(preset_id)
    if not preset:
        # Fallback: default BTC timing strategy from config.py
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


def _build_factor_preloader_code() -> str:
    """Python snippet injected in subprocess wrapper to register all 75 factors into FactorHub._factor_cache."""
    return f'''
import importlib.util
from pathlib import Path as _P

def _preload_all_uploaded_factors():
    from core.utils.factor_hub import FactorHub
    fw_root = _P({str(FRAMEWORKS_ROOT)!r})
    sources = [
        (fw_root / "momentum_factors_69" / "factors", False),
        (fw_root / "momentum_factors_69" / "factors_need_btc_close", False),
        (fw_root / "momentum_factors_69" / "sections", True),
        (fw_root / "short_strategy_82694" / "factors", False),
        (fw_root / "short_strategy_75107" / "factors", False),
    ]
    loaded = 0
    for folder, is_cross in sources:
        if not folder.exists():
            continue
        for py_file in sorted(folder.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            fname = py_file.stem
            if fname in FactorHub._factor_cache:
                continue
            try:
                spec = importlib.util.spec_from_file_location(f"_wb_qc_{{fname}}", str(py_file))
                if spec and spec.loader:
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    content = {{k: getattr(mod, k) for k in dir(mod) if not k.startswith("__")}}
                    content["is_cross"] = is_cross
                    FactorHub._factor_cache[fname] = type(fname, (), content)
                    loaded += 1
            except Exception as e:
                print(f"[Workbench FactorPreloader] skip {{fname}}: {{e}}", flush=True)
    print(f"[Workbench] Preloaded {{loaded}} uploaded Quantclass factors into native FactorHub.", flush=True)
'''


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

    eff_name = (backtest_name or f"wb_{preset_id}_{run_id[-6:]}").strip()
    _, strat_cfg, strat_pool = _preset_to_native_strategy_pool(preset_id, hold_period=hold_period, leverage=leverage)

    # Generate isolated overlay config.py that inherits original position_mgmt/config.py verbatim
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
        f"raw_data_path = _Path(pre_data_path)",
        f"start_date = {start_date!r}",
        f"end_date = {end_date!r}",
        f"backtest_name = {eff_name!r}",
        f"leverage = {float(leverage)!r}",
    ]
    if not use_original_config_only and strat_cfg and strat_pool:
        override_lines.append(f"strategy_config = {strat_cfg!r}")
        override_lines.append(f"strategy_pool = {strat_pool!r}")

    (run_dir / "config.py").write_text("\n".join(override_lines) + "\n", encoding="utf-8")

    # Generate wrapper that executes untouched position_mgmt/backtest.py headlessly
    wrapper_code = f'''# -*- coding: utf-8 -*-
import os
import runpy
import sys

# Ensure overlay config.py takes precedence over original config.py
sys.path.insert(0, {str(POSITION_MGMT_DIR)!r})
sys.path.insert(0, {str(run_dir)!r})
os.chdir({str(POSITION_MGMT_DIR)!r})

{_build_factor_preloader_code()}

_preload_all_uploaded_factors()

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
        "started_at": _utc_now(),
        "started_ts": time.time(),
    }
    (run_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    log_fh = open(log_path, "w", encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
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
        logs_tail = "\n".join(lines[-100:])

    with _LOCK:
        proc = _TRADING_PROC

    running = bool(proc is not None and proc.poll() is None)
    return {
        **meta,
        "framework_present": POSITION_MGMT_TRADING_DIR.is_dir(),
        "running": running,
        "pid": proc.pid if running and proc else None,
        "exit_code": None if running else (proc.poll() if proc else None),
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
            raise ValueError("真实实盘模式需要先在「设置 → 数据源」配置币安 API Key 与 Secret")

    with _LOCK:
        if _TRADING_PROC is not None and _TRADING_PROC.poll() is None:
            raise ValueError("原生实盘引擎 startup.py 已在运行中，请先停止后再重新启动")

    NATIVE_TRADING_ROOT.mkdir(parents=True, exist_ok=True)
    _, strat_cfg, strat_pool = _preset_to_native_strategy_pool(preset_id, hold_period=hold_period, leverage=leverage)

    overlay_lines = [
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
        f"exchange_name = {exchange_name!r}",
        f"strategy_name = {preset_id!r}",
        f"leverage = {float(leverage)!r}",
    ]
    if strat_cfg and strat_pool:
        overlay_lines.append(f"strategy_config = {strat_cfg!r}")
        overlay_lines.append(f"strategy_pool = {strat_pool!r}")

    (NATIVE_TRADING_ROOT / "config.py").write_text("\n".join(overlay_lines) + "\n", encoding="utf-8")

    wrapper_code = f'''# -*- coding: utf-8 -*-
import os
import runpy
import sys

sys.path.insert(0, {str(POSITION_MGMT_TRADING_DIR)!r})
sys.path.insert(0, {str(NATIVE_TRADING_ROOT)!r})
os.chdir({str(POSITION_MGMT_TRADING_DIR)!r})

{_build_factor_preloader_code()}

_preload_all_uploaded_factors()
print("[Workbench] Starting native backend/frameworks/position_mgmt_trading/startup.py ...", flush=True)
runpy.run_path({str(POSITION_MGMT_TRADING_DIR / "startup.py")!r}, run_name="__main__")
'''
    wrapper_path = NATIVE_TRADING_ROOT / "run_trading_wrapper.py"
    wrapper_path.write_text(wrapper_code, encoding="utf-8")

    meta = {
        "realtime_data_path": str(Path(realtime_data_path).expanduser()),
        "is_simulate": sim_mode,
        "exchange_name": exchange_name,
        "preset_id": preset_id,
        "hold_period": hold_period,
        "leverage": leverage,
        "started_at": _utc_now(),
    }
    _trading_meta_path().write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    log_path = NATIVE_TRADING_ROOT / "trading.log"
    log_fh = open(log_path, "w", encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    if creds.get("http_proxy"):
        env["HTTP_PROXY"] = creds["http_proxy"]
        env["HTTPS_PROXY"] = creds["http_proxy"]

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
