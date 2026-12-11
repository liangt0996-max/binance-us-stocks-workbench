"""实时指数核心清单 — 美股四大核心宽基指数 ETF (单一权威)。

指数展示层 (侧栏指数条 / 市场总览) 固定四只核心美股宽基 ETF，同时支持
币安美股实盘报价与 yfinance 历史/实时行情，无降级分歧：
- SPY: 标普500
- QQQ: 纳指100
- DIA: 道琼斯
- IWM: 罗素2000
"""
from __future__ import annotations

from tivelo_market_us.rules import US_CORE_INDEX_NAMES, US_CORE_INDEX_SYMBOLS

CORE_INDEX_NAMES: dict[str, str] = dict(US_CORE_INDEX_NAMES)
CORE_INDEX_SYMBOLS: tuple[str, ...] = US_CORE_INDEX_SYMBOLS
