"""Quantclass Multi-Factor Binance Cryptocurrency Backtest Engine (Spot & USDT-M Futures).

Implements the complete 沧浪亭 multi-factor selection + pre/post filter + multi-offset
rebalancing + long/short/pure-short execution loop on live/cached Binance kline data.

Key features:
- Multi-factor weighted composite scoring (``factor_list``) across all 82 registered factors
- Pre-filters (``filter_list``) applied before ranking and post-filters (``filter_list_post``)
  applied to market/coin eligibility (e.g. ``BTCBias(24, val:>0)``)
- Multi-offset portfolio averaging (``offset_count``), replicating Quantclass ``offset_list``
- Supports ``long_only``, ``short_only`` (pure-short like 08_82694 & 06_75107), and ``long_short``
- Optional equity-curve moving-average timing (``rebalance_timing_ma``)
- Zero ``bfill()`` lookahead bias; full ``data_audit`` & ``factor_diagnostics`` returned
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from .kline_audit import audit_panel_continuity
from .factor_runner import (
    apply_filter_expr,
    compute_factor_matrix,
    compute_multi_factor_score,
    discover_all_factors,
)
from .market_data import DEFAULT_CRYPTO_UNIVERSE, fetch_crypto_ohlcv_bundle, fetch_funding_rate_series, normalize_crypto_symbol

CRYPTO_PRESETS: Dict[str, Dict[str, Any]] = {
    "crypto_82694_qinyueyin": {
        "id": "crypto_82694_qinyueyin",
        "name": "落单狗 2.0 · 琴月阴（1H 原版永续纯空）",
        "source_package": "short_strategy_82694",
        "description": (
            "严格对齐 08_82694 原版 config.py：1H 永续合约每小时整点计算，UpVolumeRatio(300/400/500/600H) 等权纯空，"
            "前置过滤 CorrBTC(300H, pct:<0.1) 与 HoursSinceSpotAndSwap(val:>0)，"
            "后置大盘择时 BTCBias(24H, val:>0)（BTC 低于 24H 均线时该偏移自动空仓），24H 持仓 / 24 偏移滚动 / 0.5x 杠杆 / 万6手续费。"
        ),
        "market_type": "swap",
        "interval": "1h",
        "direction": "short_only",
        "leverage": 0.5,
        "select_coin_num": 0.5,
        "hold_period_bars": 24,
        "offset_count": 24,
        "fee_rate": 0.0006,
        "symbols": DEFAULT_CRYPTO_UNIVERSE,
        "factor_list": [
            {"name": "UpVolumeRatio", "param": 300, "is_sort_asc": False, "weight": 1.0},
            {"name": "UpVolumeRatio", "param": 400, "is_sort_asc": False, "weight": 1.0},
            {"name": "UpVolumeRatio", "param": 500, "is_sort_asc": False, "weight": 1.0},
            {"name": "UpVolumeRatio", "param": 600, "is_sort_asc": False, "weight": 1.0},
        ],
        "filter_list": [
            {"name": "CorrBTC", "param": 300, "expr": "pct:<0.1", "ascending": True},
            {"name": "HoursSinceSpotAndSwap", "param": 1, "expr": "val:>0", "ascending": True},
        ],
        "filter_list_post": [
            {"name": "BTCBias", "param": 24, "expr": "val:>0", "ascending": True},
        ],
    },
    "crypto_75107_xiangdongliu": {
        "id": "crypto_75107_xiangdongliu",
        "name": "向东流 · 新币低成交额空头（1H 原版永续纯空）",
        "source_package": "short_strategy_75107",
        "description": (
            "严格对齐 06_75107 原版 config.py：1H 永续合约每小时整点计算，Volume(100H, 升序) 精选低成交额弱势标的，"
            "前置过滤外部上市表因子 OtherMarketNewCoin(val:>0 & val:<430)，"
            "8H 持仓 / 7 偏移滚动 / 0.5x 杠杆 / 万6手续费 / select_coin_num=999（命中 430H 内新币信号即全选，无信号则空仓观望）。"
        ),
        "market_type": "swap",
        "interval": "1h",
        "direction": "short_only",
        "leverage": 0.5,
        "select_coin_num": 999,
        "hold_period_bars": 8,
        "offset_count": 7,
        "fee_rate": 0.0006,
        "symbols": DEFAULT_CRYPTO_UNIVERSE,
        "factor_list": [
            {"name": "Volume", "param": 100, "is_sort_asc": True, "weight": 1.0},
        ],
        "filter_list": [
            {"name": "OtherMarketNewCoin", "param": 1, "expr": "val:>0", "ascending": True},
            {"name": "OtherMarketNewCoin", "param": 1, "expr": "val:<430", "ascending": True},
        ],
        "filter_list_post": [],
    },
    "crypto_94598_btc_surge": {
        "id": "crypto_94598_btc_surge",
        "name": "BTC急涨小市值 · 事件驱动（1H 原版永续纯多）",
        "source_package": "strategy_94598_btc_surge",
        "description": (
            "严格对齐 12_94598 原版 config.py：BTC 滚动 24h 涨幅严格 > 5% 时触发，"
            "触发后有效 72 小时（重复触发自动顺延），做多流通市值最小的 20% 币种（floor(N×0.20) 等权），"
            "未触发窗口期空仓持现金；1H 持仓 / 1 偏移 / 1.0x 杠杆 / 万6手续费 / select_coin_num=9999。"
        ),
        "market_type": "swap",
        "interval": "1h",
        "direction": "long_only",
        "leverage": 1.0,
        "select_coin_num": 9999,
        "hold_period_bars": 1,
        "offset_count": 1,
        "fee_rate": 0.0006,
        "symbols": DEFAULT_CRYPTO_UNIVERSE,
        "factor_list": [
            {"name": "BtcRollingSmallCap", "param": [0.05, 72, 0.20], "is_sort_asc": False, "weight": 1.0},
        ],
        "filter_list": [
            {"name": "BtcRollingSmallCap", "param": [0.05, 72, 0.20], "expr": "val:>0", "ascending": True},
        ],
        "filter_list_post": [],
    },
    "crypto_89921_btc_solo_rally_c1": {
        "id": "crypto_89921_btc_solo_rally_c1",
        "name": "89921 大饼先拉山寨后补 · C1 立即入场（48H Z值双门 · 流动性前50%山寨 · 持72H）",
        "source_package": "strategy_89921_btc_solo_rally",
        "description": (
            "复现论坛精华帖 89921（D.C）C1 立即入场版：每小时用 30 天波动率标准化计算两个 Z 值——"
            "条件 A（BTC 48H 涨幅 Z ≥ 1.5，排除跌市抗跌）与条件 B（BTC 减流动性前 50% 山寨指数 48H 相对强度 Z ≥ 1.0，排除普涨）；"
            "双门同时触发后立即等权做多流动性前 50% 山寨（QuoteVolumeMean 168H 降序，不含 BTC），固定持有 72H（持仓期不重复触发），1x 纯多 / 1H 单偏移 / 万6手续费。"
        ),
        "market_type": "swap",
        "interval": "1h",
        "direction": "long_only",
        "leverage": 1.0,
        "select_coin_num": 0.5,
        "hold_period_bars": 1,
        "offset_count": 1,
        "fee_rate": 0.0006,
        "symbols": DEFAULT_CRYPTO_UNIVERSE,
        "factor_list": [
            {"name": "QuoteVolumeMean", "param": 168, "is_sort_asc": False, "weight": 1.0},
        ],
        "filter_list": [
            {"name": "BtcSoloRallyEvent", "param": [48, 0, 1.5, 1.0, 0.0, 72, 1, 720], "expr": "val:>=1", "ascending": False},
        ],
        "filter_list_post": [],
    },
    "crypto_89921_btc_solo_rally_c4": {
        "id": "crypto_89921_btc_solo_rally_c4",
        "name": "89921 大饼先拉山寨后补 · C4 等12H横盘确认（F=12 · ZF=0.5 · 持72H）",
        "source_package": "strategy_89921_btc_solo_rally",
        "description": (
            "复现论坛精华帖 89921（D.C）C4 横盘确认版：在拉升段 [t-60h, t-12h] 满足 BTC 领涨双 Z 门（ZB≥1.5, ZS≥1.0）的基础上，"
            "要求最近 12H 横盘观察期 BTC 涨跌 Z 值绝对值 ≤ 0.5（确认大饼走平而非继续狂拉或砸盘）后再做多流动性前 50% 山寨并持有 72H，1x 纯多 / 1H 单偏移。"
        ),
        "market_type": "swap",
        "interval": "1h",
        "direction": "long_only",
        "leverage": 1.0,
        "select_coin_num": 0.5,
        "hold_period_bars": 1,
        "offset_count": 1,
        "fee_rate": 0.0006,
        "symbols": DEFAULT_CRYPTO_UNIVERSE,
        "factor_list": [
            {"name": "QuoteVolumeMean", "param": 168, "is_sort_asc": False, "weight": 1.0},
        ],
        "filter_list": [
            {"name": "BtcSoloRallyEvent", "param": [48, 12, 1.5, 1.0, 0.5, 72, 1, 720], "expr": "val:>=1", "ascending": False},
        ],
        "filter_list_post": [],
    },
    "crypto_90204_btc_lead_follow": {
        "id": "crypto_90204_btc_lead_follow",
        "name": "90204 大饼先涨全市场跟进（168H 99分位无未来门 · 144H延续 · 24偏移纯多）",
        "source_package": "strategy_90204_btc_lead_follow",
        "description": (
            "复现论坛精华帖 90204（⅞）4.2 无未来函数版本：每小时计算 BTC 168H 涨幅减全市场等权 168H 涨幅的超额收益，"
            "当超额收益突破截至当前历史 99% 扩张分位数（720H 预热）时触发门控并延续 144H，叠加 24H 持仓 / 24 偏移滚动全市场等权做多，"
            "其余时间空仓持现金。"
        ),
        "market_type": "swap",
        "interval": "1h",
        "direction": "long_only",
        "leverage": 1.0,
        "select_coin_num": 9999,
        "hold_period_bars": 24,
        "offset_count": 24,
        "fee_rate": 0.0005,
        "symbols": DEFAULT_CRYPTO_UNIVERSE,
        "factor_list": [
            {"name": "BtcExcessQuantileGate", "param": [168, 144, 0.99, 0.0, 720], "is_sort_asc": False, "weight": 1.0},
        ],
        "filter_list": [
            {"name": "BtcExcessQuantileGate", "param": [168, 144, 0.99, 0.0, 720], "expr": "val:==1", "ascending": False},
        ],
        "filter_list_post": [],
    },
    "crypto_90204_btc_lead_follow_q95": {
        "id": "crypto_90204_btc_lead_follow_q95",
        "name": "90204 大饼抗跌超跌反弹（168H 95分位主流币池 · 144H延续 · 24偏移纯多）",
        "source_package": "strategy_90204_btc_lead_follow",
        "description": (
            "90204 主流高流动性币池实战优化版：因果扩张分位放宽至 95%（720H 预热），专捕 BTC 抗跌、主流山寨极端超跌后的均值回归反弹；"
            "2025–2026 两年 24 币池 1H 实测与 #89921 领涨策略近乎正交，适合作为低频事件纯多组合的「跌市超跌腿」。"
        ),
        "market_type": "swap",
        "interval": "1h",
        "direction": "long_only",
        "leverage": 1.0,
        "select_coin_num": 9999,
        "hold_period_bars": 24,
        "offset_count": 24,
        "fee_rate": 0.0006,
        "symbols": DEFAULT_CRYPTO_UNIVERSE,
        "factor_list": [
            {"name": "BtcExcessQuantileGate", "param": [168, 144, 0.95, 0.0, 720], "is_sort_asc": False, "weight": 1.0},
        ],
        "filter_list": [
            {"name": "BtcExcessQuantileGate", "param": [168, 144, 0.95, 0.0, 720], "expr": "val:==1", "ascending": False},
        ],
        "filter_list_post": [],
    },
    "crypto_90204_btc_lead_sideways": {
        "id": "crypto_90204_btc_lead_sideways",
        "name": "90204 大饼先涨+横盘缩波跟进（99分位 + std5/std20<0.8 · 144H延续）",
        "source_package": "strategy_90204_btc_lead_follow",
        "description": (
            "复现论坛精华帖 90204（⅞）4.3 横盘缩波门版本：在 BTC 168H 超额收益突破因果 99% 分位并去重（冷却 144H）后，"
            "不立即追高，而是等待 BTC 小时收益波动率收缩（std5 / std20 < 0.8）的首根 K 线再入场做多全市场并延续 144H，"
            "24H 持仓 / 24 偏移滚动 / 1x 纯多。"
        ),
        "market_type": "swap",
        "interval": "1h",
        "direction": "long_only",
        "leverage": 1.0,
        "select_coin_num": 9999,
        "hold_period_bars": 24,
        "offset_count": 24,
        "fee_rate": 0.0005,
        "symbols": DEFAULT_CRYPTO_UNIVERSE,
        "factor_list": [
            {"name": "BtcExcessQuantileGate", "param": [168, 144, 0.99, 0.8, 720], "is_sort_asc": False, "weight": 1.0},
        ],
        "filter_list": [
            {"name": "BtcExcessQuantileGate", "param": [168, 144, 0.99, 0.8, 720], "expr": "val:==1", "ascending": False},
        ],
        "filter_list_post": [],
    },
    "crypto_97340_four_dragons_dip": {
        "id": "crypto_97340_four_dragons_dip",
        "name": "97340 大饼暴跌抄底四龙（24H 跌≥15% · 入区续期 24H · 1x）",
        "source_package": "strategy_97340_btc_crash_dip",
        "description": (
            "复现论坛精华帖 97340（羽昕）：每小时检测 BTC 过去 24H 跌幅，当跌幅 <= -15% 时触发做多四龙"
            "（BTC/ETH/BNB/SOL 等权）并持有 24H，持有期间若再次触发 <= -15% 则自动顺延 24H（入区续期）；"
            "其余时间 100% 空仓持现金（默认 1x 安全杠杆，回测时可自行调至 2x~4x 测压）。"
        ),
        "market_type": "swap",
        "interval": "1h",
        "direction": "long_only",
        "leverage": 1.0,
        "select_coin_num": 4,
        "hold_period_bars": 1,
        "offset_count": 1,
        "fee_rate": 0.0005,
        "symbols": ["BTC-USDT", "ETH-USDT", "BNB-USDT", "SOL-USDT"],
        "factor_list": [
            {"name": "BtcCrashExtendHold", "param": [24, -15.0, 24, True], "is_sort_asc": False, "weight": 1.0},
        ],
        "filter_list": [
            {"name": "BtcCrashExtendHold", "param": [24, -15.0, 24, True], "expr": "val:==1", "ascending": False},
        ],
        "filter_list_post": [],
    },
    "crypto_97340_sol_pyramid_dip": {
        "id": "crypto_97340_sol_pyramid_dip",
        "name": "97340 羽昕实盘版 · 大饼暴跌抄底 SOL（24H 跌≥12% · 续期 24H · 1x）",
        "source_package": "strategy_97340_btc_crash_dip",
        "description": (
            "复现论坛帖 97340 作者评论区实盘部署方案（#286924）：以 BTC 24H 暴跌作为全市场恐慌插针信号，"
            "触发 <= -12% 时 1 倍杠杆做多 SOL 永续并入区续期持有 24H，其余时间空仓等待。"
        ),
        "market_type": "swap",
        "interval": "1h",
        "direction": "long_only",
        "leverage": 1.0,
        "select_coin_num": 1,
        "hold_period_bars": 1,
        "offset_count": 1,
        "fee_rate": 0.0005,
        "symbols": ["SOL-USDT"],
        "factor_list": [
            {"name": "BtcCrashExtendHold", "param": [24, -12.0, 24, True], "is_sort_asc": False, "weight": 1.0},
        ],
        "filter_list": [
            {"name": "BtcCrashExtendHold", "param": [24, -12.0, 24, True], "expr": "val:==1", "ascending": False},
        ],
        "filter_list_post": [],
    },
    "crypto_97067_bubble_fixed": {
        "id": "crypto_97067_bubble_fixed",
        "name": "97067 气泡水 · 固定回撤阈值纯空（12H 多偏移 + 5% 单币上限）",
        "source_package": "strategy_97067_bubble_water",
        "description": (
            "复现论坛帖 97067（羽昕）气泡水固定回撤阈值组：在现货∩合约域（HoursSinceSpotAndSwap>0）中，"
            "做空相对近 168H 小时均价高点回撤 >= 20% 的币种；当触发币数占比超过全池 4% 时自动空仓择时，"
            "叠加 12 偏移覆盖与 5% 单币持仓上限防妖币穿仓。"
        ),
        "market_type": "swap",
        "interval": "1h",
        "direction": "short_only",
        "leverage": 1.0,
        "max_single_weight": 0.05,
        "select_coin_num": 999,
        "hold_period_bars": 12,
        "offset_count": 12,
        "fee_rate": 0.0006,
        "symbols": DEFAULT_CRYPTO_UNIVERSE,
        "factor_list": [
            {"name": "BubbleWaterFixed", "param": [168, -0.20, 0.04], "is_sort_asc": False, "weight": 1.0},
        ],
        "filter_list": [
            {"name": "HoursSinceSpotAndSwap", "param": 1, "expr": "val:>0", "ascending": True},
            {"name": "BubbleWaterFixed", "param": [168, -0.20, 0.04], "expr": "val:==1", "ascending": False},
        ],
        "filter_list_post": [],
    },
    "crypto_97067_bubble_dynamic": {
        "id": "crypto_97067_bubble_dynamic",
        "name": "97067 气泡水 · 动态回撤 Z-Score 纯空（5% 单币上限 + 3H 防 V 反）",
        "source_package": "strategy_97067_bubble_water",
        "description": (
            "复现论坛帖 97067（羽昕）气泡水动态阈值优化版：在现货∩合约域中计算单币 168H/336H 回撤相对全市场均值的标准差偏离度，"
            "做空超跌 <= -2.5σ 的弱势币，叠加 3H 最大单根涨幅 <= 5% 防 V 反熔断、12 偏移覆盖与 5% 单币持仓上限。"
        ),
        "market_type": "swap",
        "interval": "1h",
        "direction": "short_only",
        "leverage": 1.0,
        "max_single_weight": 0.05,
        "select_coin_num": 999,
        "hold_period_bars": 12,
        "offset_count": 12,
        "fee_rate": 0.0006,
        "symbols": DEFAULT_CRYPTO_UNIVERSE,
        "factor_list": [
            {"name": "BubbleWaterDynamic", "param": [168, -2.5], "is_sort_asc": True, "weight": 1.0},
            {"name": "BubbleWaterDynamic", "param": [336, -2.5], "is_sort_asc": True, "weight": 1.0},
        ],
        "filter_list": [
            {"name": "HoursSinceSpotAndSwap", "param": 1, "expr": "val:>0", "ascending": True},
            {"name": "BubbleWaterDynamic", "param": [168, -2.5], "expr": "val:<=-2.5", "ascending": True},
            {"name": "RecentMaxBarGain", "param": 3, "expr": "val:<=0.05", "ascending": True},
        ],
        "filter_list_post": [],
    },
    "crypto_93514_unlock_short": {
        "id": "crypto_93514_unlock_short",
        "name": "93514 代币解锁长空 · 现货合约域（720H 永续纯空）",
        "source_package": "strategy_93514_token_unlock",
        "description": (
            "对齐 Quantclass 帖 93514（杯莫停）后半部分 B1 策略：基于 DefiLlama 公开解锁日历（367 协议，免 Key），"
            "筛出近 720H（30 天）内发生过代币解锁（解锁规模 ≥ 0.1% 流通量）且币安同时有现货的币种（本所现货标记==1），"
            "按解锁占比降序等权纯空；0.5x 杠杆 / 24H 调仓 / 万6手续费 / select_coin_num=999。"
        ),
        "market_type": "swap",
        "interval": "1h",
        "direction": "short_only",
        "leverage": 0.5,
        "select_coin_num": 999,
        "hold_period_bars": 24,
        "offset_count": 1,
        "fee_rate": 0.0006,
        "symbols": DEFAULT_CRYPTO_UNIVERSE,
        "factor_list": [
            {"name": "TokenUnlockEvent", "param": [720, 0.001, 10.0], "is_sort_asc": False, "weight": 1.0},
        ],
        "filter_list": [
            {"name": "本所现货标记", "param": 1, "expr": "val:==1", "ascending": True},
            {"name": "TokenUnlockEvent", "param": [720, 0.001, 10.0], "expr": "val:>0", "ascending": True},
        ],
        "filter_list_post": [],
    },
    "crypto_93514_unlock_long_perponly": {
        "id": "crypto_93514_unlock_long_perponly",
        "name": "93514 代币解锁短多 · 仅合约域（72H 永续纯多）",
        "source_package": "strategy_93514_token_unlock",
        "description": (
            "对齐 Quantclass 帖 93514（杯莫停）后半部分 B2 策略：基于 DefiLlama 公开解锁日历，"
            "筛出近 72H 内刚发生解锁（解锁规模 0.1%~20%，剔除 >20% 巨额解锁）且币安无现货的仅合约币种（本所现货标记==0），"
            "捕捉庄家解锁初期短线拉盘行情；0.5x 杠杆 / 1H 调仓 / 万6手续费 / select_coin_num=999。"
        ),
        "market_type": "swap",
        "interval": "1h",
        "direction": "long_only",
        "leverage": 0.5,
        "select_coin_num": 999,
        "hold_period_bars": 1,
        "offset_count": 1,
        "fee_rate": 0.0006,
        "symbols": DEFAULT_CRYPTO_UNIVERSE,
        "factor_list": [
            {"name": "TokenUnlockEvent", "param": [72, 0.001, 0.20], "is_sort_asc": True, "weight": 1.0},
        ],
        "filter_list": [
            {"name": "本所现货标记", "param": 1, "expr": "val:==0", "ascending": True},
            {"name": "TokenUnlockEvent", "param": [72, 0.001, 0.20], "expr": "val:>0", "ascending": True},
        ],
        "filter_list_post": [],
    },
    "crypto_93514_supply_short": {
        "id": "crypto_93514_supply_short",
        "name": "93514 流通量增加长空 · 现货合约域（原版 07_93514）",
        "source_package": "strategy_93514_token_unlock",
        "description": (
            "严格对齐 07_93514_代币解锁事件 原版 config.py：流通量日环比增幅 > 1% 后持空 720H（30 天），"
            "叠加本所现货标记==1（现货合约域）；线上通过 CoinGecko 流通量每日快照持续累积差分，"
            "0.5x 杠杆 / 1H 调仓 / 万6手续费 / select_coin_num=999。"
        ),
        "market_type": "swap",
        "interval": "1h",
        "direction": "short_only",
        "leverage": 0.5,
        "select_coin_num": 999,
        "hold_period_bars": 1,
        "offset_count": 1,
        "fee_rate": 0.0006,
        "symbols": DEFAULT_CRYPTO_UNIVERSE,
        "factor_list": [
            {"name": "流通量增加事件", "param": 0.01, "is_sort_asc": True, "weight": 1.0},
        ],
        "filter_list": [
            {"name": "本所现货标记", "param": 1, "expr": "val:==1", "ascending": True},
            {"name": "流通量增加事件", "param": 0.01, "expr": "val:==1", "ascending": True},
        ],
        "filter_list_post": [],
    },
    "crypto_multifactor_long_short": {
        "id": "crypto_multifactor_long_short",
        "name": "沧浪亭经典多因子多空对冲（动量 + BTC Alpha + 截面残差）",
        "source_package": "momentum_factors_69",
        "description": (
            "同时调用三类 Quantclass 因子（时序动量 ClassicBias + BTC基准 ClassicBTCAlpha + "
            "全市场双大盘截面因子 ClassicTwoRiskResidual）加权合成综合分，做多头部 20%、做空尾部 20%。"
        ),
        "market_type": "swap",
        "interval": "1h",
        "direction": "long_short",
        "leverage": 1.0,
        "select_coin_num": 0.2,
        "hold_period_bars": 24,
        "offset_count": 6,
        "fee_rate": 0.0005,
        "symbols": DEFAULT_CRYPTO_UNIVERSE,
        "factor_list": [
            {"name": "ClassicBias", "param": 14, "is_sort_asc": False, "weight": 1.0},
            {"name": "ClassicBTCAlpha", "param": 20, "is_sort_asc": False, "weight": 1.0},
            {"name": "ClassicTwoRiskResidual", "param": 14, "is_sort_asc": False, "weight": 1.0},
        ],
        "filter_list": [],
        "filter_list_post": [],
    },
    "crypto_btc_alpha_long": {
        "id": "crypto_btc_alpha_long",
        "name": "币安现货多因子纯多（BTC Alpha + 相对强弱）",
        "source_package": "momentum_factors_69",
        "description": (
            "现货无杠杆纯多策略：使用 ClassicBTCAlpha 与 ClassicBTCRatioBias 双因子筛选相对 BTC 持续走强的领涨币种，"
            "并在 BTC 跌破均线（BTCBias < -0.05）时自动空仓防守。"
        ),
        "market_type": "spot",
        "interval": "1d",
        "direction": "long_only",
        "leverage": 1.0,
        "select_coin_num": 5,
        "hold_period_bars": 3,
        "offset_count": 3,
        "fee_rate": 0.001,
        "symbols": DEFAULT_CRYPTO_UNIVERSE,
        "factor_list": [
            {"name": "ClassicBTCAlpha", "param": 20, "is_sort_asc": False, "weight": 1.0},
            {"name": "ClassicBTCRatioBias", "param": 20, "is_sort_asc": False, "weight": 1.0},
        ],
        "filter_list": [],
        "filter_list_post": [
            {"name": "BTCBias", "param": 20, "expr": "val:>-0.05", "ascending": True},
        ],
    },
}


def list_crypto_presets() -> List[Dict[str, Any]]:
    return list(CRYPTO_PRESETS.values())


def _bars_per_year(interval: str) -> float:
    if interval == "1h":
        return 365.0 * 24.0
    if interval == "4h":
        return 365.0 * 6.0
    return 365.0


def _pick_count(n_eligible: int, select_coin_num: float) -> int:
    if n_eligible <= 0:
        return 0
    if 0 < select_coin_num < 1:
        return max(1, int(round(n_eligible * select_coin_num)))
    return min(n_eligible, max(1, int(round(select_coin_num))))


def _compute_target_weights_row(
    scores_row: pd.Series,
    post_mask_row: pd.Series,
    direction: str,
    select_coin_num: float,
    leverage: float,
) -> Dict[str, float]:
    """Select target signed weights for a single rebalance timestamp."""
    valid = scores_row.dropna()
    if valid.empty:
        return {}

    # Apply post-filter (e.g. BTCBias > 0)
    post_ok = post_mask_row.reindex(valid.index).fillna(True).astype(bool)
    valid = valid[post_ok]
    if valid.empty:
        return {}

    # Sort descending by composite score (highest score = most preferred by factor_list sort order)
    ranked = valid.sort_values(ascending=False)
    n = len(ranked)
    k = _pick_count(n, select_coin_num)
    if k <= 0:
        return {}

    weights: Dict[str, float] = {}
    if direction == "long_only":
        chosen = ranked.iloc[:k]
        w = leverage / len(chosen)
        for sym in chosen.index:
            weights[sym] = w
    elif direction == "short_only":
        # Pure-short strategies (like 08_82694 & 06_75107):
        # factor_list already encodes which coins should be shorted at the TOP of composite score
        chosen = ranked.iloc[:k]
        w = -leverage / len(chosen)
        for sym in chosen.index:
            weights[sym] = w
    else:  # long_short
        k_side = min(k, max(1, n // 2))
        long_syms = ranked.iloc[:k_side].index.tolist()
        short_syms = [s for s in ranked.iloc[-k_side:].index.tolist() if s not in long_syms]
        if long_syms:
            w_long = (leverage * 0.5) / len(long_syms)
            for sym in long_syms:
                weights[sym] = w_long
        if short_syms:
            w_short = -(leverage * 0.5) / len(short_syms)
            for sym in short_syms:
                weights[sym] = w_short
    return weights


def run_crypto_multi_factor_backtest(
    preset_id: Optional[str] = None,
    market_type: Optional[str] = None,
    interval: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    symbols: Optional[List[str]] = None,
    factor_list: Optional[List[Dict[str, Any]]] = None,
    filter_list: Optional[List[Dict[str, Any]]] = None,
    filter_list_post: Optional[List[Dict[str, Any]]] = None,
    direction: Optional[str] = None,
    select_coin_num: Optional[float] = None,
    hold_period_bars: Optional[int] = None,
    offset_count: Optional[int] = None,
    leverage: Optional[float] = None,
    fee_rate: Optional[float] = None,
    slippage_bps: float = 2.0,
    enable_funding_rate: bool = True,
    fallback_funding_rate_8h: float = 0.0001,
    offline_data_dir: Optional[str] = None,
    initial_capital: float = 10000.0,
    equity_ma_window: int = 0,
    max_single_weight: Optional[float] = None,
) -> Dict[str, Any]:
    """Run a full Quantclass multi-factor Binance crypto backtest."""
    preset = CRYPTO_PRESETS.get(preset_id or "", {})

    eff_market = (market_type or preset.get("market_type") or "swap").lower()
    eff_interval = interval or preset.get("interval") or "1d"
    eff_direction = (direction or preset.get("direction") or "long_short").lower()
    if eff_market == "spot" and eff_direction in ("short_only", "long_short"):
        eff_direction = "long_only"

    eff_leverage = float(leverage if leverage is not None else preset.get("leverage", 1.0))
    eff_leverage = max(0.1, min(5.0, eff_leverage))
    eff_select_num = float(select_coin_num if select_coin_num is not None else preset.get("select_coin_num", 0.2))
    eff_hold = max(1, int(hold_period_bars if hold_period_bars is not None else preset.get("hold_period_bars", 1)))
    eff_offsets = max(1, min(eff_hold, int(offset_count if offset_count is not None else preset.get("offset_count", 1))))
    eff_fee = float(fee_rate if fee_rate is not None else preset.get("fee_rate", 0.0005))
    raw_cap = max_single_weight if max_single_weight is not None else preset.get("max_single_weight")
    eff_max_single_weight = float(raw_cap) if (raw_cap is not None and float(raw_cap) > 0) else None

    eff_symbols = [normalize_crypto_symbol(s) for s in (symbols or preset.get("symbols") or DEFAULT_CRYPTO_UNIVERSE)]
    eff_symbols = [s for s in eff_symbols if s]
    if not eff_symbols:
        raise ValueError("交易币池不能为空")

    eff_factors = factor_list if factor_list is not None else preset.get("factor_list")
    if not eff_factors:
        eff_factors = [{"name": "ClassicBias", "param": 14, "is_sort_asc": False, "weight": 1.0}]
    eff_pre_filters = filter_list if filter_list is not None else preset.get("filter_list", [])
    eff_post_filters = filter_list_post if filter_list_post is not None else preset.get("filter_list_post", [])

    # Pre-check date range & bar count to prevent timeouts / opaque errors
    if start_date and end_date:
        try:
            d0 = pd.to_datetime(start_date)
            d1 = pd.to_datetime(end_date)
        except Exception:
            raise ValueError("日期格式无效，请使用 YYYY-MM-DD 格式（如 2025-06-01）")
        if d0 >= d1:
            raise ValueError(f"开始日期 ({start_date}) 必须早于结束日期 ({end_date})")
        span_days = int((d1 - d0).days)
        if eff_interval == "1h" and span_days > 365:
            raise ValueError(
                f"1h 周期单次回测区间 ({span_days} 天，约 {span_days * 24} 根K线/币) 超过上限（365 天 / 1 整年）。"
                "请缩短日期至 365 天内，或将 K 线周期切换为 4h / 1d。"
            )
        if eff_interval == "4h" and span_days > 540:
            raise ValueError(
                f"4h 周期单次回测区间 ({span_days} 天，约 {span_days * 6} 根K线/币) 超过上限（540 天）。"
                "请缩短日期至 540 天内，或将 K 线周期切换为 1d。"
            )
        if eff_interval == "1d" and span_days > 3650:
            raise ValueError(f"1d 周期单次回测区间 ({span_days} 天) 超过上限（10 年 / 3650 天）。")

    # Check ClassicTwoRiskResidual 1h requirement early
    all_factor_names_pre = (
        [f["name"] for f in eff_factors]
        + [f["name"] for f in eff_pre_filters]
        + [f["name"] for f in eff_post_filters]
    )
    if "ClassicTwoRiskResidual" in all_factor_names_pre and eff_interval != "1h":
        raise ValueError("截面因子 ClassicTwoRiskResidual 仅支持 1h 小时线周期，请将 K 线周期切换为 1h（并将日期范围控制在 365 天内）。")

    # Determine whether ETH is required (e.g. ClassicTwoRiskResidual)
    reg = discover_all_factors()
    all_factor_names = (
        [f["name"] for f in eff_factors]
        + [f["name"] for f in eff_pre_filters]
        + [f["name"] for f in eff_post_filters]
    )
    needs_eth = any(reg.get(fn) and reg[fn].needs_eth for fn in all_factor_names)

    # Fetch real Binance OHLCV bundle
    panel, data_audit = fetch_crypto_ohlcv_bundle(
        symbols=eff_symbols,
        interval=eff_interval,
        start_date=start_date,
        end_date=end_date,
        market_type=eff_market,
        ensure_btc=True,
        ensure_eth=needs_eth,
        use_cache=True,
        offline_data_dir=offline_data_dir,
    )

    loaded_symbols = [s for s in eff_symbols if s in panel and not panel[s].empty]
    if len(loaded_symbols) < 2:
        raise ValueError("有效行情币种不足 2 个，无法执行截面多因子回测，请检查日期范围或币池。")

    # Build aligned close price matrix (NO bfill lookahead!)
    close_series = {
        sym: panel[sym].set_index("candle_begin_time")["close"].astype(float)
        for sym in loaded_symbols
    }
    close_df = pd.DataFrame(close_series).sort_index()
    ret_df = close_df.pct_change(fill_method=None)

    # BTC benchmark NAV
    if "BTC-USDT" in panel and not panel["BTC-USDT"].empty:
        btc_close = panel["BTC-USDT"].set_index("candle_begin_time")["close"].astype(float).reindex(close_df.index)
        btc_first = btc_close.dropna().iloc[0] if not btc_close.dropna().empty else 1.0
        btc_nav = (btc_close / btc_first).ffill().fillna(1.0)
    else:
        btc_nav = pd.Series(1.0, index=close_df.index)

    # 1. Pre-filters
    eligible_mask = close_df.notna()
    factor_diagnostics: List[Dict[str, Any]] = []

    for flt in eff_pre_filters:
        fmat, diag = compute_factor_matrix(panel, loaded_symbols, flt["name"], flt.get("param"))
        diag["role"] = "pre_filter"
        diag["expr"] = flt.get("expr", "")
        factor_diagnostics.append(diag)
        fmask = apply_filter_expr(fmat, flt["expr"], ascending=bool(flt.get("ascending", True)))
        fmask = fmask.reindex(index=close_df.index, columns=loaded_symbols).fillna(False)
        eligible_mask = eligible_mask & fmask

    # 2. Multi-factor scoring
    factor_matrices: List[Tuple[pd.DataFrame, bool, float]] = []
    for fitem in eff_factors:
        fmat, diag = compute_factor_matrix(panel, loaded_symbols, fitem["name"], fitem.get("param"))
        diag["role"] = "factor"
        diag["is_sort_asc"] = bool(fitem.get("is_sort_asc", False))
        diag["weight"] = float(fitem.get("weight", 1.0))
        factor_diagnostics.append(diag)
        factor_matrices.append((fmat, bool(fitem.get("is_sort_asc", False)), float(fitem.get("weight", 1.0))))

    composite_score = compute_multi_factor_score(factor_matrices, eligible_mask)

    # 3. Post-filters
    post_mask = pd.DataFrame(True, index=close_df.index, columns=loaded_symbols)
    for flt in eff_post_filters:
        fmat, diag = compute_factor_matrix(panel, loaded_symbols, flt["name"], flt.get("param"))
        diag["role"] = "post_filter"
        diag["expr"] = flt.get("expr", "")
        factor_diagnostics.append(diag)
        fmask = apply_filter_expr(fmat, flt["expr"], ascending=bool(flt.get("ascending", True)))
        fmask = fmask.reindex(index=close_df.index, columns=loaded_symbols).fillna(False)
        post_mask = post_mask & fmask

    # 4. Multi-offset rolling simulation (zero lookahead: signal at bar t -> held during t -> t+1)
    timestamps = close_df.index.tolist()
    n_bars = len(timestamps)
    offset_weights: List[Dict[str, float]] = [{} for _ in range(eff_offsets)]

    eff_slippage = max(0.0, float(slippage_bps)) / 10000.0
    bar_hours = 1.0 if eff_interval == "1h" else (4.0 if eff_interval == "4h" else 24.0)
    use_funding = bool(enable_funding_rate and eff_market == "swap")
    funding_df: Optional[pd.DataFrame] = None
    funding_source = "disabled"
    if use_funding:
        real_funding_map: Dict[str, pd.Series] = {}
        got_real = False
        # Probe BTC-USDT first to avoid redundant blocked FAPI calls
        btc_fser, btc_fsrc = fetch_funding_rate_series(
            "BTC-USDT",
            data_audit["requested_start"],
            data_audit["requested_end"],
            use_cache=True,
        )
        if btc_fsrc == "binance_fapi_funding" and not btc_fser.empty:
            got_real = True
            real_funding_map["BTC-USDT"] = btc_fser
            for sym in loaded_symbols:
                if sym == "BTC-USDT":
                    continue
                fser, fsrc = fetch_funding_rate_series(
                    sym,
                    data_audit["requested_start"],
                    data_audit["requested_end"],
                    use_cache=True,
                )
                if fsrc == "binance_fapi_funding" and not fser.empty:
                    real_funding_map[sym] = fser
        if got_real and real_funding_map:
            funding_source = "binance_fapi_funding"
            # Resample 8h funding rates onto bar timestamps by summing settlements within each bar
            rule = "1h" if eff_interval == "1h" else ("4h" if eff_interval == "4h" else "1D")
            aligned_f = {}
            for sym in loaded_symbols:
                if sym in real_funding_map:
                    s_res = real_funding_map[sym].resample(rule).sum()
                    aligned_f[sym] = s_res.reindex(close_df.index).fillna(0.0)
                else:
                    aligned_f[sym] = pd.Series(float(fallback_funding_rate_8h) * (bar_hours / 8.0), index=close_df.index)
            funding_df = pd.DataFrame(aligned_f, index=close_df.index)
        else:
            funding_source = f"model_estimate_{fallback_funding_rate_8h * 100:.3f}pct_8h"

    nav = 1.0
    peak_nav = 1.0
    nav_history: List[float] = []
    bar_returns: List[float] = []
    equity_curve: List[Dict[str, Any]] = []
    total_trades = 0
    cum_fee_cost = 0.0
    cum_slippage_cost = 0.0
    cum_funding_pnl = 0.0
    prev_combined: Dict[str, float] = {}

    for i in range(n_bars):
        ts = timestamps[i]
        # Compute realized PnL over (i-1 -> i) using weights decided at bar i-1
        bar_ret = 0.0
        if i > 0 and prev_combined:
            row_ret = ret_df.iloc[i]
            for sym, w in prev_combined.items():
                r = row_ret.get(sym, np.nan)
                if pd.notna(r) and np.isfinite(r):
                    bar_ret += w * float(r)

        # Update each offset whose schedule triggers at bar i
        for off in range(eff_offsets):
            if (i % eff_hold) == (off % eff_hold):
                offset_weights[off] = _compute_target_weights_row(
                    scores_row=composite_score.iloc[i],
                    post_mask_row=post_mask.iloc[i],
                    direction=eff_direction,
                    select_coin_num=eff_select_num,
                    leverage=eff_leverage,
                )

        # Average target weights across offsets
        combined: Dict[str, float] = {}
        for off_w in offset_weights:
            for sym, w in off_w.items():
                combined[sym] = combined.get(sym, 0.0) + w / eff_offsets

        # Optional per-coin position cap (e.g. 5% cap from #97067 Section 10.2)
        if eff_max_single_weight is not None:
            for s in list(combined.keys()):
                if combined[s] > eff_max_single_weight:
                    combined[s] = eff_max_single_weight
                elif combined[s] < -eff_max_single_weight:
                    combined[s] = -eff_max_single_weight

        # Optional equity-curve moving-average timing (沧浪亭资金曲线再择时)
        if equity_ma_window > 1 and len(nav_history) >= equity_ma_window:
            ma_val = float(np.mean(nav_history[-equity_ma_window:]))
            if nav < ma_val:
                combined = {}

        # Compute turnover & trading fee on rebalance
        all_syms = set(prev_combined.keys()) | set(combined.keys())
        turnover = sum(abs(combined.get(s, 0.0) - prev_combined.get(s, 0.0)) for s in all_syms)
        if turnover > 1e-6:
            total_trades += sum(1 for s in all_syms if abs(combined.get(s, 0.0) - prev_combined.get(s, 0.0)) > 1e-4)
        fee_cost = turnover * eff_fee
        slippage_cost = turnover * eff_slippage

        funding_pnl = 0.0
        if i > 0 and prev_combined and use_funding:
            if funding_df is not None:
                frow = funding_df.iloc[i]
                for sym, w in prev_combined.items():
                    fr = float(frow.get(sym, 0.0))
                    # Long pays positive funding; short receives positive funding
                    funding_pnl += -w * fr
            else:
                bar_fr = float(fallback_funding_rate_8h) * (bar_hours / 8.0)
                for sym, w in prev_combined.items():
                    funding_pnl += -w * bar_fr

        cum_fee_cost += fee_cost
        cum_slippage_cost += slippage_cost
        cum_funding_pnl += funding_pnl

        net_ret = bar_ret + funding_pnl - fee_cost - slippage_cost
        nav = max(1e-6, nav * (1.0 + net_ret))
        peak_nav = max(peak_nav, nav)
        dd = (nav / peak_nav - 1.0) * 100.0

        nav_history.append(nav)
        if i > 0:
            bar_returns.append(net_ret)

        long_cnt = sum(1 for w in combined.values() if w > 1e-6)
        short_cnt = sum(1 for w in combined.values() if w < -1e-6)
        gross_exp = sum(abs(w) for w in combined.values())

        equity_curve.append(
            {
                "date": ts.strftime("%Y-%m-%d %H:%M") if eff_interval != "1d" else ts.strftime("%Y-%m-%d"),
                "nav": round(nav, 4),
                "benchmark_nav": round(float(btc_nav.iloc[i]), 4),
                "drawdown": round(dd, 2),
                "long_count": long_cnt,
                "short_count": short_cnt,
                "gross_exposure": round(gross_exp, 3),
            }
        )
        prev_combined = combined

    # Metrics summary
    ann_factor = _bars_per_year(eff_interval)
    years = max(1e-4, (n_bars - 1) / ann_factor) if n_bars > 1 else 1.0
    total_return_pct = (nav - 1.0) * 100.0
    annual_return_pct = (math.pow(max(nav, 1e-6), 1.0 / years) - 1.0) * 100.0 if years > 0 else 0.0
    max_dd_pct = min((pt["drawdown"] for pt in equity_curve), default=0.0)

    ret_arr = np.array(bar_returns, dtype=float)
    std = float(np.std(ret_arr, ddof=1)) if len(ret_arr) > 1 else 0.0
    mean_r = float(np.mean(ret_arr)) if len(ret_arr) > 0 else 0.0
    sharpe = (mean_r / std) * math.sqrt(ann_factor) if std > 1e-12 else 0.0
    calmar = (annual_return_pct / abs(max_dd_pct)) if abs(max_dd_pct) > 1e-6 else 0.0

    pos_rets = ret_arr[ret_arr > 0]
    neg_rets = ret_arr[ret_arr < 0]
    active_bars = len(pos_rets) + len(neg_rets)
    win_rate_pct = (len(pos_rets) / active_bars * 100.0) if active_bars > 0 else 0.0
    avg_win = float(np.mean(pos_rets)) if len(pos_rets) > 0 else 0.0
    avg_loss = abs(float(np.mean(neg_rets))) if len(neg_rets) > 0 else 0.0
    pl_ratio = (avg_win / avg_loss) if avg_loss > 1e-12 else 0.0

    bench_ret_pct = (float(btc_nav.iloc[-1]) - 1.0) * 100.0 if len(btc_nav) > 0 else 0.0

    # Latest target positions (ready for paper/live sync)
    latest_scores = composite_score.iloc[-1] if not composite_score.empty else pd.Series(dtype=float)
    latest_closes = close_df.iloc[-1] if not close_df.empty else pd.Series(dtype=float)
    latest_positions = []
    for sym, w in sorted(prev_combined.items(), key=lambda kv: abs(kv[1]), reverse=True):
        if abs(w) < 1e-6:
            continue
        sc = latest_scores.get(sym, np.nan)
        px = latest_closes.get(sym, np.nan)
        latest_positions.append(
            {
                "symbol": sym,
                "side": "LONG" if w > 0 else "SHORT",
                "weight": round(w, 4),
                "weight_pct": round(w * 100.0, 2),
                "score": round(float(sc), 4) if pd.notna(sc) else None,
                "last_close": round(float(px), 6) if pd.notna(px) else None,
            }
        )

    # Downsample equity curve only if > 800 points for smooth UI rendering
    if len(equity_curve) > 800:
        step = max(1, len(equity_curve) // 600)
        sampled = equity_curve[::step]
        if sampled[-1] != equity_curve[-1]:
            sampled.append(equity_curve[-1])
        equity_curve_out = sampled
    else:
        equity_curve_out = equity_curve

    return {
        "preset_id": preset_id,
        "config": {
            "market_type": eff_market,
            "interval": eff_interval,
            "direction": eff_direction,
            "leverage": eff_leverage,
            "select_coin_num": eff_select_num,
            "hold_period_bars": eff_hold,
            "offset_count": eff_offsets,
            "fee_rate": eff_fee,
            "slippage_bps": round(float(slippage_bps), 2),
            "enable_funding_rate": use_funding,
            "initial_capital": initial_capital,
            "equity_ma_window": equity_ma_window,
            "factor_list": eff_factors,
            "filter_list": eff_pre_filters,
            "filter_list_post": eff_post_filters,
            "symbols_count": len(loaded_symbols),
        },
        "metrics": {
            "total_return_pct": round(total_return_pct, 2),
            "annual_return_pct": round(annual_return_pct, 2),
            "max_drawdown_pct": round(max_dd_pct, 2),
            "sharpe": round(sharpe, 2),
            "calmar": round(calmar, 2),
            "win_rate_pct": round(win_rate_pct, 2),
            "profit_loss_ratio": round(pl_ratio, 2),
            "total_trades": total_trades,
            "final_equity": round(initial_capital * nav, 2),
            "benchmark_return_pct": round(bench_ret_pct, 2),
        },
        "equity_curve": equity_curve_out,
        "latest_positions": latest_positions,
        "latest_target_weights": {p["symbol"]: p["weight"] for p in latest_positions},
        "cost_breakdown": {
            "total_fee_pct": round(cum_fee_cost * 100.0, 3),
            "total_slippage_pct": round(cum_slippage_cost * 100.0, 3),
            "total_funding_pnl_pct": round(cum_funding_pnl * 100.0, 3),
            "slippage_bps": round(float(slippage_bps), 2),
            "enable_funding_rate": use_funding,
            "funding_source": funding_source,
        },
        "signal_audit": {
            "latest_bar_time": (
                timestamps[-1].strftime("%Y-%m-%d %H:%M UTC")
                if (timestamps and eff_interval != "1d")
                else (timestamps[-1].strftime("%Y-%m-%d") if timestamps else "")
            ),
            "interval": eff_interval,
            "market_type": eff_market,
            "sources": list(data_audit.get("sources") or []),
            "universe_count": len(loaded_symbols),
            "pre_filter_passed_count": int(eligible_mask.iloc[-1].sum()) if not eligible_mask.empty else 0,
            "post_filter_passed_count": (
                int((eligible_mask.iloc[-1] & post_mask.iloc[-1]).sum())
                if (not eligible_mask.empty and not post_mask.empty)
                else 0
            ),
            "post_filter_passed": (
                bool(post_mask.iloc[-1].any()) if (eff_post_filters and not post_mask.empty) else True
            ),
            "selected_count": len(latest_positions),
            "kline_continuity": audit_panel_continuity(panel, interval=eff_interval),
            "selected_symbols": [p["symbol"] for p in latest_positions],
            "hold_period_bars": eff_hold,
            "offset_count": eff_offsets,
            "leverage": eff_leverage,
            "is_flat_cash": len(latest_positions) == 0,
        },
        "factor_diagnostics": factor_diagnostics,
        "data_audit": data_audit,
    }
