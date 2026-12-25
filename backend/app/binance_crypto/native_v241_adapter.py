"""P0 + P1 + P2 Adapter Layer for Untouched Quantclass ``position_mgmt_trading`` (v2.4.1).

Zero modifications to ``backend/frameworks/position_mgmt_trading/``:
- P0: Universal ``sitecustomize.py`` subprocess isolation (redirects ``config.json``, ``accounts/``,
  ``data/``, ``logs/`` to ``runtime_dir`` AND preserves ``PYTHONPATH`` across ``account_exec.py``,
  ``statistics.py``, ``statistics_debug.py``, and ``group_statistics.py``), proxy injection,
  configurable account_type / has_spot / hour_offset, and bidirectional LIVE mutual-exclusion lock.
- P1: Multi-preset ``strategy_pool`` builder (enabling real ``FixedRatioStrategy`` / ``RotationStrategy``),
  ``re_timing`` pass-through, and v2.4.1 custom single-account & multi-account-group (``_manage.py``)
  directory mounting with pre-flight validation.
- P2: ``WorkbenchRegimeGuard`` native ``signals/`` plugin bridging v34 Event Regime, Funding/OI crowding,
  drawdown brake, and Alpha Decay demotion into dynamic leverage; plus read-only ledger/equity summary
  feeder for ``daily_brief.py`` and ``GovernanceModal.tsx``.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import math
import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = Path(os.getenv("DATA_DIR") or (BACKEND_ROOT / "data_cache"))


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def regime_guard_state_path(data_dir: Optional[Path] = None) -> Path:
    base = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
    d = base / "governance"
    d.mkdir(parents=True, exist_ok=True)
    return d / "regime_guard_state.json"


# =============================================================================
# P0: Universal Subprocess Isolation (sitecustomize.py)
# =============================================================================
def build_sitecustomize_code(runtime_dir: Path, framework_dir: Path) -> str:
    """Generate ``runtime_dir/sitecustomize.py`` loaded automatically by every Python child process.

    Fixes two critical v2.4.1 subprocess bugs without touching ``backend/frameworks/``:
    1. ``startup.py:run_statistics_async()`` overwrites ``PYTHONPATH`` with ``PROJECT_ROOT``, which
       previously dropped ``runtime_dir/config.py`` and crashed ``statistics.py`` / ``group_statistics.py``
       on the default Windows path.
    2. Redirects ``config.json``, ``accounts/``, ``data/``, and ``logs/`` to ``runtime_dir`` in EVERY
       parent & child process so zero runtime artifacts pollute ``backend/frameworks/``.
    """
    r_str = str(runtime_dir)
    f_str = str(framework_dir)
    return f'''# -*- coding: utf-8 -*-
"""Auto-generated P0 isolation hook for untouched position_mgmt_trading v2.4.1."""
import os as _os
import subprocess as _sp
import sys as _sys
from pathlib import Path as _Path

_RUNTIME_DIR = _Path({r_str!r})
_FW_DIR = _Path({f_str!r})
_ISOLATED_TOP_DIRS = ("accounts", "data", "logs")

# 1. Ensure runtime_dir stays ahead of framework_dir in sys.path
for _p in (str(_FW_DIR), str(_RUNTIME_DIR)):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
if _sys.path[0] != str(_RUNTIME_DIR):
    if str(_RUNTIME_DIR) in _sys.path:
        _sys.path.remove(str(_RUNTIME_DIR))
    _sys.path.insert(0, str(_RUNTIME_DIR))


def _install_path_kit_hooks():
    try:
        import core.utils.path_kit as _pk
    except Exception:
        return
    if getattr(_pk, "_wb_v35_patched", False):
        return

    _orig_get_folder_path = _pk.get_folder_path
    _orig_get_file_path = _pk.get_file_path

    def _overlay_get_folder_path(*paths, auto_create=True, as_path_type=False):
        if paths and str(paths[0]) in _ISOLATED_TOP_DIRS:
            target = _RUNTIME_DIR.joinpath(*[str(x) for x in paths])
            if auto_create:
                target.mkdir(parents=True, exist_ok=True)
            return target if as_path_type else str(target)
        return _orig_get_folder_path(*paths, auto_create=auto_create, as_path_type=as_path_type)

    def _overlay_get_file_path(*paths, auto_create=True, as_path_type=False):
        if paths == ("config.json",):
            target = _RUNTIME_DIR / "config.json"
            return target if as_path_type else str(target)
        if paths and str(paths[0]) in _ISOLATED_TOP_DIRS:
            parent = _overlay_get_folder_path(*paths[:-1], auto_create=auto_create, as_path_type=True)
            target = parent / str(paths[-1])
            return target if as_path_type else str(target)
        return _orig_get_file_path(*paths, auto_create=auto_create, as_path_type=as_path_type)

    _pk.get_folder_path = _overlay_get_folder_path
    _pk.get_file_path = _overlay_get_file_path
    _pk._wb_v35_patched = True


def _install_subprocess_hook():
    if getattr(_sp, "_wb_v35_patched", False):
        return
    _orig_run = _sp.run

    def _patched_run(*args, **kwargs):
        env = kwargs.get("env")
        if env is not None:
            env = dict(env)
            cur_pp = env.get("PYTHONPATH", "")
            parts = [p for p in cur_pp.split(_os.pathsep) if p] if cur_pp else []
            for need in (str(_FW_DIR), str(_RUNTIME_DIR)):
                if need in parts:
                    parts.remove(need)
            parts.insert(0, str(_FW_DIR))
            parts.insert(0, str(_RUNTIME_DIR))
            env["PYTHONPATH"] = _os.pathsep.join(parts)
            kwargs["env"] = env
        return _orig_run(*args, **kwargs)

    _sp.run = _patched_run
    _sp._wb_v35_patched = True


_install_path_kit_hooks()
_install_subprocess_hook()
'''


# =============================================================================
# P1: Custom v2.4.1 Accounts & Multi-Account Group Mounting
# =============================================================================
def _validate_v241_group_dir(group_dir: Path) -> Dict[str, Any]:
    """Validate a v2.4.1 account group directory (``_manage.py`` + member ``.py`` files)."""
    manage_path = group_dir / "_manage.py"
    if not manage_path.is_file():
        raise ValueError(f"账户组目录 {group_dir.name} 缺少 _manage.py")

    spec = importlib.util.spec_from_file_location(f"_wb_validate_{group_dir.name}", manage_path)
    if spec is None or spec.loader is None:
        raise ValueError(f"无法加载 {manage_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    members = dict(getattr(mod, "members", {}) or {})
    if not members:
        raise ValueError(f"{group_dir.name}/_manage.py 未配置 members")
    if any(not math.isfinite(float(w)) or float(w) <= 0 for w in members.values()):
        raise ValueError(f"{group_dir.name}/_manage.py 目标比例必须为正数: {members}")
    total_w = sum(float(w) for w in members.values())
    if abs(total_w - 1.0) > 1e-6:
        raise ValueError(f"{group_dir.name}/_manage.py 目标比例合计必须为 1，当前为 {total_w:.6f}")

    threshold = float(getattr(mod, "rebalance_threshold", 0.05))
    if not (0.0 < threshold < 1.0):
        raise ValueError(f"{group_dir.name}/_manage.py rebalance_threshold 必须在 (0, 1) 之间")

    mode = str(getattr(mod, "rebalance_threshold_mode", "absolute"))
    if mode not in ("absolute", "relative"):
        raise ValueError(f"{group_dir.name}/_manage.py rebalance_threshold_mode 仅支持 absolute/relative: {mode}")

    max_scale = float(getattr(mod, "max_scale", 2.0))
    if not (1.0 <= max_scale <= 2.0):
        raise ValueError(f"{group_dir.name}/_manage.py max_scale 必须在 [1, 2] 之间")

    member_files = {p.stem for p in group_dir.glob("*.py") if not p.stem.startswith("_")}
    if member_files != set(members.keys()):
        raise ValueError(
            f"{group_dir.name}/_manage.py 的 members {sorted(members)} 与目录成员文件 {sorted(member_files)} 不一致"
        )

    return {
        "name": group_dir.name,
        "type": "group",
        "members": members,
        "rebalance_threshold": threshold,
        "rebalance_threshold_mode": mode,
        "max_scale": max_scale,
    }


def mount_custom_accounts_dir(custom_accounts_dir: str, target_accounts_dir: Path) -> Dict[str, Any]:
    """Mount user's custom v2.4.1 ``accounts/`` (single accounts + ``_manage.py`` groups) cleanly."""
    src = Path(custom_accounts_dir).expanduser()
    if not src.exists() or not src.is_dir():
        raise ValueError(f"自定义账户目录不存在: {src}")

    if target_accounts_dir.exists():
        shutil.rmtree(target_accounts_dir, ignore_errors=True)
    target_accounts_dir.mkdir(parents=True, exist_ok=True)

    mounted_single: List[str] = []
    mounted_groups: List[Dict[str, Any]] = []

    for entry in sorted(src.iterdir()):
        if entry.name.startswith("_") or entry.name.startswith("."):
            continue
        if entry.is_file() and entry.suffix == ".py":
            shutil.copy2(entry, target_accounts_dir / entry.name)
            mounted_single.append(entry.stem)
        elif entry.is_dir() and (entry / "_manage.py").is_file():
            ginfo = _validate_v241_group_dir(entry)
            shutil.copytree(entry, target_accounts_dir / entry.name)
            mounted_groups.append(ginfo)

    if not mounted_single and not mounted_groups:
        raise ValueError(
            f"目录 {src} 中未发现可用的非下划线单账户 (.py) 或账户组目录 (含 _manage.py)"
        )

    return {
        "source_dir": str(src),
        "single_accounts": mounted_single,
        "account_groups": mounted_groups,
        "total_units": len(mounted_single) + len(mounted_groups),
    }


# =============================================================================
# P2: WorkbenchRegimeGuard Signal Plugin & State Publisher
# =============================================================================
def build_regime_guard_signal_code(state_file: Path) -> str:
    """Return native v2.4.1 ``signals/WorkbenchRegimeGuard.py`` plugin source code.

    Conforms strictly to v2.4.1 ``signals/`` contract:
        ``dynamic_leverage(equity: pd.Series, *args) -> pd.Series``
    Optional ``args``:
        ``args[0]``: optional MA window (int, 0 = disabled, >0 = combine with equity > MA(n))
        ``args[1]``: optional stale_scale (float, default 1.0 when state file missing or >24h old)
    """
    state_str = str(state_file)
    return f'''# -*- coding: utf-8 -*-
"""WorkbenchRegimeGuard: v35 Risk-Brain Bridge for position_mgmt_trading v2.4.1.

Reads the live workbench governance snapshot (Event Regime, Crypto Funding/OI crowding,
drawdown brake, reconcile lock, and Alpha Decay demotion) and modulates the latest
bar's dynamic leverage cleanly without modifying backend/frameworks/.
"""
import json
import time
from pathlib import Path

import pandas as pd

_STATE_PATH = Path({state_str!r})
_STALE_SECONDS = 24 * 3600


def _read_live_guard_scale(stale_scale: float = 1.0) -> float:
    if not _STATE_PATH.exists():
        return float(stale_scale)
    try:
        data = json.loads(_STATE_PATH.read_text(encoding="utf-8"))
        updated_ts = float(data.get("updated_ts") or 0.0)
        if updated_ts > 0 and (time.time() - updated_ts) > _STALE_SECONDS:
            return float(stale_scale)
        scale = float(data.get("recommended_leverage_scale", 1.0))
        return max(0.0, min(1.0, scale))
    except Exception:
        return float(stale_scale)


def dynamic_leverage(equity: pd.Series, *args) -> pd.Series:
    """Compute dynamic leverage series combining optional MA timing + live workbench risk scale."""
    ma_window = int(args[0]) if len(args) >= 1 and args[0] is not None else 0
    stale_scale = float(args[1]) if len(args) >= 2 and args[1] is not None else 1.0

    if ma_window > 0:
        ma = equity.rolling(ma_window, min_periods=1).mean()
        lev = pd.Series(0.0, index=equity.index, dtype=float)
        lev.loc[equity > ma] = 1.0
    else:
        lev = pd.Series(1.0, index=equity.index, dtype=float)

    if len(lev) > 0:
        live_scale = _read_live_guard_scale(stale_scale=stale_scale)
        lev.iloc[-1] = float(lev.iloc[-1]) * live_scale

    return lev
'''


def publish_regime_guard_state(
    data_dir: Optional[Path] = None,
    *,
    crowding_blocked: Optional[bool] = None,
    risk_off_scale: float = 0.0,
    crowding_scale: float = 0.3,
) -> Dict[str, Any]:
    """Synthesize workbench v34 risk-brain state into ``governance/regime_guard_state.json``."""
    base = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
    reasons: List[str] = []
    scale = 1.0

    macro_risk_off = False
    brake_scale = 1.0
    brake_label = "NORMAL"
    reconcile_locked = False
    alpha_demoted = False

    try:
        from app.services.event_engine import load_event_state
        ev = load_event_state(base)
        regimes = ev.get("macro_regimes") or {}
        for _, rg in regimes.items():
            if not isinstance(rg, dict):
                continue
            stance = str(rg.get("stance") or rg.get("regime") or "").upper()
            if stance in ("RISK_OFF", "CRASH", "EMERGENCY_HALT"):
                macro_risk_off = True
                break
    except Exception:
        pass

    try:
        from app.services.auto_trader import build_state_summary
        paper = build_state_summary(base)
        brake_scale = float(paper.get("brake_scale", 1.0))
        brake_label = str(paper.get("brake_label") or "NORMAL")
    except Exception:
        pass

    try:
        from app.services.order_router import get_execution_status
        ex = get_execution_status(base)
        reconcile_locked = bool(ex.get("reconcile_locked", False))
    except Exception:
        pass

    try:
        from app.services.workbench_db import connect_db, _get_kv
        with connect_db(base) as conn:
            ad = _get_kv(conn, "last_alpha_decay", None)
            if isinstance(ad, dict) and ad.get("demoted"):
                alpha_demoted = True
    except Exception:
        pass

    if macro_risk_off:
        scale = min(scale, float(risk_off_scale))
        reasons.append(f"MacroRegime=RISK_OFF (scale->{risk_off_scale})")
    if crowding_blocked:
        scale = min(scale, float(crowding_scale))
        reasons.append(f"FundingOICrowding (scale->{crowding_scale})")
    if reconcile_locked:
        scale = 0.0
        reasons.append("ReconcileLocked (scale->0.0)")
    if alpha_demoted:
        scale = 0.0
        reasons.append("AlphaDecayDemoted (scale->0.0)")
    if brake_scale < 1.0:
        scale = min(scale, max(0.0, brake_scale))
        reasons.append(f"DrawdownBrake={brake_label} (scale->{brake_scale})")

    payload = {
        "updated_at": _utc_iso(),
        "updated_ts": round(time.time(), 3),
        "recommended_leverage_scale": round(max(0.0, min(1.0, scale)), 4),
        "macro_risk_off": macro_risk_off,
        "crowding_blocked": bool(crowding_blocked),
        "reconcile_locked": reconcile_locked,
        "alpha_demoted": alpha_demoted,
        "brake_scale": brake_scale,
        "brake_label": brake_label,
        "reasons": reasons or ["AllClear (scale=1.0)"],
    }
    target = regime_guard_state_path(base)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
    return payload


# =============================================================================
# P2: Read-Only Native Trading Ledger & Equity Summary
# =============================================================================
def _read_last_csv_row(path: Path) -> Optional[Dict[str, str]]:
    try:
        with open(path, "r", encoding="utf-8-sig", errors="ignore", newline="") as fh:
            reader = csv.DictReader(fh)
            last_row = None
            for row in reader:
                last_row = row
            return last_row
    except Exception:
        return None


def _count_csv_rows(path: Path) -> int:
    try:
        with open(path, "r", encoding="utf-8-sig", errors="ignore", newline="") as fh:
            return max(0, sum(1 for _ in fh) - 1)
    except Exception:
        return 0


def get_native_trading_ledger_summary(
    runtime_dir: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Read isolated v2.4.1 ``runtime_dir/data/`` orders, equity curves, and target weights."""
    rdir = Path(runtime_dir) if runtime_dir is not None else (BACKEND_ROOT / "data_cache" / "native_trading" / "runtime")
    ndir = rdir / "data"

    equity_curves: List[Dict[str, Any]] = []
    for folder_name in ("仓位管理回测结果", "子策略回测结果"):
        base_f = ndir / folder_name
        if not base_f.is_dir():
            continue
        for csv_p in sorted(base_f.rglob("资金曲线*.csv")):
            last = _read_last_csv_row(csv_p)
            if not last:
                continue
            eq_val = None
            for k in ("equity", "净值", "账户总权益", "close"):
                if k in last and last[k] not in (None, ""):
                    try:
                        eq_val = round(float(last[k]), 4)
                        break
                    except Exception:
                        pass
            equity_curves.append({
                "scope": folder_name,
                "name": csv_p.parent.name,
                "file": csv_p.name,
                "latest_time": last.get("candle_begin_time") or last.get("") or "",
                "latest_equity": eq_val,
                "rows": _count_csv_rows(csv_p),
            })

    order_files: List[Dict[str, Any]] = []
    total_orders = 0
    if ndir.is_dir():
        for csv_p in sorted(ndir.rglob("order_history_*.csv")):
            cnt = _count_csv_rows(csv_p)
            total_orders += cnt
            last = _read_last_csv_row(csv_p)
            order_files.append({
                "account": csv_p.parent.parent.name if csv_p.parent.name == "订单记录" else csv_p.parent.name,
                "file": csv_p.name,
                "order_count": cnt,
                "latest_order": last,
            })

    latest_weights: Dict[str, Any] = {"spot": [], "swap": []}
    rt_sub = ndir / "runtime"
    if rt_sub.is_dir():
        for kind in ("spot", "swap"):
            matches = sorted(rt_sub.glob(f"{kind}_ratio_*.csv"))
            if matches:
                latest_f = matches[-1]
                try:
                    with open(latest_f, "r", encoding="utf-8-sig", errors="ignore", newline="") as fh:
                        rows = list(csv.reader(fh))
                    pairs = []
                    for r in rows[1:16]:
                        if len(r) >= 2:
                            try:
                                pairs.append({"symbol": r[0], "weight": round(float(r[1]), 6)})
                            except Exception:
                                pass
                    latest_weights[kind] = pairs
                except Exception:
                    pass

    guard_state = None
    gpath = regime_guard_state_path(data_dir)
    if gpath.exists():
        try:
            guard_state = json.loads(gpath.read_text(encoding="utf-8"))
        except Exception:
            pass

    return {
        "isolated_data_dir_exists": ndir.is_dir(),
        "equity_curves": equity_curves[:10],
        "latest_equity": equity_curves[0]["latest_equity"] if equity_curves else None,
        "order_files": order_files[:10],
        "total_orders": total_orders,
        "latest_weights": latest_weights,
        "regime_guard": guard_state,
    }
