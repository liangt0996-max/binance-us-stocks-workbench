"""美股量化工作台默认信号种子 (一次性写入用户数据目录)。

仅在 ``data/user_data/custom_signals`` 为空且从未种子化时写入一次
(``.seeded_v1`` 标记防重); 写入后即为普通用户定义，可编辑可删除。
全部基于美股通用量价与技术指标列，无 A 股涨跌停/ST 逻辑。
"""
from __future__ import annotations

SEED_SIGNALS: list[dict] = [
    {
        "id": "boll_breakdown_lower",
        "name": "跌破布林下轨",
        "kind": "both",
        "timeframe": "daily",
        "enabled": True,
        "conditions": [
            {"left": "close", "op": "<", "right": "field:boll_lower", "leftDays": 0, "rightDays": 0},
        ],
        "column": "signal_boll_breakdown_lower",
    },
    {
        "id": "boll_breakout_upper",
        "name": "突破布林上轨",
        "kind": "both",
        "timeframe": "daily",
        "enabled": True,
        "conditions": [
            {"left": "close", "op": ">", "right": "field:boll_upper", "leftDays": 0, "rightDays": 0},
        ],
        "column": "signal_boll_breakout_upper",
    },
    {
        "id": "ma_bull_alignment",
        "name": "均线多头排列 (MA5>MA20>MA60)",
        "kind": "both",
        "timeframe": "daily",
        "enabled": True,
        "conditions": [
            {"left": "close", "op": ">", "right": "field:ma5", "leftDays": 0, "rightDays": 0},
            {"left": "ma5", "op": ">", "right": "field:ma20", "leftDays": 0, "rightDays": 0},
            {"left": "ma20", "op": ">", "right": "field:ma60", "leftDays": 0, "rightDays": 0},
        ],
        "column": "signal_ma_bull_alignment",
    },
    {
        "id": "ma5_cross_ma20",
        "name": "5日均线上穿20日均线 (金叉)",
        "kind": "both",
        "timeframe": "daily",
        "enabled": True,
        "conditions": [
            {"left": "ma5", "op": ">", "right": "field:ma20", "leftDays": 0, "rightDays": 0},
            {"left": "ma5", "op": "<=", "right": "field:ma20", "leftDays": 1, "rightDays": 1},
        ],
        "column": "signal_ma5_cross_ma20",
    },
    {
        "id": "ma5_dead_cross_ma20",
        "name": "5日均线下穿20日均线 (死叉)",
        "kind": "both",
        "timeframe": "daily",
        "enabled": True,
        "conditions": [
            {"left": "ma5", "op": "<", "right": "field:ma20", "leftDays": 0, "rightDays": 0},
            {"left": "ma5", "op": ">=", "right": "field:ma20", "leftDays": 1, "rightDays": 1},
        ],
        "column": "signal_ma5_dead_cross_ma20",
    },
    {
        "id": "macd_golden_cross",
        "name": "MACD 金叉",
        "kind": "both",
        "timeframe": "daily",
        "enabled": True,
        "conditions": [
            {"left": "macd_dif", "op": ">", "right": "field:macd_dea", "leftDays": 0, "rightDays": 0},
            {"left": "macd_dif", "op": "<=", "right": "field:macd_dea", "leftDays": 1, "rightDays": 1},
        ],
        "column": "signal_macd_golden_cross",
    },
    {
        "id": "rsi_oversold_rebound",
        "name": "RSI(14) 超卖区回升",
        "kind": "both",
        "timeframe": "daily",
        "enabled": True,
        "conditions": [
            {"left": "rsi_14", "op": "<", "right": "35", "leftDays": 1, "rightDays": 0},
            {"left": "rsi_14", "op": ">", "right": "field:rsi_14", "leftDays": 0, "rightDays": 1},
            {"left": "close", "op": ">", "right": "field:open", "leftDays": 0, "rightDays": 0},
        ],
        "column": "signal_rsi_oversold_rebound",
    },
    {
        "id": "rsi_overbought",
        "name": "RSI(14) 超买警戒 (>75)",
        "kind": "both",
        "timeframe": "daily",
        "enabled": True,
        "conditions": [
            {"left": "rsi_14", "op": ">", "right": "75", "leftDays": 0, "rightDays": 0},
        ],
        "column": "signal_rsi_overbought",
    },
    {
        "id": "us_gap_up_strong",
        "name": "美股跳空高开走强",
        "kind": "both",
        "timeframe": "daily",
        "enabled": True,
        "conditions": [
            {"left": "open", "op": ">", "right": "field:close", "leftDays": 0, "rightDays": 1},
            {"left": "close", "op": ">", "right": "field:open", "leftDays": 0, "rightDays": 0},
        ],
        "column": "signal_us_gap_up_strong",
    },
    {
        "id": "us_strong_breakout_close",
        "name": "收盘突破前日高点",
        "kind": "both",
        "timeframe": "daily",
        "enabled": True,
        "conditions": [
            {"left": "close", "op": ">", "right": "field:high", "leftDays": 0, "rightDays": 1},
            {"left": "close", "op": ">", "right": "field:ma20", "leftDays": 0, "rightDays": 0},
        ],
        "column": "signal_us_strong_breakout_close",
    },
]
