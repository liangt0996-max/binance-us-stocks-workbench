"""美股本地仓库同步服务 — 一键同步美股精选池/指定标的日 K、维表与指标到本地 Parquet。

打通 USMarketProvider (yfinance + 币安) → DataStore/KlineRepository → 自选/策略/因子/回测闭环。
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Any

import polars as pl
from tivelo_market_us.rules import US_CORE_INDEX_SYMBOLS, normalize_us_symbol

from app.data_providers.us_market_provider import DEFAULT_US_UNIVERSE, USMarketProvider
from app.indicators.pipeline import compute_enriched

logger = logging.getLogger(__name__)

_SYNC_LOCK = threading.Lock()
_LAST_SYNC: dict[str, Any] = {
    "running": False,
    "last_started_at": None,
    "last_finished_at": None,
    "symbols_synced": 0,
    "daily_rows": 0,
    "enriched_rows": 0,
    "error": None,
}


def get_us_sync_status() -> dict[str, Any]:
    return dict(_LAST_SYNC)


def sync_us_universe_to_repo(
    repo: Any,
    *,
    symbols: list[str] | None = None,
    days: int = 365,
) -> dict[str, Any]:
    """将美股维表与历史日 K 同步写入本地仓库并计算技术指标 (MA/MACD/RSI/KDJ/BOLL)。"""
    if not _SYNC_LOCK.acquire(blocking=False):
        return {"status": "busy", "message": "美股数据同步正在进行中", **_LAST_SYNC}

    _LAST_SYNC["running"] = True
    _LAST_SYNC["last_started_at"] = int(time.time() * 1000)
    _LAST_SYNC["error"] = None
    try:
        provider = USMarketProvider()
        target_symbols = (
            [normalize_us_symbol(s) for s in symbols if s and s.strip()]
            if symbols
            else [r["symbol"] for r in DEFAULT_US_UNIVERSE]
        )
        # 确保四大美股宽基 ETF 也在同步清单中 (供回测基准 SPY 与指数页使用)
        for idx_sym in US_CORE_INDEX_SYMBOLS:
            if idx_sym not in target_symbols:
                target_symbols.append(idx_sym)

        # 1. 写入 instruments 维表
        inst_df = provider.get_instruments("stock")
        if not inst_df.is_empty() and hasattr(repo, "save_instruments"):
            repo.save_instruments(inst_df)
        idx_inst_df = provider.get_instruments("index")
        if not idx_inst_df.is_empty() and hasattr(repo, "save_index_instruments"):
            repo.save_index_instruments(idx_inst_df)

        # 2. 拉取日 K 历史数据
        end_dt = datetime.now()
        start_dt = end_dt - timedelta(days=max(30, int(days)))
        daily_df = provider.get_daily(target_symbols, start_time=start_dt, end_time=end_dt)
        daily_rows = len(daily_df)

        enriched_rows = 0
        if not daily_df.is_empty():
            if hasattr(repo, "save_daily"):
                repo.save_daily(daily_df)

            # 同步四大美股指数 ETF 到 index 独立表，供指数页和回测基准使用
            idx_daily = daily_df.filter(pl.col("symbol").is_in(list(US_CORE_INDEX_SYMBOLS)))
            if not idx_daily.is_empty() and hasattr(repo, "save_index_daily"):
                repo.save_index_daily(idx_daily)

            # 计算技术指标并落盘 enriched
            try:
                enriched_df = compute_enriched(daily_df, factors=None, instruments=inst_df if not inst_df.is_empty() else None)
                enriched_rows = len(enriched_df)
                if not enriched_df.is_empty() and hasattr(repo, "save_enriched"):
                    repo.save_enriched(enriched_df)
            except Exception as exc:  # noqa: BLE001
                logger.warning("US enriched computation warning: %s", exc)

            if hasattr(repo, "refresh_cache"):
                try:
                    repo.refresh_cache()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("repo.refresh_cache warning: %s", exc)

        _LAST_SYNC.update({
            "running": False,
            "last_finished_at": int(time.time() * 1000),
            "symbols_synced": len(target_symbols),
            "daily_rows": daily_rows,
            "enriched_rows": enriched_rows,
            "error": None,
        })
        return {"status": "ok", **_LAST_SYNC}
    except Exception as exc:  # noqa: BLE001
        logger.exception("US universe sync failed")
        _LAST_SYNC.update({
            "running": False,
            "last_finished_at": int(time.time() * 1000),
            "error": str(exc),
        })
        return {"status": "error", "error": str(exc), **_LAST_SYNC}
    finally:
        _SYNC_LOCK.release()
