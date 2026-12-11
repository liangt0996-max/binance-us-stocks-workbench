"""美股市场时钟工具 — 基于美东时间 (America/New_York，自动处理 EDT/EST 夏令时)。

提供常规交易时段 (RTH 09:30-16:00 ET, 390 分钟)、盘前 (04:00-09:30 ET)、
盘后 (16:00-20:00 ET) 与币安 24×5 夜盘 (周日 20:00 ET 至周五 20:00 ET) 判定。

为保持与工作台已有模块的平滑兼容，同时导出 CN_TZ / cn_now / cn_today 作为
美东时钟的别名。
"""
from __future__ import annotations

from datetime import date, datetime
from datetime import time as dt_time
from typing import Literal
from zoneinfo import ZoneInfo

US_TZ = ZoneInfo("America/New_York")
# 兼容旧模块导入名，彻底美股化后统一指向美东时区
CN_TZ = US_TZ

# 美股常规交易时段 (ET): 09:30 - 16:00 = 390 分钟
_TRADING_TOTAL_MINUTES = 390
_PRE_MARKET_START = dt_time(4, 0)
_RTH_START = dt_time(9, 30)
_RTH_END = dt_time(16, 0)
_AFTER_HOURS_END = dt_time(20, 0)

USSession = Literal["PRE_MARKET", "RTH", "AFTER_HOURS", "OVERNIGHT", "CLOSED"]


def us_now() -> datetime:
    """当前美东时间 (带夏令时时区)。"""
    return datetime.now(US_TZ)


def us_today() -> date:
    """当前美东交易日历日期。"""
    return datetime.now(US_TZ).date()


# 兼容别名
cn_now = us_now
cn_today = us_today


def _to_us_dt(dt: datetime | None) -> datetime:
    if dt is None:
        return us_now()
    if dt.tzinfo is None:
        return dt.replace(tzinfo=US_TZ)
    return dt.astimezone(US_TZ)


def current_us_session(now: datetime | None = None) -> USSession:
    """返回当前所处的美股 / 币安 24×5 交易时段。

    - 周六全天、周日 20:00 ET 前、周五 20:00 ET 后为 CLOSED
    - 周日 20:00 ET ~ 周一 04:00 ET 以及周一至周四 20:00 ~ 次日 04:00 ET 为 OVERNIGHT (币安 24H 夜盘)
    - 工作日 04:00 ~ 09:30 ET 为 PRE_MARKET (盘前)
    - 工作日 09:30 ~ 16:00 ET 为 RTH (常规盘)
    - 工作日 16:00 ~ 20:00 ET 为 AFTER_HOURS (盘后)
    """
    dt = _to_us_dt(now)
    wd = dt.weekday()  # 0=Mon ... 4=Fri, 5=Sat, 6=Sun
    t = dt.time()

    if wd == 5:  # Saturday
        return "CLOSED"
    if wd == 6:  # Sunday
        return "OVERNIGHT" if t >= _AFTER_HOURS_END else "CLOSED"
    # Monday - Friday
    if t < _PRE_MARKET_START:
        return "OVERNIGHT"
    if t < _RTH_START:
        return "PRE_MARKET"
    if t < _RTH_END:
        return "RTH"
    if t < _AFTER_HOURS_END:
        return "AFTER_HOURS"
    # >= 20:00 ET: Friday closes for weekend; Mon-Thu enters overnight session
    return "CLOSED" if wd == 4 else "OVERNIGHT"


def in_continuous_session(now: datetime | None = None) -> bool:
    """是否处于美股常规连续交易时段 (RTH 09:30-16:00 ET, 工作日)。"""
    return current_us_session(now) == "RTH"


def in_extended_session(now: datetime | None = None) -> bool:
    """是否处于盘前或盘后扩展时段 (04:00-09:30 / 16:00-20:00 ET)。"""
    return current_us_session(now) in ("PRE_MARKET", "AFTER_HOURS")


def in_overnight_session(now: datetime | None = None) -> bool:
    """是否处于币安 24×5 夜盘时段 (20:00-04:00 ET)。"""
    return current_us_session(now) == "OVERNIGHT"


def trading_minutes_elapsed_from_dt(dt: datetime) -> float:
    """根据美东时间 datetime 计算常规盘当日已交易分钟数 (0~390)。

    - 开盘前 (< 09:30 ET) = 0.0
    - 常规盘 (09:30 - 16:00 ET) = 0 ~ 390
    - 收盘后 (>= 16:00 ET) = 390.0
    - 周末 = 390.0 (避免量比被折算成 0)
    """
    us_dt = _to_us_dt(dt)
    if us_dt.weekday() >= 5:
        return float(_TRADING_TOTAL_MINUTES)
    t = us_dt.time()
    if t < _RTH_START:
        return 0.0
    if t < _RTH_END:
        return (us_dt.hour * 60 + us_dt.minute - 9 * 60 - 30) + us_dt.second / 60.0
    return float(_TRADING_TOTAL_MINUTES)


def trading_minutes_elapsed() -> float:
    """当前已交易分钟数 (基于美东时间)。"""
    return trading_minutes_elapsed_from_dt(us_now())


def trading_minutes_elapsed_from_ts(ts_ms: int | float | None) -> float:
    """从毫秒级 Unix 时间戳计算美股常规盘已交易分钟数 (0~390)。"""
    if not ts_ms:
        return float(_TRADING_TOTAL_MINUTES)
    try:
        dt = datetime.fromtimestamp(int(ts_ms) / 1000.0, tz=US_TZ)
    except (ValueError, TypeError, OSError):
        return float(_TRADING_TOTAL_MINUTES)
    return trading_minutes_elapsed_from_dt(dt)
