"""美股本地仓库同步服务 — 一键同步美股精选池/指定标的日 K、复权因子、分钟线、维表与指标到本地 Parquet。

打通 USMarketProvider (yfinance + 币安) → DataStore/KlineRepository → 自选/策略/因子/回测闭环。
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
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
    "adj_factor_rows": 0,
    "minute_rows": 0,
    "enriched_rows": 0,
    "error": None,
}


def get_us_sync_status() -> dict[str, Any]:
    return dict(_LAST_SYNC)


def _get_repo_data_dir(repo: Any) -> Path | None:
    store = getattr(repo, "store", None)
    data_dir = getattr(store, "data_dir", None)
    if data_dir is not None:
        return Path(data_dir)
    return None


def _save_instruments_compat(repo: Any, inst_df: pl.DataFrame) -> None:
    if inst_df.is_empty():
        return
    if hasattr(repo, "save_instruments"):
        repo.save_instruments(inst_df)
        return
    data_dir = _get_repo_data_dir(repo)
    if data_dir is not None:
        out = data_dir / "instruments" / "instruments.parquet"
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".parquet.tmp")
        inst_df.write_parquet(tmp)
        tmp.replace(out)


def _save_daily_compat(repo: Any, daily_df: pl.DataFrame) -> None:
    if daily_df.is_empty():
        return
    if hasattr(repo, "append_daily"):
        repo.append_daily(daily_df)
    elif hasattr(repo, "save_daily"):
        repo.save_daily(daily_df)


def _save_index_daily_compat(repo: Any, idx_daily: pl.DataFrame) -> None:
    if idx_daily.is_empty():
        return
    if hasattr(repo, "append_index_daily"):
        repo.append_index_daily(idx_daily)
    elif hasattr(repo, "save_index_daily"):
        repo.save_index_daily(idx_daily)


def _save_enriched_compat(repo: Any, enriched_df: pl.DataFrame) -> None:
    if enriched_df.is_empty():
        return
    if hasattr(repo, "append_enriched"):
        repo.append_enriched(enriched_df)
    elif hasattr(repo, "save_enriched"):
        repo.save_enriched(enriched_df)


def _normalize_adj_factors_for_store(raw_adj: pl.DataFrame) -> pl.DataFrame:
    """将 USMarketProvider.get_adj_factors() 输出对齐为 (symbol, trade_date, ex_factor)。"""
    if raw_adj.is_empty():
        return pl.DataFrame()
    df = raw_adj
    if "trade_date" not in df.columns and "date" in df.columns:
        df = df.rename({"date": "trade_date"})
    if "ex_factor" not in df.columns and "adj_factor" in df.columns:
        df = df.rename({"adj_factor": "ex_factor"})
    needed = [c for c in ("symbol", "trade_date", "ex_factor") if c in df.columns]
    if len(needed) < 3:
        return pl.DataFrame()
    return df.select(
        pl.col("symbol").cast(pl.Utf8),
        pl.col("trade_date").cast(pl.Date),
        pl.col("ex_factor").cast(pl.Float64),
    ).drop_nulls()


def _iter_chunks(items: list[str], size: int = 40):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def sync_us_universe_to_repo(
    repo: Any,
    *,
    symbols: list[str] | None = None,
    preset: str = "core",
    days: int = 365,
    include_minute: bool = True,
    minute_freq: str = "5m",
) -> dict[str, Any]:
    """将美股维表、历史日 K、拆股分红复权因子、分钟 K 线与技术指标同步写入本地仓库。"""
    if not _SYNC_LOCK.acquire(blocking=False):
        return {"status": "busy", "message": "美股数据同步正在进行中", **_LAST_SYNC}

    _LAST_SYNC["running"] = True
    _LAST_SYNC["last_started_at"] = int(time.time() * 1000)
    _LAST_SYNC["error"] = None
    try:
        from app.data_providers.us_universes import get_us_preset_symbols

        provider = USMarketProvider()
        target_symbols = (
            [normalize_us_symbol(s) for s in symbols if s and s.strip()]
            if symbols
            else get_us_preset_symbols(preset)
        )
        # 确保四大美股宽基 ETF 也在同步清单中 (供回测基准 SPY 与指数/周期页使用)
        for idx_sym in US_CORE_INDEX_SYMBOLS:
            if idx_sym not in target_symbols:
                target_symbols.append(idx_sym)

        data_dir = _get_repo_data_dir(repo)

        # 1. 写入 instruments 维表与指数维表
        inst_df = provider.get_instruments("stock")
        _save_instruments_compat(repo, inst_df)
        idx_inst_df = provider.get_instruments("index")
        if not idx_inst_df.is_empty() and hasattr(repo, "save_index_instruments"):
            repo.save_index_instruments(idx_inst_df)

        # 2. 分批拉取日 K 历史数据 (每批 40 只，降低 yfinance 限流风险)
        end_dt = datetime.now()
        start_dt = end_dt - timedelta(days=max(30, int(days)))
        daily_parts: list[pl.DataFrame] = []
        for chunk in _iter_chunks(target_symbols, size=40):
            part = provider.get_daily(chunk, start_time=start_dt, end_time=end_dt)
            if not part.is_empty():
                daily_parts.append(part)
        daily_df = pl.concat(daily_parts, how="diagonal_relaxed") if daily_parts else pl.DataFrame()
        daily_rows = len(daily_df)

        # 3. 拉取并落盘拆股/分红复权因子 (供前复权计算)
        adj_factor_rows = 0
        factors_for_pipeline: pl.DataFrame | None = None
        try:
            raw_adj = provider.get_adj_factors(target_symbols, start_time=start_dt, end_time=end_dt)
            norm_adj = _normalize_adj_factors_for_store(raw_adj)
            if not norm_adj.is_empty():
                adj_factor_rows = len(norm_adj)
                factors_for_pipeline = norm_adj
                if data_dir is not None:
                    from app.services.kline_sync import _merge_adj_factor_store
                    _merge_adj_factor_store(data_dir / "adj_factor" / "all.parquet", norm_adj)
        except Exception as exc:  # noqa: BLE001
            logger.warning("US adj_factors sync warning: %s", exc)

        # 4. 落盘日 K、指数日 K 并计算前复权技术指标 (MA/MACD/RSI/KDJ/BOLL)
        enriched_rows = 0
        if not daily_df.is_empty():
            _save_daily_compat(repo, daily_df)

            idx_daily = daily_df.filter(pl.col("symbol").is_in(list(US_CORE_INDEX_SYMBOLS)))
            _save_index_daily_compat(repo, idx_daily)

            try:
                enriched_df = compute_enriched(
                    daily_df,
                    factors=factors_for_pipeline,
                    instruments=inst_df if not inst_df.is_empty() else None,
                )
                enriched_rows = len(enriched_df)
                _save_enriched_compat(repo, enriched_df)
            except Exception as exc:  # noqa: BLE001
                logger.warning("US enriched computation warning: %s", exc)

        # 5. 拉取并落盘近期分钟 K 线 (供个股分时图与盘中分析使用)
        minute_rows = 0
        if include_minute and data_dir is not None:
            try:
                # 避免单次同步过多标的导致 yfinance 限流，最多同步前 24 个核心/指定标的分钟线
                minute_targets = target_symbols[:24]
                minute_df = provider.get_minute(minute_targets, freq=minute_freq)
                if not minute_df.is_empty():
                    from app.services.kline_sync import _write_minute_partition
                    minute_rows = _write_minute_partition(minute_df, data_dir / "kline_minute")
            except Exception as exc:  # noqa: BLE001
                logger.warning("US minute kline sync warning: %s", exc)

        # 6. 刷新仓库视图与缓存
        if hasattr(repo, "refresh_index_views"):
            try:
                repo.refresh_index_views()
            except Exception as exc:  # noqa: BLE001
                logger.warning("repo.refresh_index_views warning: %s", exc)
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
            "adj_factor_rows": adj_factor_rows,
            "minute_rows": minute_rows,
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
