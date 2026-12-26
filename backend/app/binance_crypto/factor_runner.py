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
import json
import logging
import math
import re
import time
import urllib.request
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
    {
        "dir": FRAMEWORKS_ROOT / "strategy_94598_btc_surge" / "factors",
        "category": "strategy_94598",
        "category_label": "12_94598 BTC急涨小市值专属因子",
        "source_package": "strategy_94598_btc_surge",
        "is_cross": True,
        "needs_btc": True,
        "needs_eth": False,
        "default_param": [0.05, 72, 0.20],
    },
    {
        "dir": FRAMEWORKS_ROOT / "factor_94134_taker_buy" / "factors",
        "category": "factor_94134",
        "category_label": "11_94134 主动买入过滤因子",
        "source_package": "factor_94134_taker_buy",
        "is_cross": False,
        "needs_btc": False,
        "needs_eth": False,
        "default_param": 24,
    },
    {
        "dir": FRAMEWORKS_ROOT / "strategy_93514_token_unlock" / "factors",
        "category": "strategy_93514",
        "category_label": "07_93514 代币解锁与流通量事件因子",
        "source_package": "strategy_93514_token_unlock",
        "is_cross": False,
        "needs_btc": False,
        "needs_eth": False,
        "default_param": 1,
    },
]

_CUSTOM_DEFAULT_PARAMS: Dict[str, Any] = {
    "UpVolumeRatio": 300,
    "CorrBTC": 300,
    "BTCBias": 24,
    "HoursSinceSpotAndSwap": 1,
    "Volume": 24,
    "ClassicTwoRiskResidual": 24,
    "BtcRollingSmallCap": [0.05, 72, 0.20],
    "TakerBuyQuoteRatio": 24,
    "PctChangeMax": 24,
    "VolumeSum": 24,
    "本所现货标记": 1,
    "流通量增加事件": 0.01,
    "TokenUnlockEvent": [720, 0.001, 10.0],
    "BubbleWaterFixed": [168, -0.20, 0.04],
    "BubbleWaterDynamic": [168, -3.0],
    "RecentMaxBarGain": 3,
    "BtcCrashExtendHold": [24, -15.0, 24, True],
    "BtcExcessQuantileGate": [168, 144, 0.99, 0.0, 720],
    "QuoteVolumeMean": 168,
    "BtcSoloRallyEvent": [48, 0, 1.5, 1.0, 0.0, 72, 1, 720],
}

_CUSTOM_DESCRIPTIONS: Dict[str, str] = {
    "UpVolumeRatio": "上涨成交量占比：滚动 N 周期内上涨 K 线成交量 / 下跌 K 线成交量（琴月阴核心空头因子）",
    "CorrBTC": "与 BTC 涨跌幅滚动相关系数（琴月阴前置过滤器，pct:<0.1 筛选弱相关独立行情币种）",
    "BTCBias": "BTC 收盘价相对 N 周期均线乖离率（大盘择时后置过滤器，val:>0 判断强势环境）",
    "HoursSinceSpotAndSwap": "同时上线现货与永续合约至今的小时数（用于剔除单市场或新上线极短币种）",
    "Volume": "滚动 N 周期累计成交额 quote_volume（向东流空头选币因子）",
    "BtcRollingSmallCap": "BTC 滚动 24h 涨幅严格 > 5% 触发，触发后有效 72 小时（重复触发顺延），做多流通市值最小的 20% 币种（未触发窗口期空仓）",
    "TakerBuyQuoteRatio": "过去 N 小时主动买入成交额占比（taker_buy_quote_asset_volume ÷ quote_volume，论坛帖 94134 主动买盘过滤因子）",
    "PctChangeMax": "过去 N 根 K 线单根涨跌幅绝对值最大值（用于剔除插针或极端暴涨暴跌币种）",
    "VolumeSum": "过去 N 根 K 线累计成交额 quote_volume 总和（用于按流动性排名过滤冷门币）",
    "本所现货标记": "币安现货合约域标记：1=币安同时上线现货与永续合约，0=仅合约域（07_93514 原版因子）",
    "流通量增加事件": "流通量日环比增幅超过阈值（默认 1%）后触发 720H 事件窗口（07_93514 原版因子，接入 CoinGecko 流通量日度快照）",
    "TokenUnlockEvent": "公开代币解锁事件因子（DefiLlama 公开解锁日历）：参数 [窗口小时数, 最小解锁占比, 最大解锁占比]，解锁后窗口内输出 解锁量÷流通量，窗口外为 NaN",
    "BubbleWaterFixed": "气泡水固定回撤阈值因子（97067）：参数 [回看小时N, 回撤阈值(如-0.20), 触发币数占比上限(如0.04)]；超跌且市场触发占比<=上限时输出1，否则0（含空仓择时）",
    "BubbleWaterDynamic": "气泡水动态回撤 Z-Score 因子（97067）：参数 [回看小时N, 阈值(仅参考)]；输出 (单币当前回撤 - 全截面均值) / 全截面标准差，越小越超跌",
    "RecentMaxBarGain": "防 V 型反转熔断因子（97067 第10.5节）：过去 N 小时最大单根 K 线涨幅 (close-open)/open，配合 val:<=0.05 剔除近 3H 暴拉妖币",
    "BtcCrashExtendHold": "大饼暴跌入区续期持有因子（97340）：参数 [回看小时N, 跌幅百分比阈值(如-15), 持仓小时H, 是否续期True/False]；BTC 过去 N 小时跌幅超阈值触发持仓信号=1，期间再次触发自动顺延 H 小时",
    "BtcExcessQuantileGate": "大饼相对全市场超额因果分位门因子（90204）：参数 [回看小时N, 延续小时H, 扩张分位Q, 横盘缩波阈值(0=关闭,0.8=启用std5/std20<0.8), 最小预热小时W]；无未来函数 expanding quantile 触发全市场等权做多门控",
    "QuoteVolumeMean": "过去 N 小时滚动平均成交额（quote_volume.rolling(N).mean()，用于 89921 流动性前 50% 山寨筛选）",
    "BtcSoloRallyEvent": "大饼先拉山寨后补截面事件因子（89921）：参数 [L拉升窗, F横盘窗, ZB大饼Z门槛, ZS相对强度Z门槛, ZF横盘带宽, HOLD持有小时, SIDE(1=山寨/-1=BTC), VOL_WIN波动率窗]；首小时=2、持仓期=1、其余=0",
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
_OTHER_MARKET_LISTING_TIMES_CACHE: Optional[Dict[str, pd.Timestamp]] = None
_OTHER_MARKET_CACHE_TS: float = 0.0
_OTHER_MARKET_CACHE_TTL_SECONDS: float = 6 * 3600.0


def _normalize_base_coin(val: str) -> str:
    s = str(val or "").strip().upper().replace("/", "-").replace("_", "-")
    base = s.split("-")[0]
    if base.endswith("USDT") and len(base) > 4:
        base = base[:-4]
    return base


def _load_other_market_listing_times(force_refresh: bool = False) -> Dict[str, pd.Timestamp]:
    """Load each coin's latest external-market listing timestamp (naive UTC).

    Merges untouched 06_75107 historical CSVs (``okx_spot_listing.csv`` + ``listings_all.csv``)
    with live external-exchange listings (OKX SPOT/SWAP + Gate SPOT/FUTURES + optional Binance FAPI)
    so ``OtherMarketNewCoin`` stays continuously fresh beyond the static CSV cutoff.
    """
    global _OTHER_MARKET_LISTING_TIMES_CACHE, _OTHER_MARKET_CACHE_TS
    now = time.time()
    if (
        not force_refresh
        and _OTHER_MARKET_LISTING_TIMES_CACHE is not None
        and (now - _OTHER_MARKET_CACHE_TS) < _OTHER_MARKET_CACHE_TTL_SECONDS
    ):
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

    # 3. Live external-exchange listing feed (OKX + Gate + optional Binance FAPI, 6h disk cache)
    try:
        from .token_unlock_data import fetch_live_other_market_listings
        live_map = fetch_live_other_market_listings(force_refresh=force_refresh)
        for base_raw, ts_sec in live_map.items():
            base = _normalize_base_coin(base_raw)
            if not base or not ts_sec:
                continue
            ts = pd.to_datetime(float(ts_sec), unit="s", utc=True).tz_localize(None)
            prev = times.get(base)
            if prev is None or ts > prev:
                times[base] = ts
    except Exception:
        pass

    _OTHER_MARKET_LISTING_TIMES_CACHE = times
    _OTHER_MARKET_CACHE_TS = now
    return times


def _load_other_market_bases() -> set[str]:
    return set(_load_other_market_listing_times().keys())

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
    registry["TokenUnlockEvent"] = FactorSpec(
        name="TokenUnlockEvent",
        file_path=FRAMEWORKS_ROOT / "strategy_93514_token_unlock" / "config.py",
        category="strategy_93514",
        category_label="07_93514 代币解锁与流通量事件因子",
        source_package="strategy_93514_token_unlock",
        is_cross=False,
        needs_btc=False,
        needs_eth=False,
        default_param=[720, 0.001, 10.0],
        description=_CUSTOM_DESCRIPTIONS["TokenUnlockEvent"],
    )
    registry["TakerBuyRatio"] = FactorSpec(
        name="TakerBuyRatio",
        file_path=Path(__file__),
        category="microstructure",
        category_label="微观资金流与防轧空因子",
        source_package="builtin_microstructure",
        is_cross=False,
        needs_btc=False,
        needs_eth=False,
        default_param=24,
        description="主动买入成交占比滚动均值（优先使用 K 线 taker_buy_volume / volume，缺失时回退 CLV 代理；可用于做空防轧空过滤）",
    )
    registry["BubbleWaterFixed"] = FactorSpec(
        name="BubbleWaterFixed",
        file_path=Path(__file__),
        category="strategy_97067",
        category_label="97067 气泡水顺势空头因子",
        source_package="strategy_97067_bubble_water",
        is_cross=True,
        needs_btc=False,
        needs_eth=False,
        default_param=[168, -0.20, 0.04],
        description=_CUSTOM_DESCRIPTIONS["BubbleWaterFixed"],
    )
    registry["BubbleWaterDynamic"] = FactorSpec(
        name="BubbleWaterDynamic",
        file_path=Path(__file__),
        category="strategy_97067",
        category_label="97067 气泡水顺势空头因子",
        source_package="strategy_97067_bubble_water",
        is_cross=True,
        needs_btc=False,
        needs_eth=False,
        default_param=[168, -3.0],
        description=_CUSTOM_DESCRIPTIONS["BubbleWaterDynamic"],
    )
    registry["RecentMaxBarGain"] = FactorSpec(
        name="RecentMaxBarGain",
        file_path=Path(__file__),
        category="strategy_97067",
        category_label="97067 气泡水顺势空头因子",
        source_package="strategy_97067_bubble_water",
        is_cross=False,
        needs_btc=False,
        needs_eth=False,
        default_param=3,
        description=_CUSTOM_DESCRIPTIONS["RecentMaxBarGain"],
    )
    registry["BtcCrashExtendHold"] = FactorSpec(
        name="BtcCrashExtendHold",
        file_path=Path(__file__),
        category="strategy_97340",
        category_label="97340 大饼暴跌抄底四龙事件因子",
        source_package="strategy_97340_btc_crash_dip",
        is_cross=True,
        needs_btc=True,
        needs_eth=False,
        default_param=[24, -15.0, 24, True],
        description=_CUSTOM_DESCRIPTIONS["BtcCrashExtendHold"],
    )
    registry["BtcExcessQuantileGate"] = FactorSpec(
        name="BtcExcessQuantileGate",
        file_path=Path(__file__),
        category="strategy_90204",
        category_label="90204 大饼先涨全市场跟进事件因子",
        source_package="strategy_90204_btc_lead_follow",
        is_cross=True,
        needs_btc=True,
        needs_eth=False,
        default_param=[168, 144, 0.99, 0.0, 720],
        description=_CUSTOM_DESCRIPTIONS["BtcExcessQuantileGate"],
    )
    registry["QuoteVolumeMean"] = FactorSpec(
        name="QuoteVolumeMean",
        file_path=Path(__file__),
        category="strategy_89921",
        category_label="89921 大饼先拉山寨后补事件因子",
        source_package="strategy_89921_btc_solo_rally",
        is_cross=False,
        needs_btc=False,
        needs_eth=False,
        default_param=168,
        description=_CUSTOM_DESCRIPTIONS["QuoteVolumeMean"],
    )
    registry["BtcSoloRallyEvent"] = FactorSpec(
        name="BtcSoloRallyEvent",
        file_path=Path(__file__),
        category="strategy_89921",
        category_label="89921 大饼先拉山寨后补事件因子",
        source_package="strategy_89921_btc_solo_rally",
        is_cross=True,
        needs_btc=True,
        needs_eth=False,
        default_param=[48, 0, 1.5, 1.0, 0.0, 72, 1, 720],
        description=_CUSTOM_DESCRIPTIONS["BtcSoloRallyEvent"],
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
    if isinstance(param, (list, tuple)):
        return list(param)
    if isinstance(param, (int, float)):
        return int(param) if float(param).is_integer() else float(param)
    if isinstance(param, str):
        s = param.strip()
        if (s.startswith("(") and s.endswith(")")) or (s.startswith("[") and s.endswith("]")):
            try:
                parsed = ast.literal_eval(s)
                if isinstance(parsed, (list, tuple)):
                    return list(parsed)
            except Exception:
                pass
        if "," in s:
            parts = [x.strip() for x in s.split(",") if x.strip()]
            out_parts = []
            ok = True
            for part in parts:
                try:
                    fv = float(part)
                    out_parts.append(int(fv) if fv.is_integer() else fv)
                except ValueError:
                    ok = False
                    break
            if ok and out_parts:
                return out_parts
        try:
            v = float(s)
            return int(v) if v.is_integer() else v
        except ValueError:
            return s
    return param


_STABLE_BASE_COINS = {
    "BKRW", "USDC", "USDP", "TUSD", "BUSD", "FDUSD", "DAI", "EUR", "GBP",
    "USBP", "SUSD", "PAXG", "AEUR", "EURI", "USDE", "KGST", "BFUSD", "XUSD",
    "RLUSD", "U", "USD1", "USDS", "USDT",
}
_MCAP_CACHE_PATH = Path(__file__).resolve().parents[2] / "data_cache" / "crypto" / "coingecko_mcap_cache.json"
_MCAP_MEM_CACHE: Tuple[float, Dict[str, float]] = (0.0, {})
_MCAP_TTL_SECONDS = 6 * 3600


def _parse_btc_rolling_param(param: Any) -> Tuple[float, int, float]:
    coerced = _coerce_param(param, [0.05, 72, 0.20])
    if not isinstance(coerced, (list, tuple)) or len(coerced) != 3:
        return 0.05, 72, 0.20
    try:
        threshold = float(coerced[0])
        hold = max(1, int(round(float(coerced[1]))))
        fraction = float(coerced[2])
        if not np.isfinite(threshold) or not (0.0 < fraction <= 1.0):
            return 0.05, 72, 0.20
        return threshold, hold, fraction
    except Exception:
        return 0.05, 72, 0.20


def _fetch_circulating_market_caps() -> Dict[str, float]:
    """Fetch CoinGecko top-500 circulating market caps (cached 6h on disk & memory)."""
    global _MCAP_MEM_CACHE
    now = time.time()
    ts_mem, data_mem = _MCAP_MEM_CACHE
    if data_mem and (now - ts_mem) < _MCAP_TTL_SECONDS:
        return data_mem

    if _MCAP_CACHE_PATH.exists():
        try:
            cached = json.loads(_MCAP_CACHE_PATH.read_text(encoding="utf-8"))
            c_ts = float(cached.get("fetched_at") or 0.0)
            c_map = {str(k).upper(): float(v) for k, v in (cached.get("caps") or {}).items() if float(v) > 0}
            if c_map and (now - c_ts) < _MCAP_TTL_SECONDS:
                _MCAP_MEM_CACHE = (c_ts, c_map)
                return c_map
        except Exception:
            pass

    caps: Dict[str, float] = {}
    ua = "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
    for page in (1, 2):
        url = (
            "https://api.coingecko.com/api/v3/coins/markets"
            f"?vs_currency=usd&order=market_cap_desc&per_page=250&page={page}&sparkline=false"
        )
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua})
            with urllib.request.urlopen(req, timeout=8) as resp:
                rows = json.loads(resp.read().decode("utf-8"))
            if isinstance(rows, list):
                for row in rows:
                    sym = str(row.get("symbol") or "").strip().upper()
                    mc = row.get("market_cap")
                    if sym and mc is not None:
                        try:
                            mcv = float(mc)
                            if mcv > 0 and sym not in caps:
                                caps[sym] = mcv
                        except Exception:
                            pass
        except Exception as exc:
            logger.debug("CoinGecko mcap page %s fetch failed: %s", page, exc)
            break

    if caps:
        try:
            _MCAP_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            _MCAP_CACHE_PATH.write_text(
                json.dumps({"fetched_at": now, "caps": caps}, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass
        _MCAP_MEM_CACHE = (now, caps)
        return caps

    # Stale disk cache fallback
    if _MCAP_CACHE_PATH.exists():
        try:
            cached = json.loads(_MCAP_CACHE_PATH.read_text(encoding="utf-8"))
            c_map = {str(k).upper(): float(v) for k, v in (cached.get("caps") or {}).items() if float(v) > 0}
            if c_map:
                _MCAP_MEM_CACHE = (now - _MCAP_TTL_SECONDS + 300, c_map)
                return c_map
        except Exception:
            pass

    return {}


def _lookup_mcap(base_coin: str, mcap_map: Dict[str, float]) -> float:
    b = base_coin.upper()
    if b in mcap_map:
        return mcap_map[b]
    for prefix in ("1000000", "100000", "10000", "1000", "1M"):
        if b.startswith(prefix) and len(b) > len(prefix):
            stripped = b[len(prefix):]
            if stripped in mcap_map:
                return mcap_map[stripped]
    if b == "GRAM" and "TON" in mcap_map:
        return mcap_map["TON"]
    return float("nan")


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
    if factor_name in ("BubbleWaterFixed", "BubbleWaterDynamic", "RecentMaxBarGain"):
        idx_parts = []
        for sym in symbols:
            df_s = panel.get(sym)
            if df_s is not None and not df_s.empty:
                idx_parts.append(pd.DatetimeIndex(df_s["candle_begin_time"]))
        if not idx_parts:
            return pd.DataFrame(columns=symbols), {
                "name": factor_name,
                "param": param,
                "category": "strategy_97067",
                "is_cross": factor_name != "RecentMaxBarGain",
                "valid_ratio_pct": 0.0,
            }
        all_idx = idx_parts[0]
        for part in idx_parts[1:]:
            all_idx = all_idx.union(part)
        all_idx = all_idx.sort_values().unique()

        bar_hours = 1.0
        if len(all_idx) >= 2:
            diffs_h = np.diff(all_idx.asi8) / 3_600_000_000_000.0
            pos_diffs = diffs_h[diffs_h > 0]
            if len(pos_diffs) > 0:
                med_h = float(np.median(pos_diffs))
                if med_h >= 20.0:
                    bar_hours = 24.0
                elif med_h >= 3.5:
                    bar_hours = 4.0

        if factor_name == "RecentMaxBarGain":
            win_h = int(param) if isinstance(param, (int, float)) else 3
            win_bars = max(1, int(round(win_h / bar_hours)))
            out_cols: Dict[str, pd.Series] = {}
            for sym in symbols:
                df_s = panel.get(sym)
                if df_s is None or df_s.empty:
                    out_cols[sym] = pd.Series(np.nan, index=all_idx)
                    continue
                dedup = df_s.drop_duplicates("candle_begin_time", keep="last").set_index("candle_begin_time")
                op = pd.to_numeric(dedup["open"], errors="coerce").reindex(all_idx)
                cl = pd.to_numeric(dedup["close"], errors="coerce").reindex(all_idx)
                bar_gain = (cl - op) / op.replace(0.0, np.nan)
                out_cols[sym] = bar_gain.rolling(win_bars, min_periods=1).max()
            mat = pd.DataFrame(out_cols, index=all_idx)
            valid_ratio = float(mat.notna().sum().sum()) / max(1, mat.size) * 100.0
            return mat, {
                "name": "RecentMaxBarGain",
                "param": win_h,
                "category": "strategy_97067",
                "is_cross": False,
                "valid_ratio_pct": round(valid_ratio, 2),
            }

        # BubbleWaterFixed / BubbleWaterDynamic: hourly avg_price drawdown
        if factor_name == "BubbleWaterFixed":
            if isinstance(param, (list, tuple)) and len(param) >= 3:
                lookback_h, dd_thresh, max_ratio = float(param[0]), float(param[1]), float(param[2])
            elif isinstance(param, (list, tuple)) and len(param) == 2:
                lookback_h, dd_thresh, max_ratio = float(param[0]), float(param[1]), 0.04
            else:
                lookback_h, dd_thresh, max_ratio = 168.0, -0.20, 0.04
            if dd_thresh > 0:
                dd_thresh = -dd_thresh
        else:
            if isinstance(param, (list, tuple)) and len(param) >= 1:
                lookback_h = float(param[0])
            elif isinstance(param, (int, float)):
                lookback_h = float(param)
            else:
                lookback_h = 168.0

        lookback_bars = max(2, int(round(lookback_h / bar_hours)))
        dd_cols: Dict[str, pd.Series] = {}
        for sym in symbols:
            df_s = panel.get(sym)
            if df_s is None or df_s.empty:
                dd_cols[sym] = pd.Series(np.nan, index=all_idx)
                continue
            dedup = df_s.drop_duplicates("candle_begin_time", keep="last").set_index("candle_begin_time")
            cl = pd.to_numeric(dedup["close"], errors="coerce").reindex(all_idx)
            vol = pd.to_numeric(dedup["volume"], errors="coerce").reindex(all_idx) if "volume" in dedup.columns else None
            qvol = pd.to_numeric(dedup["quote_volume"], errors="coerce").reindex(all_idx) if "quote_volume" in dedup.columns else None
            if vol is not None and qvol is not None:
                vwap = qvol / vol.replace(0.0, np.nan)
                avg_px = vwap.where(np.isfinite(vwap) & (vwap > 0), cl)
            else:
                avg_px = cl
            roll_max = avg_px.rolling(lookback_bars, min_periods=max(2, min(12, lookback_bars))).max()
            dd_cols[sym] = avg_px / roll_max.replace(0.0, np.nan) - 1.0

        dd_df = pd.DataFrame(dd_cols, index=all_idx)

        if factor_name == "BubbleWaterFixed":
            valid_mask = dd_df.notna()
            hit_mask = dd_df <= dd_thresh
            n_valid = valid_mask.sum(axis=1).replace(0, np.nan)
            hit_ratio = hit_mask.sum(axis=1) / n_valid
            allow_open = hit_ratio <= max_ratio
            sig = (hit_mask.mul(allow_open, axis=0)).astype(float)
            sig = sig.where(valid_mask, np.nan)
            valid_ratio = float(sig.notna().sum().sum()) / max(1, sig.size) * 100.0
            return sig, {
                "name": "BubbleWaterFixed",
                "param": [int(lookback_h), dd_thresh, max_ratio],
                "category": "strategy_97067",
                "is_cross": True,
                "valid_ratio_pct": round(valid_ratio, 2),
            }
        else:
            row_mean = dd_df.mean(axis=1)
            row_std = dd_df.std(axis=1, ddof=1).replace(0.0, np.nan)
            z_df = dd_df.sub(row_mean, axis=0).div(row_std, axis=0)
            valid_ratio = float(z_df.notna().sum().sum()) / max(1, z_df.size) * 100.0
            return z_df, {
                "name": "BubbleWaterDynamic",
                "param": param if param is not None else [int(lookback_h), -3.0],
                "category": "strategy_97067",
                "is_cross": True,
                "valid_ratio_pct": round(valid_ratio, 2),
            }

    if factor_name == "BtcCrashExtendHold":
        # Parse [lookback_h, drop_pct_thresh, hold_hours, renew_on_retrigger]
        lookback_h, drop_pct, hold_h, renew = 24.0, -15.0, 24.0, True
        if isinstance(param, (list, tuple)):
            if len(param) >= 1:
                lookback_h = float(param[0])
            if len(param) >= 2:
                drop_pct = -abs(float(param[1]))
            if len(param) >= 3:
                hold_h = float(param[2])
            if len(param) >= 4:
                renew = bool(param[3])
        elif isinstance(param, (int, float)):
            drop_pct = -abs(float(param))

        idx_parts = []
        for sym in symbols:
            df_s = panel.get(sym)
            if df_s is not None and not df_s.empty:
                idx_parts.append(pd.DatetimeIndex(df_s["candle_begin_time"]))
        btc_df = panel.get("BTC-USDT")
        if btc_df is not None and not btc_df.empty:
            idx_parts.append(pd.DatetimeIndex(btc_df["candle_begin_time"]))
        if not idx_parts:
            return pd.DataFrame(columns=symbols), {
                "name": "BtcCrashExtendHold",
                "param": [int(lookback_h), drop_pct, int(hold_h), renew],
                "category": "strategy_97340",
                "is_cross": True,
                "needs_btc": True,
                "valid_ratio_pct": 0.0,
            }
        all_idx = idx_parts[0]
        for part in idx_parts[1:]:
            all_idx = all_idx.union(part)
        all_idx = all_idx.sort_values().unique()

        bar_hours = 1.0
        if len(all_idx) >= 2:
            diffs_h = np.diff(all_idx.asi8) / 3_600_000_000_000.0
            pos_diffs = diffs_h[diffs_h > 0]
            if len(pos_diffs) > 0:
                med_h = float(np.median(pos_diffs))
                if med_h >= 20.0:
                    bar_hours = 24.0
                elif med_h >= 3.5:
                    bar_hours = 4.0

        lb_bars = max(1, int(round(lookback_h / bar_hours)))
        hold_bars = max(1, int(round(hold_h / bar_hours)))
        thresh_ratio = drop_pct / 100.0  # e.g. -15.0 -> -0.15

        n_t = len(all_idx)
        gate = np.zeros(n_t, dtype=float)
        if btc_df is not None and not btc_df.empty:
            btc_close = (
                btc_df.drop_duplicates("candle_begin_time", keep="last")
                .set_index("candle_begin_time")["close"]
                .astype(float)
                .reindex(all_idx)
            )
            btc_ret = (btc_close / btc_close.shift(lb_bars) - 1.0).to_numpy(float)
            hit = np.isfinite(btc_ret) & (btc_ret <= thresh_ratio)
            if renew:
                # 2.3 入区续期持有：每次触发重置倒计时为 hold_bars
                ix = np.arange(n_t, dtype=np.int64)
                latest = np.maximum.accumulate(np.where(hit, ix, -10**12))
                gate = ((ix - latest) < hold_bars).astype(float)
            else:
                # 2.2 首次触发定时持有：持有期间忽略再次触发
                rem = 0
                for k in range(n_t):
                    if rem > 0:
                        gate[k] = 1.0
                        rem -= 1
                    elif hit[k]:
                        gate[k] = 1.0
                        rem = hold_bars - 1

        mat = pd.DataFrame({sym: gate for sym in symbols}, index=all_idx)
        return mat, {
            "name": "BtcCrashExtendHold",
            "param": [int(lookback_h), drop_pct, int(hold_h), renew],
            "category": "strategy_97340",
            "is_cross": True,
            "needs_btc": True,
            "active_bars": int(gate.sum()),
            "valid_ratio_pct": 100.0,
        }

    if factor_name == "QuoteVolumeMean":
        win_h = int(param) if isinstance(param, (int, float)) else 168
        idx_parts = [pd.DatetimeIndex(panel[s]["candle_begin_time"]) for s in symbols if s in panel and not panel[s].empty]
        if not idx_parts:
            return pd.DataFrame(columns=symbols), {
                "name": "QuoteVolumeMean",
                "param": win_h,
                "category": "strategy_89921",
                "is_cross": False,
                "valid_ratio_pct": 0.0,
            }
        all_idx = idx_parts[0]
        for part in idx_parts[1:]:
            all_idx = all_idx.union(part)
        all_idx = all_idx.sort_values().unique()
        bar_hours = 1.0
        if len(all_idx) >= 2:
            diffs_h = np.diff(all_idx.asi8) / 3_600_000_000_000.0
            pos_diffs = diffs_h[diffs_h > 0]
            if len(pos_diffs) > 0:
                med_h = float(np.median(pos_diffs))
                if med_h >= 20.0:
                    bar_hours = 24.0
                elif med_h >= 3.5:
                    bar_hours = 4.0
        win_bars = max(1, int(round(float(win_h) / bar_hours)))
        out_cols: Dict[str, pd.Series] = {}
        for sym in symbols:
            df_s = panel.get(sym)
            if df_s is None or df_s.empty:
                out_cols[sym] = pd.Series(np.nan, index=all_idx)
                continue
            dedup = df_s.drop_duplicates("candle_begin_time", keep="last").set_index("candle_begin_time")
            qv = pd.to_numeric(dedup["quote_volume"], errors="coerce").reindex(all_idx) if "quote_volume" in dedup.columns else (
                pd.to_numeric(dedup["close"], errors="coerce").reindex(all_idx) * pd.to_numeric(dedup["volume"], errors="coerce").reindex(all_idx)
            )
            out_cols[sym] = qv.rolling(win_bars, min_periods=max(1, min(12, win_bars))).mean()
        mat = pd.DataFrame(out_cols, index=all_idx)
        valid_ratio = float(mat.notna().sum().sum()) / max(1, mat.size) * 100.0
        return mat, {
            "name": "QuoteVolumeMean",
            "param": win_h,
            "category": "strategy_89921",
            "is_cross": False,
            "valid_ratio_pct": round(valid_ratio, 2),
        }

    if factor_name == "BtcSoloRallyEvent":
        # Parse [L, F, ZB, ZS, ZF, HOLD, SIDE, VOL_WINDOW]
        L_h, F_h, ZB, ZS, ZF, HOLD_h, SIDE, VOL_h = 48.0, 0.0, 1.5, 1.0, 0.0, 72.0, 1, 720.0
        if isinstance(param, (list, tuple)):
            if len(param) >= 1:
                L_h = float(param[0])
            if len(param) >= 2:
                F_h = float(param[1])
            if len(param) >= 3:
                ZB = float(param[2])
            if len(param) >= 4:
                ZS = float(param[3])
            if len(param) >= 5:
                ZF = float(param[4])
            if len(param) >= 6:
                HOLD_h = float(param[5])
            if len(param) >= 7:
                SIDE = int(round(float(param[6])))
            if len(param) >= 8:
                VOL_h = float(param[7])

        idx_parts = []
        for sym in symbols:
            df_s = panel.get(sym)
            if df_s is not None and not df_s.empty:
                idx_parts.append(pd.DatetimeIndex(df_s["candle_begin_time"]))
        btc_df = panel.get("BTC-USDT")
        if btc_df is not None and not btc_df.empty:
            idx_parts.append(pd.DatetimeIndex(btc_df["candle_begin_time"]))
        if not idx_parts or btc_df is None or btc_df.empty:
            return pd.DataFrame(columns=symbols), {
                "name": "BtcSoloRallyEvent",
                "param": [int(L_h), int(F_h), ZB, ZS, ZF, int(HOLD_h), SIDE, int(VOL_h)],
                "category": "strategy_89921",
                "is_cross": True,
                "needs_btc": True,
                "active_bars": 0,
                "trigger_events": 0,
                "valid_ratio_pct": 0.0,
            }
        all_idx = idx_parts[0]
        for part in idx_parts[1:]:
            all_idx = all_idx.union(part)
        all_idx = all_idx.sort_values().unique()

        bar_hours = 1.0
        if len(all_idx) >= 2:
            diffs_h = np.diff(all_idx.asi8) / 3_600_000_000_000.0
            pos_diffs = diffs_h[diffs_h > 0]
            if len(pos_diffs) > 0:
                med_h = float(np.median(pos_diffs))
                if med_h >= 20.0:
                    bar_hours = 24.0
                elif med_h >= 3.5:
                    bar_hours = 4.0

        l_bars = max(1, int(round(L_h / bar_hours)))
        f_bars = max(0, int(round(F_h / bar_hours)))
        hold_bars = max(1, int(round(HOLD_h / bar_hours)))
        vol_bars = max(10, int(round(VOL_h / bar_hours)))
        liq_bars = max(1, int(round(168.0 / bar_hours)))

        btc_close = (
            btc_df.drop_duplicates("candle_begin_time", keep="last")
            .set_index("candle_begin_time")["close"]
            .astype(float)
            .reindex(all_idx)
        )

        # Build top-50% liquidity altcoin equal-weight index (strictly causal: liq.shift(1))
        alt_close_cols: Dict[str, pd.Series] = {}
        alt_qvm_cols: Dict[str, pd.Series] = {}
        for sym in symbols:
            if sym == "BTC-USDT":
                continue
            df_s = panel.get(sym)
            if df_s is None or df_s.empty:
                continue
            dedup = df_s.drop_duplicates("candle_begin_time", keep="last").set_index("candle_begin_time")
            cl = pd.to_numeric(dedup["close"], errors="coerce").reindex(all_idx)
            qv = pd.to_numeric(dedup["quote_volume"], errors="coerce").reindex(all_idx) if "quote_volume" in dedup.columns else (
                cl * pd.to_numeric(dedup["volume"], errors="coerce").reindex(all_idx)
            )
            alt_close_cols[sym] = cl
            alt_qvm_cols[sym] = qv.rolling(liq_bars, min_periods=max(1, min(12, liq_bars))).mean()

        if alt_close_cols:
            alt_close_df = pd.DataFrame(alt_close_cols, index=all_idx)
            alt_qvm_df = pd.DataFrame(alt_qvm_cols, index=all_idx)
            liq_mask = alt_qvm_df.rank(axis=1, ascending=False, pct=True) <= 0.5
            alt_ret = (alt_close_df / alt_close_df.shift(1).replace(0.0, np.nan) - 1.0).where(
                liq_mask.shift(1, fill_value=False)
            ).mean(axis=1)
        else:
            alt_ret = pd.Series(0.0, index=all_idx)
        alt_idx = (1.0 + alt_ret.fillna(0.0)).cumprod()

        # Volatility-standardized Z-score conditions (exact #89921 formula)
        btc_ret = btc_close.pct_change()
        min_vol_p = max(5, vol_bars // 2)
        sig_b = btc_ret.rolling(vol_bars, min_periods=min_vol_p).std().replace(0.0, np.nan)
        sig_rel = (btc_ret - alt_ret).rolling(vol_bars, min_periods=min_vol_p).std().replace(0.0, np.nan)

        btc_leg = btc_close.shift(f_bars) / btc_close.shift(f_bars + l_bars).replace(0.0, np.nan) - 1.0
        alt_leg = alt_idx.shift(f_bars) / alt_idx.shift(f_bars + l_bars).replace(0.0, np.nan) - 1.0

        z_btc = btc_leg / (sig_b.shift(f_bars) * np.sqrt(l_bars))
        z_rel = (btc_leg - alt_leg) / (sig_rel.shift(f_bars) * np.sqrt(l_bars))
        trigger = (z_btc >= ZB) & (z_rel >= ZS)
        if f_bars > 0:
            z_flat = (btc_close / btc_close.shift(f_bars).replace(0.0, np.nan) - 1.0).abs() / (sig_b * np.sqrt(f_bars))
            trigger = trigger & (z_flat <= ZF)

        trig_arr = trigger.fillna(False).to_numpy(bool)
        state = np.zeros(len(all_idx), dtype=float)
        last = -hold_bars
        trigger_events = 0
        for i in np.flatnonzero(trig_arr):
            if i - last >= hold_bars:
                state[i : i + hold_bars] = 1.0
                state[i] = 2.0
                last = int(i)
                trigger_events += 1

        zero_arr = np.zeros(len(all_idx), dtype=float)
        if SIDE == -1:
            mat = pd.DataFrame({sym: (state if sym == "BTC-USDT" else zero_arr) for sym in symbols}, index=all_idx)
        else:
            mat = pd.DataFrame({sym: (zero_arr if sym == "BTC-USDT" else state) for sym in symbols}, index=all_idx)

        return mat, {
            "name": "BtcSoloRallyEvent",
            "param": [int(L_h), int(F_h), ZB, ZS, ZF, int(HOLD_h), SIDE, int(VOL_h)],
            "category": "strategy_89921",
            "is_cross": True,
            "needs_btc": True,
            "active_bars": int((state >= 1.0).sum()),
            "trigger_events": int(trigger_events),
            "valid_ratio_pct": 100.0,
        }

    if factor_name == "BtcExcessQuantileGate":
        # Parse [lookback_h, hold_h, quantile, shrink_thr, min_warmup_h]
        lookback_h, hold_h, quantile, shrink_thr, min_warmup_h = 168.0, 144.0, 0.99, 0.0, 720.0
        if isinstance(param, (list, tuple)):
            if len(param) >= 1:
                lookback_h = float(param[0])
            if len(param) >= 2:
                hold_h = float(param[1])
            if len(param) >= 3:
                quantile = float(param[2])
            if len(param) >= 4:
                shrink_thr = float(param[3])
            if len(param) >= 5:
                min_warmup_h = float(param[4])
        elif isinstance(param, (int, float)):
            lookback_h = float(param)
        quantile = min(0.9999, max(0.5, quantile))

        idx_parts = []
        for sym in symbols:
            df_s = panel.get(sym)
            if df_s is not None and not df_s.empty:
                idx_parts.append(pd.DatetimeIndex(df_s["candle_begin_time"]))
        btc_df = panel.get("BTC-USDT")
        if btc_df is not None and not btc_df.empty:
            idx_parts.append(pd.DatetimeIndex(btc_df["candle_begin_time"]))
        if not idx_parts or btc_df is None or btc_df.empty:
            return pd.DataFrame(columns=symbols), {
                "name": "BtcExcessQuantileGate",
                "param": [int(lookback_h), int(hold_h), quantile, shrink_thr, int(min_warmup_h)],
                "category": "strategy_90204",
                "is_cross": True,
                "needs_btc": True,
                "active_bars": 0,
                "trigger_events": 0,
                "valid_ratio_pct": 0.0,
            }
        all_idx = idx_parts[0]
        for part in idx_parts[1:]:
            all_idx = all_idx.union(part)
        all_idx = all_idx.sort_values().unique()

        bar_hours = 1.0
        if len(all_idx) >= 2:
            diffs_h = np.diff(all_idx.asi8) / 3_600_000_000_000.0
            pos_diffs = diffs_h[diffs_h > 0]
            if len(pos_diffs) > 0:
                med_h = float(np.median(pos_diffs))
                if med_h >= 20.0:
                    bar_hours = 24.0
                elif med_h >= 3.5:
                    bar_hours = 4.0

        lb_bars = max(1, int(round(lookback_h / bar_hours)))
        hold_bars = max(1, int(round(hold_h / bar_hours)))
        warmup_bars = max(10, int(round(min_warmup_h / bar_hours)))

        # Equal-weight market return across all symbols in panel
        ret_cols: Dict[str, pd.Series] = {}
        for sym in symbols:
            df_s = panel.get(sym)
            if df_s is None or df_s.empty:
                continue
            cl = (
                df_s.drop_duplicates("candle_begin_time", keep="last")
                .set_index("candle_begin_time")["close"]
                .astype(float)
                .reindex(all_idx)
            )
            ret_cols[sym] = cl / cl.shift(lb_bars).replace(0.0, np.nan) - 1.0

        btc_close = (
            btc_df.drop_duplicates("candle_begin_time", keep="last")
            .set_index("candle_begin_time")["close"]
            .astype(float)
            .reindex(all_idx)
        )
        btc_ret = btc_close / btc_close.shift(lb_bars).replace(0.0, np.nan) - 1.0
        if ret_cols:
            mkt_ret = pd.DataFrame(ret_cols, index=all_idx).mean(axis=1)
        else:
            mkt_ret = btc_ret

        excess = (btc_ret - mkt_ret).sort_index()
        # Causal expanding quantile (zero lookahead)
        q_thr = excess.expanding(min_periods=warmup_bars).quantile(quantile)
        over = (excess > q_thr) & excess.notna() & q_thr.notna()

        n_t = len(all_idx)
        trigger_events = 0
        if shrink_thr > 0.0:
            btc_ret1 = btc_close.pct_change()
            w5 = max(2, int(round(5.0 / bar_hours)))
            w20 = max(4, int(round(20.0 / bar_hours)))
            std5 = btc_ret1.rolling(w5, min_periods=2).std()
            std20 = btc_ret1.rolling(w20, min_periods=4).std()
            shrink_ok = ((std20 > 0) & ((std5 / std20.replace(0.0, np.nan)) < shrink_thr)).fillna(False).to_numpy(bool)
            over_arr = over.fillna(False).to_numpy(bool)
            trig_arr = np.zeros(n_t, dtype=float)
            last_over_start = -10**9
            prev_over = False
            armed = False
            for k in range(n_t):
                if over_arr[k] and not prev_over:
                    if (k - last_over_start) >= hold_bars:
                        last_over_start = k
                        armed = True
                prev_over = bool(over_arr[k])
                if armed and shrink_ok[k]:
                    trig_arr[k] = 1.0
                    trigger_events += 1
                    armed = False
            gate = pd.Series(trig_arr, index=all_idx).rolling(hold_bars, min_periods=1).max().fillna(0.0).to_numpy(float)
        else:
            over_arr = over.fillna(False).to_numpy(bool)
            # Count deduplicated trigger events (cooldown = hold_bars)
            last_start = -10**9
            prev_o = False
            for k in range(n_t):
                if over_arr[k] and not prev_o and (k - last_start) >= hold_bars:
                    last_start = k
                    trigger_events += 1
                prev_o = bool(over_arr[k])
            gate = over.astype(float).rolling(hold_bars, min_periods=1).max().fillna(0.0).to_numpy(float)

        mat = pd.DataFrame({sym: gate for sym in symbols}, index=all_idx)
        return mat, {
            "name": "BtcExcessQuantileGate",
            "param": [int(lookback_h), int(hold_h), quantile, shrink_thr, int(min_warmup_h)],
            "category": "strategy_90204",
            "is_cross": True,
            "needs_btc": True,
            "active_bars": int(gate.sum()),
            "trigger_events": int(trigger_events),
            "valid_ratio_pct": 100.0,
        }

    if factor_name == "BtcRollingSmallCap":
        threshold, hold_hours, fraction = _parse_btc_rolling_param(param)
        # Collect unified sorted timestamp index across symbols + BTC
        idx_parts = []
        for sym in symbols:
            df_s = panel.get(sym)
            if df_s is not None and not df_s.empty:
                idx_parts.append(pd.DatetimeIndex(df_s["candle_begin_time"]))
        btc_df = panel.get("BTC-USDT")
        if btc_df is not None and not btc_df.empty:
            idx_parts.append(pd.DatetimeIndex(btc_df["candle_begin_time"]))
        if not idx_parts:
            return pd.DataFrame(columns=symbols), {
                "name": "BtcRollingSmallCap",
                "param": [threshold, hold_hours, fraction],
                "category": "strategy_94598",
                "is_cross": True,
                "needs_btc": True,
                "valid_ratio_pct": 0.0,
                "mcap_source": "none",
            }
        all_idx = idx_parts[0]
        for part in idx_parts[1:]:
            all_idx = all_idx.union(part)
        all_idx = all_idx.sort_values().unique()

        # Infer bar duration in hours (1h -> 1.0, 4h -> 4.0, 1d -> 24.0)
        bar_hours = 1.0
        if len(all_idx) >= 2:
            diffs_h = np.diff(all_idx.asi8) / 3_600_000_000_000.0
            pos_diffs = diffs_h[diffs_h > 0]
            if len(pos_diffs) > 0:
                med_h = float(np.median(pos_diffs))
                if med_h >= 20.0:
                    bar_hours = 24.0
                elif med_h >= 3.5:
                    bar_hours = 4.0
                else:
                    bar_hours = 1.0
        lookback_bars = max(1, int(round(24.0 / bar_hours)))
        hold_bars = max(1, int(round(float(hold_hours) / bar_hours)))

        # Compute BTC rolling 24h return & 72h rolling extension gate
        if btc_df is not None and not btc_df.empty:
            btc_close = (
                btc_df.drop_duplicates("candle_begin_time", keep="last")
                .set_index("candle_begin_time")["close"]
                .astype(float)
                .reindex(all_idx)
            )
            btc_ret_24h = btc_close / btc_close.shift(lookback_bars) - 1.0
            ret_arr = btc_ret_24h.to_numpy(float)
            hit = np.isfinite(ret_arr) & (ret_arr > threshold)
            ix = np.arange(len(hit), dtype=np.int64)
            latest = np.maximum.accumulate(np.where(hit, ix, -10**12))
            gate = (ix - latest) < hold_bars
        else:
            gate = np.zeros(len(all_idx), dtype=bool)

        # Build close/valid-bar matrix & market-cap matrix
        n_t = len(all_idx)
        n_s = len(symbols)
        has_bar = np.zeros((n_t, n_s), dtype=bool)
        cap_mat = np.full((n_t, n_s), np.nan, dtype=float)
        has_inline_mcap = False
        for j, sym in enumerate(symbols):
            df_s = panel.get(sym)
            if df_s is None or df_s.empty:
                continue
            dedup = df_s.drop_duplicates("candle_begin_time", keep="last").set_index("candle_begin_time")
            c_ser = pd.to_numeric(dedup["close"], errors="coerce").reindex(all_idx).to_numpy(float)
            valid_c = np.isfinite(c_ser) & (c_ser > 0)
            has_bar[:, j] = valid_c
            if "circulating_mcap" in dedup.columns:
                has_inline_mcap = True
                mc_ser = pd.to_numeric(dedup["circulating_mcap"], errors="coerce").reindex(all_idx).to_numpy(float)
                cap_mat[:, j] = np.where(valid_c & np.isfinite(mc_ser) & (mc_ser > 0), mc_ser, np.nan)

        mcap_source = "panel_circulating_mcap"
        if not has_inline_mcap:
            mcap_map = _fetch_circulating_market_caps()
            if mcap_map:
                mcap_source = "coingecko_circulating_mcap"
                for j, sym in enumerate(symbols):
                    base = _normalize_base_coin(sym)
                    if base in _STABLE_BASE_COINS:
                        continue
                    mc_val = _lookup_mcap(base, mcap_map)
                    if np.isfinite(mc_val) and mc_val > 0:
                        cap_mat[:, j] = np.where(has_bar[:, j], mc_val, np.nan)
            else:
                mcap_source = "quote_volume_fallback"
                for j, sym in enumerate(symbols):
                    base = _normalize_base_coin(sym)
                    if base in _STABLE_BASE_COINS:
                        continue
                    df_s = panel.get(sym)
                    if df_s is None or df_s.empty or "quote_volume" not in df_s.columns:
                        continue
                    dedup = df_s.drop_duplicates("candle_begin_time", keep="last").set_index("candle_begin_time")
                    qv = pd.to_numeric(dedup["quote_volume"], errors="coerce").reindex(all_idx).rolling(168, min_periods=1).mean().to_numpy(float)
                    cap_mat[:, j] = np.where(has_bar[:, j] & np.isfinite(qv) & (qv > 0), qv, np.nan)

        # Exclude stablecoins even if inline mcap was provided
        for j, sym in enumerate(symbols):
            if _normalize_base_coin(sym) in _STABLE_BASE_COINS:
                cap_mat[:, j] = np.nan

        out_mat = np.where(has_bar, 0.0, np.nan)
        for t in range(n_t):
            if not gate[t]:
                continue
            valid_idx = np.flatnonzero(has_bar[t] & np.isfinite(cap_mat[t]) & (cap_mat[t] > 0))
            count = len(valid_idx)
            if count == 0:
                continue
            bottom = int(math.floor(count * fraction + 1e-12))
            if bottom <= 0:
                continue
            order = valid_idx[np.argsort(-cap_mat[t, valid_idx], kind="stable")]
            rank_desc = np.zeros(n_s, dtype=np.int64)
            rank_desc[order] = np.arange(1, count + 1, dtype=np.int64)
            small_mask = (rank_desc > count - bottom) & (rank_desc > 0)
            out_mat[t, small_mask] = 1.0

        mat = pd.DataFrame(out_mat, index=all_idx, columns=symbols)
        total_cells = int(mat.size) if not mat.empty else 0
        valid_cells = int(mat.notna().sum().sum()) if not mat.empty else 0
        return mat, {
            "name": "BtcRollingSmallCap",
            "param": [threshold, hold_hours, fraction],
            "category": "strategy_94598",
            "is_cross": True,
            "needs_btc": True,
            "valid_ratio_pct": round(valid_cells / total_cells * 100.0, 2) if total_cells > 0 else 0.0,
            "mcap_source": mcap_source,
            "gate_active_bars": int(gate.sum()),
            "gate_total_bars": int(len(gate)),
            "latest_gate_active": bool(gate[-1]) if len(gate) > 0 else False,
        }

    if factor_name == "TokenUnlockEvent":
        from .token_unlock_data import fetch_token_unlock_events_for_symbols, normalize_base_symbol

        coerced = _coerce_param(param, [720, 0.001, 10.0])
        if isinstance(coerced, (list, tuple)) and len(coerced) >= 3:
            win_hours = max(1.0, float(coerced[0]))
            min_ratio = max(0.0, float(coerced[1]))
            max_ratio = max(min_ratio, float(coerced[2]))
        elif isinstance(coerced, (list, tuple)) and len(coerced) == 2:
            win_hours = max(1.0, float(coerced[0]))
            min_ratio = max(0.0, float(coerced[1]))
            max_ratio = 10.0
        elif isinstance(coerced, (int, float)):
            win_hours = max(1.0, float(coerced))
            min_ratio = 0.001
            max_ratio = 10.0
        else:
            win_hours, min_ratio, max_ratio = 720.0, 0.001, 10.0

        unlock_map, unlock_diag = fetch_token_unlock_events_for_symbols(symbols)
        series_map: Dict[str, pd.Series] = {}
        win_sec = win_hours * 3600.0
        for sym in symbols:
            df_s = panel.get(sym)
            if df_s is None or df_s.empty:
                continue
            idx = pd.DatetimeIndex(df_s["candle_begin_time"])
            idx_naive = idx.tz_convert("UTC").tz_localize(None) if idx.tz is not None else idx
            bar_ts = ((idx_naive - pd.Timestamp("1970-01-01")) // pd.Timedelta("1s")).to_numpy(dtype=np.int64)
            base = normalize_base_symbol(sym)
            evs = [
                e for e in unlock_map.get(base, [])
                if min_ratio <= float(e.get("unlock_ratio") or 0.0) <= max_ratio
            ]
            if not evs:
                series_map[sym] = pd.Series(np.nan, index=idx, dtype=float)
                continue
            ev_ts = np.array([int(e["timestamp"]) for e in evs], dtype=np.int64)
            ev_ratio = np.array([float(e["unlock_ratio"]) for e in evs], dtype=float)
            pos = np.searchsorted(ev_ts, bar_ts, side="right") - 1
            valid = pos >= 0
            vals = np.full(len(bar_ts), np.nan, dtype=float)
            if valid.any():
                dt_sec = bar_ts[valid] - ev_ts[pos[valid]]
                in_win = (dt_sec >= 0) & (dt_sec <= win_sec)
                matched_idx = np.flatnonzero(valid)[in_win]
                vals[matched_idx] = ev_ratio[pos[matched_idx]]
            series_map[sym] = pd.Series(vals, index=idx, dtype=float)

        mat = pd.DataFrame(series_map).sort_index() if series_map else pd.DataFrame(columns=symbols)
        total_cells = int(mat.size) if not mat.empty else 0
        valid_cells = int(mat.notna().sum().sum()) if not mat.empty else 0
        diag = {
            "name": "TokenUnlockEvent",
            "param": [win_hours, min_ratio, max_ratio],
            "category": "strategy_93514",
            "is_cross": False,
            "needs_btc": False,
            "valid_ratio_pct": round(valid_cells / total_cells * 100.0, 2) if total_cells > 0 else 0.0,
            **unlock_diag,
        }
        return mat, diag

    if factor_name == "TakerBuyRatio":
        win = max(1, int(_coerce_param(param, 24)))
        series_map: Dict[str, pd.Series] = {}
        direct_taker_syms = 0
        proxy_syms = 0
        for sym in symbols:
            df = panel.get(sym)
            if df is None or df.empty:
                continue
            idx = pd.DatetimeIndex(df["candle_begin_time"])
            ratio: Optional[pd.Series] = None
            if "taker_buy_base_asset_volume" in df.columns and "volume" in df.columns:
                tb = pd.to_numeric(df["taker_buy_base_asset_volume"], errors="coerce")
                vol = pd.to_numeric(df["volume"], errors="coerce").replace(0, np.nan)
                if tb.notna().any():
                    ratio = (tb / vol).clip(0.0, 1.0)
                    direct_taker_syms += 1
            if ratio is None and "taker_buy_quote_asset_volume" in df.columns and "quote_volume" in df.columns:
                tbq = pd.to_numeric(df["taker_buy_quote_asset_volume"], errors="coerce")
                qv = pd.to_numeric(df["quote_volume"], errors="coerce").replace(0, np.nan)
                if tbq.notna().any():
                    ratio = (tbq / qv).clip(0.0, 1.0)
                    direct_taker_syms += 1
            if ratio is None:
                # Honest CLV proxy when venue omits taker-buy columns: (close - low) / (high - low)
                hi = pd.to_numeric(df["high"], errors="coerce")
                lo = pd.to_numeric(df["low"], errors="coerce")
                cl = pd.to_numeric(df["close"], errors="coerce")
                rng = (hi - lo).replace(0, np.nan)
                ratio = ((cl - lo) / rng).clip(0.0, 1.0).fillna(0.5)
                proxy_syms += 1
            rolled = pd.Series(ratio.to_numpy(dtype=float), index=idx).rolling(win, min_periods=max(1, win // 3)).mean()
            series_map[sym] = rolled
        mat = pd.DataFrame(series_map).sort_index() if series_map else pd.DataFrame(columns=symbols)
        total_cells = int(mat.size) if not mat.empty else 0
        valid_cells = int(mat.notna().sum().sum()) if not mat.empty else 0
        return mat, {
            "name": "TakerBuyRatio",
            "param": win,
            "category": "microstructure",
            "is_cross": False,
            "needs_btc": False,
            "valid_ratio_pct": round(valid_cells / total_cells * 100.0, 2) if total_cells > 0 else 0.0,
            "direct_taker_symbols": direct_taker_syms,
            "clv_proxy_symbols": proxy_syms,
        }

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
            "live_listing_coins_count": len(listing_times),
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
        spot_bases_93514 = None
        if factor_name == "本所现货标记":
            from .token_unlock_data import fetch_binance_spot_bases, normalize_base_symbol as _norm_base_93514
            spot_bases_93514 = fetch_binance_spot_bases()
        if factor_name == "流通量增加事件":
            from .token_unlock_data import fetch_coingecko_supply_map, load_supply_history_series, normalize_base_symbol as _norm_base_93514
            fetch_coingecko_supply_map()

        series_map: Dict[str, pd.Series] = {}
        for sym in symbols:
            df = panel.get(sym)
            if df is None or df.empty:
                continue
            work = df.copy().reset_index(drop=True)
            if factor_name == "本所现货标记" and "symbol_spot" not in work.columns and spot_bases_93514 is not None:
                base_c = _norm_base_93514(sym)
                work["symbol_spot"] = sym if base_c in spot_bases_93514 else ""
            if factor_name == "流通量增加事件" and "circulating_supply" not in work.columns:
                hist_s = load_supply_history_series(sym)
                if not hist_s.empty:
                    t_ser = pd.to_datetime(work["candle_begin_time"], errors="coerce")
                    if getattr(t_ser.dt, "tz", None) is not None:
                        t_ser = t_ser.dt.tz_convert("UTC").dt.tz_localize(None)
                    merged_s = pd.merge_asof(
                        pd.DataFrame({"t": t_ser}).sort_values("t"),
                        hist_s.rename("circulating_supply").rename_axis("t").reset_index().sort_values("t"),
                        on="t",
                        direction="backward",
                    )
                    work["circulating_supply"] = merged_s["circulating_supply"].to_numpy()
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
