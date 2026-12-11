"""NYSE / NASDAQ 美股交易日历 (2024-2028 法定休市日)。"""
from __future__ import annotations

from datetime import date, timedelta

from .market_time import us_today

# NYSE / NASDAQ 常规休市日 (工作日)
US_MARKET_HOLIDAYS: frozenset[date] = frozenset({
    # 2024
    date(2024, 1, 1),   # New Year's Day
    date(2024, 1, 15),  # MLK Day
    date(2024, 2, 19),  # Presidents' Day
    date(2024, 3, 29),  # Good Friday
    date(2024, 5, 27),  # Memorial Day
    date(2024, 6, 19),  # Juneteenth
    date(2024, 7, 4),   # Independence Day
    date(2024, 9, 2),   # Labor Day
    date(2024, 11, 28), # Thanksgiving
    date(2024, 12, 25), # Christmas
    # 2025
    date(2025, 1, 1),
    date(2025, 1, 9),   # National Day of Mourning (Jimmy Carter)
    date(2025, 1, 20),
    date(2025, 2, 17),
    date(2025, 4, 18),
    date(2025, 5, 26),
    date(2025, 6, 19),
    date(2025, 7, 4),
    date(2025, 9, 1),
    date(2025, 11, 27),
    date(2025, 12, 25),
    # 2026
    date(2026, 1, 1),
    date(2026, 1, 19),
    date(2026, 2, 16),
    date(2026, 4, 3),
    date(2026, 5, 25),
    date(2026, 6, 19),
    date(2026, 7, 3),   # Independence Day observed
    date(2026, 9, 7),
    date(2026, 11, 26),
    date(2026, 12, 25),
    # 2027
    date(2027, 1, 1),
    date(2027, 1, 18),
    date(2027, 2, 15),
    date(2027, 3, 26),
    date(2027, 5, 31),
    date(2027, 6, 18),  # Juneteenth observed
    date(2027, 7, 5),   # Independence Day observed
    date(2027, 9, 6),
    date(2027, 11, 25),
    date(2027, 12, 24), # Christmas observed
    # 2028
    date(2028, 1, 17),
    date(2028, 2, 21),
    date(2028, 4, 14),
    date(2028, 5, 29),
    date(2028, 6, 19),
    date(2028, 7, 4),
    date(2028, 9, 4),
    date(2028, 11, 23),
    date(2028, 12, 25),
})


def us_weekday_closures() -> frozenset[date]:
    """返回美股工作日休市集合。"""
    return US_MARKET_HOLIDAYS


def is_us_trading_day(day: date | None = None) -> bool:
    """判定某天是否为美股常规交易日 (工作日且非法定假日)。"""
    d = day or us_today()
    return d.weekday() < 5 and d not in US_MARKET_HOLIDAYS


def latest_us_trading_day(day: date | None = None) -> date:
    """返回 <= day 的最近一个美股交易日。"""
    d = day or us_today()
    for _ in range(14):
        if is_us_trading_day(d):
            return d
        d -= timedelta(days=1)
    return d
