"""Unified Quantclass FactorHub Runner for all untouched factor packages under backend/frameworks/.

Supports the complete 沧浪亭 (position-mgmt / position-mgmt-trading) factor contract:
1. Time-series OHLCV factors (``momentum_factors_69/factors/``, 64 factors)
2. BTC-relative factors requiring ``btc_close`` (``momentum_factors_69/factors_need_btc_close/``, 4 factors)
3. Cross-sectional panel factors (``momentum_factors_69/sections/``, e.g. ``ClassicTwoRiskResidual``)
4. Strategy-bundled factors:
   - ``short_strategy_82694/factors/`` (``UpVolumeRatio``, ``CorrBTC``, ``BTCBias``, ``HoursSinceSpotAndSwap``)
   - ``short_strategy_75107/factors/`` (``Volume``)
5. Quantclass filter expressions (``pct:<0.1``, ``val:>0``, ``rank:<=5``, etc.)
6. Multi-factor weighted cross-sectional ranking (``factor_list``)

Zero modifications are made to any file under ``backend/frameworks/``.
"""
from __future__ import annotations

import ast
import importlib.util
import logging
import re
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

FRAMEWORKS_ROOT = Path(__file__).resolve().parents[2] / "frameworks"

FACTOR_SOURCES: List[Dict[str, Any]] = [
    {
        "dir": FRAMEWORKS_ROOT / "momentum_factors_69" / "factors",
        "category": "momentum_ohlcv",
        "category_label": "经典动量时序因子 (OHLCV)",
        "source_package": "momentum_factors_69",
        "is_cross": False,
        "needs_btc": False,
        "needs_eth": False,
        "default_param": 24,
    },
    {
        "dir": FRAMEWORKS_ROOT / "momentum_factors_69" / "factors_need_btc_close",
        "category": "btc_relative",
        "category_label": "相对 BTC 基准因子 (extra_data)",
        "source_package": "momentum_factors_69",
        "is_cross": False,
        "needs_btc": True,
        "needs_eth": False,
        "default_param": 24,
    },
    {
        "dir": FRAMEWORKS_ROOT / "momentum_factors_69" / "sections",
        "category": "cross_section",
        "category_label": "全市场截面因子 (sections)",
        "source_package": "momentum_factors_69",
        "is_cross": True,
        "needs_btc": True,
        "needs_eth": True,
        "default_param": 24,
    },
    {
        "dir": FRAMEWORKS_ROOT / "short_strategy_82694" / "factors",
        "category": "strategy_82694",
        "category_label": "08_82694 落单狗2.0·琴月阴专属因子",
        "source_package": "short_strategy_82694",
        "is_cross": False,
        "needs_btc": False,  # auto-detected per file via extra_data_dict
        "needs_eth": False,
        "default_param": 24,
    },
    {
        "dir": FRAMEWORKS_ROOT / "short_strategy_75107" / "factors",
        "category": "strategy_75107",
        "category_label": "06_75107 向东流专属因子",
        "source_package": "short_strategy_75107",
        "is_cross": False,
        "needs_btc": False,
        "needs_eth": False,
        "default_param": 24,
    },
]

_CUSTOM_DEFAULT_PARAMS: Dict[str, Any] = {
    "UpVolumeRatio": 300,
    "CorrBTC": 300,
    "BTCBias": 24,
    "HoursSinceSpotAndSwap": 1,
    "Volume": 24,
    "ClassicTwoRiskResidual": 24,
}

_CUSTOM_DESCRIPTIONS: Dict[str, str] = {
    "UpVolumeRatio": "上涨成交量占比：滚动 N 周期内上涨 K 线成交量 / 下跌 K 线成交量（琴月阴核心空头因子）",
    "CorrBTC": "与 BTC 涨跌幅滚动相关系数（琴月阴前置过滤器，pct:<0.1 筛选弱相关独立行情币种）",
    "BTCBias": "BTC 收盘价相对 N 周期均线乖离率（大盘择时后置过滤器，val:>0 判断强势环境）",
    "HoursSinceSpotAndSwap": "同时上线现货与永续合约至今的小时数（用于剔除单市场或新上线极短币种）",
    "Volume": "滚动 N 周期累计成交额 quote_volume（向东流空头选币因子）",
}


@dataclass
class FactorSpec:
    name: str
    file_path: Path
    category: str
    category_label: str
    source_package: str
    is_cross: bool
    needs_btc: bool
    needs_eth: bool
    default_param: Any
    description: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "category": self.category,
            "category_label": self.category_label,
            "source_package": self.source_package,
            "is_cross": self.is_cross,
            "needs_btc": self.needs_btc,
            "needs_eth": self.needs_eth,
            "default_param": self.default_param,
            "description": self.description,
            "runnable_crypto": True,
        }



_LISTING_CSV_PATH = FRAMEWORKS_ROOT / "short_strategy_75107" / "data" / "listings" / "listings_all.csv"
_OKX_LISTING_CSV_PATH = FRAMEWORKS_ROOT / "short_strategy_75107" / "data" / "listings" / "okx_spot_listing.csv"
_OTHER_MARKET_BASES_CACHE: Optional[set[str]] = None
_OTHER_MARKET_LISTING_TIMES_CACHE: Optional[Dict[str, pd.Timestamp]] = None


def _normalize_base_coin(val: str) -> str:
    s = str(val or "").strip().upper().replace("/", "-").replace("_", "-")
    base = s.split("-")[0]
    if base.endswith("USDT") and len(base) > 4:
        base = base[:-4]
    return base


def _load_other_market_listing_times() -> Dict[str, pd.Timestamp]:
    """Load each coin's latest external-market listing timestamp (naive UTC) from 06_75107 CSVs."""
    global _OTHER_MARKET_LISTING_TIMES_CACHE
    if _OTHER_MARKET_LISTING_TIMES_CACHE is not None:
        return _OTHER_MARKET_LISTING_TIMES_CACHE
    times: Dict[str, pd.Timestamp] = {}

    # 1. okx_spot_listing.csv (columns: symbol, first, last)
    if _OKX_LISTING_CSV_PATH.exists():
        try:
            df_okx = pd.read_csv(_OKX_LISTING_CSV_PATH)
            if "symbol" in df_okx.columns and "first" in df_okx.columns:
                parsed = pd.to_datetime(df_okx["first"], errors="coerce", utc=True).dt.tz_localize(None)
                for sym_val, ts in zip(df_okx["symbol"], parsed):
                    base = _normalize_base_coin(sym_val)
                    if base and pd.notna(ts):
                        prev = times.get(base)
                        if prev is None or ts > prev:
                            times[base] = ts
        except Exception:
            pass

    # 2. listings_all.csv (columns: symbol, date, market, type, source) — overrides with newer announcements
    if _LISTING_CSV_PATH.exists():
        try:
            df_all = pd.read_csv(_LISTING_CSV_PATH)
            if "symbol" in df_all.columns and "date" in df_all.columns:
                parsed = pd.to_datetime(df_all["date"], errors="coerce", utc=True).dt.tz_localize(None)
                for sym_val, ts in zip(df_all["symbol"], parsed):
                    base = _normalize_base_coin(sym_val)
                    if base and pd.notna(ts):
                        prev = times.get(base)
                        if prev is None or ts > prev:
                            times[base] = ts
        except Exception:
            pass

    _OTHER_MARKET_LISTING_TIMES_CACHE = times
    return times


def _load_other_market_bases() -> set[str]:
    global _OTHER_MARKET_BASES_CACHE
    if _OTHER_MARKET_BASES_CACHE is not None:
        return _OTHER_MARKET_BASES_CACHE
    bases = set(_load_other_market_listing_times().keys())
    _OTHER_MARKET_BASES_CACHE = bases
    return bases

_REGISTRY_CACHE: Optional[Dict[str, FactorSpec]] = None
_MODULE_CACHE: Dict[str, Any] = {}


def _extract_docstring_and_meta(py_path: Path) -> Tuple[str, bool]:
    """Read module docstring and detect whether file references btc_close/extra_data_dict."""
    try:
        src = py_path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return "", False
    needs_btc = ("btc_close" in src) or ("coin-btc" in src)
    doc = ""
    try:
        tree = ast.parse(src)
        raw_doc = ast.get_docstring(tree) or ""
        first_line = raw_doc.strip().splitlines()[0].strip() if raw_doc.strip() else ""
        # Skip generic copyright headers
        if first_line and "邢不行" not in first_line and "版权" not in first_line:
            doc = first_line
    except Exception:
        pass
    return doc, needs_btc


def discover_all_factors(force_refresh: bool = False) -> Dict[str, FactorSpec]:
    """Discover and cache all Quantclass factor files across untouched frameworks."""
    global _REGISTRY_CACHE
    if _REGISTRY_CACHE is not None and not force_refresh:
        return _REGISTRY_CACHE

    registry: Dict[str, FactorSpec] = {}
    for src in FACTOR_SOURCES:
        folder: Path = src["dir"]
        if not folder.exists():
            continue
        for py_file in sorted(folder.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            fname = py_file.stem
            if fname in registry:
                continue
            doc, file_needs_btc = _extract_docstring_and_meta(py_file)
            desc = _CUSTOM_DESCRIPTIONS.get(fname) or doc or f"{fname} ({src['category_label']})"
            registry[fname] = FactorSpec(
                name=fname,
                file_path=py_file,
                category=src["category"],
                category_label=src["category_label"],
                source_package=src["source_package"],
                is_cross=bool(src["is_cross"]),
                needs_btc=bool(src["needs_btc"] or file_needs_btc),
                needs_eth=bool(src["needs_eth"]),
                default_param=_CUSTOM_DEFAULT_PARAMS.get(fname, src["default_param"]),
                description=desc,
            )

    if _LISTING_CSV_PATH.exists() or _OKX_LISTING_CSV_PATH.exists():
        registry["OtherMarketNewCoin"] = FactorSpec(
            name="OtherMarketNewCoin",
            file_path=_LISTING_CSV_PATH if _LISTING_CSV_PATH.exists() else _OKX_LISTING_CSV_PATH,
            category="strategy_75107",
            category_label="06_75107 向东流专属因子 (外部上市表)",
            source_package="short_strategy_75107",
            is_cross=False,
            needs_btc=False,
            needs_eth=False,
            default_param=1,
            description="基于 06_75107 原包 listings_all.csv / okx_spot_listing.csv 标记其他交易所新上线币种（1=命中，0=未命中）",
        )
    _REGISTRY_CACHE = registry
    return registry


def list_all_factors_metadata() -> List[Dict[str, Any]]:
    reg = discover_all_factors()
    return [spec.to_dict() for spec in reg.values()]


def load_factor_module(factor_name: str) -> Tuple[Any, FactorSpec]:
    reg = discover_all_factors()
    if factor_name not in reg:
        raise KeyError(f"未找到因子 '{factor_name}'（当前已注册 {len(reg)} 个 Quantclass 因子）")
    spec = reg[factor_name]
    if factor_name in _MODULE_CACHE:
        return _MODULE_CACHE[factor_name], spec

    module_key = f"_qc_factor_{spec.source_package}_{factor_name}"
    loader_spec = importlib.util.spec_from_file_location(module_key, str(spec.file_path))
    if loader_spec is None or loader_spec.loader is None:
        raise RuntimeError(f"无法加载因子模块: {spec.file_path}")
    mod = importlib.util.module_from_spec(loader_spec)
    loader_spec.loader.exec_module(mod)
    _MODULE_CACHE[factor_name] = mod
    return mod, spec


def _coerce_param(param: Any, default_param: Any) -> Any:
    if param is None or param == "":
        return default_param
    if isinstance(param, (int, float)):
        return int(param) if float(param).is_integer() else float(param)
    if isinstance(param, str):
        s = param.strip()
        try:
            v = float(s)
            return int(v) if v.is_integer() else v
        except ValueError:
            return s
    return param


def compute_factor_matrix(
    panel: Dict[str, pd.DataFrame],
    symbols: List[str],
    factor_name: str,
    param: Any = None,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Compute a factor across all symbols, returning a wide matrix [index=candle_begin_time, columns=symbols].

    Handles both time-series factors (``is_cross=False``) and cross-sectional panel factors
    (``is_cross=True``, e.g. ``ClassicTwoRiskResidual``). Never applies ``bfill()``.
    """
    if factor_name == "OtherMarketNewCoin":
        listing_times = _load_other_market_listing_times()
        series_map: Dict[str, pd.Series] = {}
        for sym in symbols:
            df = panel.get(sym)
            if df is None or df.empty:
                continue
            base = _normalize_base_coin(sym)
            idx = pd.DatetimeIndex(df["candle_begin_time"])
            if idx.tz is not None:
                idx_naive = idx.tz_convert("UTC").tz_localize(None)
            else:
                idx_naive = idx
            list_ts = listing_times.get(base)
            if list_ts is None:
                series_map[sym] = pd.Series(np.nan, index=idx, dtype=float)
            else:
                hours = (idx_naive - list_ts).total_seconds() / 3600.0
                # Only valid (>0) after listing timestamp; before listing is NaN
                vals = np.where(hours > 0.0, hours, np.nan)
                series_map[sym] = pd.Series(vals, index=idx, dtype=float)
        mat = pd.DataFrame(series_map).sort_index() if series_map else pd.DataFrame(columns=symbols)
        total_cells = int(mat.size) if not mat.empty else 0
        valid_cells = int(mat.notna().sum().sum()) if not mat.empty else 0
        return mat, {
            "name": "OtherMarketNewCoin",
            "param": _coerce_param(param, 1),
            "category": "strategy_75107",
            "is_cross": False,
            "needs_btc": False,
            "valid_ratio_pct": round(valid_cells / total_cells * 100.0, 2) if total_cells > 0 else 0.0,
        }

    mod, spec = load_factor_module(factor_name)
    eff_param = _coerce_param(param, spec.default_param)
    col_name = f"{factor_name}_{eff_param}"

    if spec.is_cross:
        frames = [df.copy() for sym, df in panel.items() if not df.empty]
        if not frames:
            return pd.DataFrame(columns=symbols), {"name": factor_name, "param": eff_param, "error": "empty_panel"}
        long_df = pd.concat(frames, ignore_index=True)
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            out_long = mod.signal(long_df, eff_param, col_name)
        mat = out_long.pivot_table(
            index="candle_begin_time",
            columns="symbol",
            values=col_name,
            aggfunc="last",
        )
        mat = mat.reindex(columns=[s for s in symbols if s in mat.columns])
    else:
        series_map: Dict[str, pd.Series] = {}
        for sym in symbols:
            df = panel.get(sym)
            if df is None or df.empty:
                continue
            work = df.copy().reset_index(drop=True)
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore')
                    out_df = mod.signal(work, eff_param, col_name)
                if col_name in out_df.columns:
                    s = pd.to_numeric(out_df[col_name], errors="coerce").replace([np.inf, -np.inf], np.nan)
                    s.index = pd.DatetimeIndex(out_df["candle_begin_time"])
                    series_map[sym] = s
            except Exception as exc:
                logger.warning("Factor %s(%s) failed on %s: %s", factor_name, eff_param, sym, exc)
        mat = pd.DataFrame(series_map)

    if not mat.empty:
        mat = mat.sort_index()
        mat = mat.replace([np.inf, -np.inf], np.nan)

    total_cells = int(mat.size) if not mat.empty else 0
    valid_cells = int(mat.notna().sum().sum()) if not mat.empty else 0
    diag = {
        "name": factor_name,
        "param": eff_param,
        "category": spec.category,
        "is_cross": spec.is_cross,
        "needs_btc": spec.needs_btc,
        "valid_ratio_pct": round(valid_cells / total_cells * 100.0, 2) if total_cells > 0 else 0.0,
    }
    return mat, diag


_FILTER_RE = re.compile(r"^\s*(pct|val|rank)\s*:\s*(<=|>=|<|>|==|!=)\s*(-?\d+(?:\.\d+)?)\s*$", re.IGNORECASE)


def _compare(values: pd.DataFrame, op: str, threshold: float) -> pd.DataFrame:
    if op == "<":
        return values < threshold
    if op == "<=":
        return values <= threshold
    if op == ">":
        return values > threshold
    if op == ">=":
        return values >= threshold
    if op == "==":
        return values == threshold
    if op == "!=":
        return values != threshold
    raise ValueError(f"Unsupported filter operator: {op}")


def apply_filter_expr(
    factor_matrix: pd.DataFrame,
    expr: str,
    ascending: bool = True,
) -> pd.DataFrame:
    """Evaluate a Quantclass filter expression against a wide factor matrix.

    Supported formats (matching ``position-mgmt`` / ``position-mgmt-trading``):
    - ``pct:<0.1`` / ``pct:<=0.3`` / ``pct:>0.5`` (cross-sectional percentile in (0, 1])
    - ``val:>0`` / ``val:>=0`` / ``val:<0.05`` (raw factor value)
    - ``rank:<=5`` / ``rank:<10`` (1-based cross-sectional rank)

    Returns a boolean DataFrame with the same index and columns. NaN entries evaluate to False.
    """
    m = _FILTER_RE.match(str(expr or ""))
    if not m:
        raise ValueError(
            f"无效的过滤表达式 '{expr}'，请使用 Quantclass 格式如 'pct:<0.3'、'val:>0' 或 'rank:<=10'"
        )
    mode = m.group(1).lower()
    op = m.group(2)
    threshold = float(m.group(3))

    if factor_matrix.empty:
        return pd.DataFrame(dtype=bool)

    if mode == "val":
        mask = _compare(factor_matrix, op, threshold)
    elif mode == "pct":
        pct_mat = factor_matrix.rank(axis=1, pct=True, ascending=ascending)
        mask = _compare(pct_mat, op, threshold)
    else:  # rank
        rank_mat = factor_matrix.rank(axis=1, method="min", ascending=ascending)
        mask = _compare(rank_mat, op, threshold)

    return mask.fillna(False).astype(bool)


def compute_multi_factor_score(
    factor_matrices: List[Tuple[pd.DataFrame, bool, float]],
    eligible_mask: pd.DataFrame,
) -> pd.DataFrame:
    """Combine multiple factor matrices into a single weighted composite score (higher = more preferred).

    Each item in ``factor_matrices`` is ``(matrix, is_sort_asc, weight)``:
    - Matches Quantclass ``factor_list = [(factor_name, is_sort_asc, param, weight), ...]`` convention:
      - When ``is_sort_asc=True``, *smaller* factor values rank higher (score closer to 1.0).
      - When ``is_sort_asc=False``, *larger* factor values rank higher (score closer to 1.0).
    - Masking by ``eligible_mask`` happens BEFORE cross-sectional ranking so pre-filtered coins
      never distort the percentile ranks of qualifying coins.
    """
    if not factor_matrices:
        return pd.DataFrame(index=eligible_mask.index, columns=eligible_mask.columns, dtype=float)

    total_weight = sum(abs(float(w)) for _, _, w in factor_matrices) or 1.0
    composite: Optional[pd.DataFrame] = None
    valid_weight_sum: Optional[pd.DataFrame] = None

    for mat, is_sort_asc, weight in factor_matrices:
        w = float(weight)
        aligned = mat.reindex(index=eligible_mask.index, columns=eligible_mask.columns)
        aligned = aligned.where(eligible_mask)
        # Higher percentile score = more preferred for the top of the sort order:
        # If is_sort_asc=True (we want smallest values first), rank descending so smallest -> highest pct (1.0).
        # If is_sort_asc=False (we want largest values first), rank ascending so largest -> highest pct (1.0).
        rank_score = aligned.rank(axis=1, pct=True, ascending=not bool(is_sort_asc))
        weighted = rank_score.fillna(0.0) * w
        has_val = rank_score.notna().astype(float) * abs(w)
        if composite is None:
            composite = weighted
            valid_weight_sum = has_val
        else:
            composite = composite + weighted
            valid_weight_sum = valid_weight_sum + has_val

    assert composite is not None and valid_weight_sum is not None
    # Require at least one valid factor value and mask ineligible entries to NaN
    score = composite / valid_weight_sum.replace(0.0, np.nan)
    score = score.where(eligible_mask)
    return score
