"""Binance Cryptocurrency (Spot & USDT-M Futures) historical kline fetcher with disk cache & data audit.

Design goals:
- Official Binance public market-data endpoints (no API key required for historical OHLCV).
- Global reachability: uses ``data-api.binance.vision`` for Spot (zero geo-block) and tries
  ``fapi.binance.com`` first for USDT-M Futures, with transparent fallback to
  ``data-api.binance.vision`` (explicitly recorded in ``data_audit``) when ``fapi.binance.com``
  returns HTTP 451/403 from restricted regions.
- Emits the exact 9 Quantclass OHLCV columns (``open``, ``high``, ``low``, ``close``, ``volume``,
  ``quote_volume``, ``trade_num``, ``taker_buy_base_asset_volume``,
  ``taker_buy_quote_asset_volume``) plus ``candle_begin_time``, ``symbol``, ``btc_close``,
  ``symbol_spot``, and ``symbol_swap``.
- Strictly NO ``bfill()`` lookahead bias.
"""
from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

USER_AGENT = "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"

SPOT_ENDPOINTS = [
    os.environ.get("BINANCE_SPOT_BASE_URL", "").strip() or "https://data-api.binance.vision",
    "https://api.binance.com",
]

FAPI_ENDPOINTS = [
    os.environ.get("BINANCE_FAPI_BASE_URL", "").strip() or "https://fapi.binance.com",
]

SUPPORTED_INTERVALS = {
    "1h": 3600_000,
    "4h": 4 * 3600_000,
    "1d": 24 * 3600_000,
}

# Curated liquid Binance USDT pairs (all have both Spot and USDT-M Perpetual contracts)
DEFAULT_CRYPTO_UNIVERSE: List[str] = [
    "BTC-USDT",
    "ETH-USDT",
    "BNB-USDT",
    "SOL-USDT",
    "XRP-USDT",
    "DOGE-USDT",
    "ADA-USDT",
    "AVAX-USDT",
    "LINK-USDT",
    "DOT-USDT",
    "SUI-USDT",
    "NEAR-USDT",
    "APT-USDT",
    "ARB-USDT",
    "OP-USDT",
    "UNI-USDT",
    "AAVE-USDT",
    "LTC-USDT",
    "BCH-USDT",
    "FIL-USDT",
    "INJ-USDT",
    "ATOM-USDT",
    "TRX-USDT",
    "TON-USDT",
]

CACHE_DIR = Path(__file__).resolve().parents[2] / "data_cache" / "binance_crypto"


def normalize_crypto_symbol(sym: str) -> str:
    """Normalize symbol to Quantclass hyphenated style, e.g. 'BTCUSDT' -> 'BTC-USDT'."""
    s = str(sym or "").strip().upper().replace("/", "-").replace("_", "-")
    if not s:
        return ""
    if "-" in s:
        return s
    for quote in ("USDT", "USDC", "FDUSD", "BUSD", "BTC", "ETH"):
        if s.endswith(quote) and len(s) > len(quote):
            return f"{s[:-len(quote)]}-{quote}"
    return f"{s}-USDT"


def to_binance_raw_symbol(sym: str) -> str:
    """Convert 'BTC-USDT' -> 'BTCUSDT'."""
    return normalize_crypto_symbol(sym).replace("-", "")


def _parse_date_ms(date_str: str, is_end: bool = False) -> int:
    s = str(date_str).strip()
    if len(s) == 10:
        dt = datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        if is_end:
            dt = dt + timedelta(days=1) - timedelta(milliseconds=1)
    else:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


_BLOCKED_BASE_URLS: set[str] = set()


_LOCAL_API_CFG_PATH = Path(__file__).resolve().parents[2] / "data_cache" / "binance_api_config.json"


def _get_saved_proxy_and_fapi() -> Tuple[str, Optional[str]]:
    proxy = os.environ.get("BINANCE_HTTP_PROXY", "").strip()
    fapi = os.environ.get("BINANCE_FAPI_BASE_URL", "").strip() or None
    if _LOCAL_API_CFG_PATH.exists():
        try:
            cfg = json.loads(_LOCAL_API_CFG_PATH.read_text(encoding="utf-8"))
            if isinstance(cfg, dict):
                if cfg.get("http_proxy"):
                    proxy = str(cfg["http_proxy"]).strip()
                if cfg.get("fapi_base_url"):
                    fapi = str(cfg["fapi_base_url"]).strip()
        except Exception:
            pass
    return proxy, fapi


import threading

_TLS_HTTP = threading.local()


def _get_httpx_client(proxy: str, timeout: float) -> Any:
    try:
        import httpx
    except ImportError:
        return None
    cached_proxy = getattr(_TLS_HTTP, "proxy", None)
    client = getattr(_TLS_HTTP, "client", None)
    if client is None or cached_proxy != proxy:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        kwargs: Dict[str, Any] = {
            "headers": {"User-Agent": USER_AGENT},
            "timeout": timeout,
            "limits": httpx.Limits(max_connections=16, max_keepalive_connections=8),
        }
        if proxy:
            kwargs["proxy"] = proxy
        client = httpx.Client(**kwargs)
        _TLS_HTTP.client = client
        _TLS_HTTP.proxy = proxy
    return client


def _http_get_json(url: str, timeout: float = 15.0, retries: int = 3) -> Any:
    proxy, _ = _get_saved_proxy_and_fapi()
    hx_client = _get_httpx_client(proxy, timeout)
    last_exc: Optional[Exception] = None

    for attempt in range(retries + 1):
        try:
            if hx_client is not None:
                resp = hx_client.get(url, timeout=timeout)
                if resp.status_code in (403, 451):
                    raise urllib.error.HTTPError(url, resp.status_code, f"HTTP {resp.status_code}", {}, None)
                resp.raise_for_status()
                return resp.json()
            opener = (
                urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
                if proxy
                else urllib.request.build_opener()
            )
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with opener.open(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (403, 451):
                raise
            last_exc = e
        except Exception as e:
            last_exc = e
        if attempt < retries:
            time.sleep(0.3 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


def _try_load_offline_ohlcv(
    offline_data_dir: Optional[str],
    q_symbol: str,
    market_type: str,
    start_date: str,
    end_date: str,
) -> Optional[pd.DataFrame]:
    """Load optional local Quantclass offline CSV/PKL history (supports delisted coins)."""
    if not offline_data_dir:
        return None
    root = Path(offline_data_dir).expanduser()
    if not root.exists() or not root.is_dir():
        return None
    raw_sym = to_binance_raw_symbol(q_symbol)
    candidates = [
        root / f"{q_symbol}.csv",
        root / f"{raw_sym}.csv",
        root / f"{q_symbol}.pkl",
        root / f"{raw_sym}.pkl",
    ]
    for p in candidates:
        if not p.exists():
            continue
        try:
            df = pd.read_pickle(p) if p.suffix == ".pkl" else pd.read_csv(p, skiprows=0)
            if "candle_begin_time" not in df.columns:
                continue
            df = df.copy()
            df["candle_begin_time"] = pd.to_datetime(df["candle_begin_time"], errors="coerce")
            df = df.dropna(subset=["candle_begin_time"])
            s0, s1 = pd.to_datetime(start_date), pd.to_datetime(end_date) + pd.Timedelta(days=1)
            df = df[(df["candle_begin_time"] >= s0) & (df["candle_begin_time"] < s1)]
            if df.empty:
                continue
            for col in ("open", "high", "low", "close", "volume"):
                if col in df.columns:
                    df[col] = pd.to_numeric(df[col], errors="coerce")
            if "quote_volume" not in df.columns:
                df["quote_volume"] = df["close"] * df["volume"]
            for col in ("trade_num", "taker_buy_base_asset_volume", "taker_buy_quote_asset_volume"):
                if col not in df.columns:
                    df[col] = 0.0
            df["symbol"] = q_symbol
            df["symbol_spot"] = q_symbol
            df["symbol_swap"] = q_symbol if market_type == "swap" else ""
            return df.drop_duplicates(subset=["candle_begin_time"]).sort_values("candle_begin_time").reset_index(drop=True)
        except Exception:
            continue
    return None


def fetch_funding_rate_series(
    symbol: str,
    start_date: str,
    end_date: str,
    use_cache: bool = True,
) -> Tuple[pd.Series, str]:
    """Fetch historical 8h USDT-M Futures funding rates from Binance FAPI (with disk cache).

    Returns ``(series_indexed_by_utc_naive_ts, source_label)`` where ``source_label`` is
    ``"binance_fapi_funding"`` when real data was fetched, or ``"model_estimate"`` if FAPI is blocked.
    """
    q_symbol = normalize_crypto_symbol(symbol)
    raw_symbol = to_binance_raw_symbol(q_symbol)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cpath = CACHE_DIR / f"funding_{raw_symbol}_{start_date[:10]}_{end_date[:10]}.pkl"
    if use_cache and cpath.exists():
        age_sec = time.time() - cpath.stat().st_mtime
        if age_sec < 12 * 3600:
            try:
                cached = pd.read_pickle(cpath)
                if isinstance(cached, dict) and "series" in cached:
                    return cached["series"], cached.get("source", "binance_fapi_funding")
            except Exception:
                pass

    _, saved_fapi = _get_saved_proxy_and_fapi()
    base_url = saved_fapi or FAPI_ENDPOINTS[0]
    if base_url in _BLOCKED_BASE_URLS:
        return pd.Series(dtype=float), "model_estimate"

    start_ms = _parse_date_ms(start_date, is_end=False)
    end_ms = _parse_date_ms(end_date, is_end=True)
    cursor = start_ms
    records: List[Tuple[pd.Timestamp, float]] = []
    pages = 0
    try:
        while cursor <= end_ms and pages < 8:
            qs = urllib.parse.urlencode(
                {"symbol": raw_symbol, "startTime": cursor, "endTime": end_ms, "limit": 1000}
            )
            url = f"{base_url.rstrip('/')}/fapi/v1/fundingRate?{qs}"
            batch = _http_get_json(url, timeout=8.0, retries=1)
            if not isinstance(batch, list) or not batch:
                break
            for item in batch:
                ts = pd.to_datetime(int(item["fundingTime"]), unit="ms", utc=True).tz_localize(None)
                records.append((ts, float(item["fundingRate"])))
            last_ms = int(batch[-1]["fundingTime"])
            if last_ms + 1 <= cursor or len(batch) < 1000:
                break
            cursor = last_ms + 1
            pages += 1
    except urllib.error.HTTPError as e:
        if e.code in (403, 451):
            _BLOCKED_BASE_URLS.add(base_url)
        return pd.Series(dtype=float), "model_estimate"
    except Exception:
        return pd.Series(dtype=float), "model_estimate"

    if not records:
        return pd.Series(dtype=float), "model_estimate"
    ser = pd.Series({ts: rate for ts, rate in records}).sort_index()
    if use_cache:
        try:
            pd.to_pickle({"series": ser, "source": "binance_fapi_funding"}, cpath)
        except Exception:
            pass
    return ser, "binance_fapi_funding"


def _fetch_klines_from_endpoint(
    base_url: str,
    path: str,
    raw_symbol: str,
    interval: str,
    start_ms: int,
    end_ms: int,
    limit: int = 1000,
    max_pages: int = 30,
) -> List[List[Any]]:
    step_ms = SUPPORTED_INTERVALS[interval]
    cursor = start_ms
    rows: List[List[Any]] = []
    pages = 0

    while cursor <= end_ms and pages < max_pages:
        qs = urllib.parse.urlencode(
            {
                "symbol": raw_symbol,
                "interval": interval,
                "startTime": cursor,
                "endTime": end_ms,
                "limit": limit,
            }
        )
        url = f"{base_url.rstrip('/')}{path}?{qs}"
        batch = _http_get_json(url, timeout=10.0)
        if not isinstance(batch, list) or not batch:
            break
        rows.extend(batch)
        last_open_ms = int(batch[-1][0])
        next_cursor = last_open_ms + step_ms
        if next_cursor <= cursor:
            break
        cursor = next_cursor
        pages += 1
        if len(batch) < limit:
            break
        # Tiny polite pause only when paginating multiple pages
        if pages > 1:
            time.sleep(0.03)
    return rows


def _raw_rows_to_df(rows: List[List[Any]], q_symbol: str, market_type: str) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    records = []
    for r in rows:
        try:
            records.append(
                {
                    "candle_begin_time": pd.to_datetime(int(r[0]), unit="ms", utc=True).tz_localize(None),
                    "open": float(r[1]),
                    "high": float(r[2]),
                    "low": float(r[3]),
                    "close": float(r[4]),
                    "volume": float(r[5]),
                    "quote_volume": float(r[7]),
                    "trade_num": float(r[8]),
                    "taker_buy_base_asset_volume": float(r[9]),
                    "taker_buy_quote_asset_volume": float(r[10]),
                }
            )
        except (IndexError, ValueError, TypeError):
            continue
    if not records:
        return pd.DataFrame()
    df = pd.DataFrame(records)
    df = df.drop_duplicates(subset=["candle_begin_time"]).sort_values("candle_begin_time").reset_index(drop=True)
    df["symbol"] = q_symbol
    # Populate symbol_spot & symbol_swap so Quantclass HoursSinceSpotAndSwap works natively
    df["symbol_spot"] = q_symbol
    df["symbol_swap"] = q_symbol if market_type == "swap" else ""
    return df


def _cache_path(market_type: str, raw_symbol: str, interval: str, start_date: str, end_date: str) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    safe_start = start_date[:10].replace(":", "-")
    safe_end = end_date[:10].replace(":", "-")
    return CACHE_DIR / f"{market_type}_{raw_symbol}_{interval}_{safe_start}_{safe_end}.pkl"


def fetch_single_crypto_ohlcv(
    symbol: str,
    interval: str = "1d",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    market_type: str = "swap",
    use_cache: bool = True,
    offline_data_dir: Optional[str] = None,
) -> Tuple[pd.DataFrame, str, Optional[str]]:
    """Fetch a single Binance crypto pair OHLCV DataFrame.

    Returns ``(df, source_used, warning_or_none)``.
    """
    if interval not in SUPPORTED_INTERVALS:
        raise ValueError(f"Unsupported interval '{interval}'. Supported: {list(SUPPORTED_INTERVALS.keys())}")

    q_symbol = normalize_crypto_symbol(symbol)
    raw_symbol = to_binance_raw_symbol(q_symbol)

    now_utc = datetime.now(timezone.utc)
    if not end_date:
        end_date = now_utc.strftime("%Y-%m-%d")
    if not start_date:
        default_days = 365 if interval == "1d" else (180 if interval == "4h" else 60)
        start_date = (now_utc - timedelta(days=default_days)).strftime("%Y-%m-%d")

    offline_df = _try_load_offline_ohlcv(offline_data_dir, q_symbol, market_type, start_date, end_date)
    if offline_df is not None and not offline_df.empty:
        return offline_df, "quantclass_offline_history", None

    cpath = _cache_path(market_type, raw_symbol, interval, start_date, end_date)
    if use_cache and cpath.exists():
        age_sec = time.time() - cpath.stat().st_mtime
        if age_sec < 6 * 3600:
            try:
                cached = pd.read_pickle(cpath)
                if isinstance(cached, dict) and "df" in cached:
                    return cached["df"], cached.get("source", "cache"), cached.get("warning")
            except Exception:
                pass

    start_ms = _parse_date_ms(start_date, is_end=False)
    end_ms = _parse_date_ms(end_date, is_end=True)

    # Guard pagination size so hourly requests over 3+ years don't hang
    max_pages = 25 if interval == "1h" else (20 if interval == "4h" else 10)

    attempts: List[Tuple[str, str, str]] = []
    if market_type == "swap":
        for ep in FAPI_ENDPOINTS:
            attempts.append((ep, "/fapi/v1/klines", "binance_fapi_usdtm"))
        for ep in SPOT_ENDPOINTS:
            attempts.append((ep, "/api/v3/klines", "binance_vision_spot_proxy_for_swap"))
    else:
        for ep in SPOT_ENDPOINTS:
            attempts.append((ep, "/api/v3/klines", "binance_spot"))

    last_err: Optional[str] = None
    for base_url, path, source_label in attempts:
        if base_url in _BLOCKED_BASE_URLS:
            continue
        try:
            rows = _fetch_klines_from_endpoint(
                base_url=base_url,
                path=path,
                raw_symbol=raw_symbol,
                interval=interval,
                start_ms=start_ms,
                end_ms=end_ms,
                limit=1000,
                max_pages=max_pages,
            )
            df = _raw_rows_to_df(rows, q_symbol=q_symbol, market_type=market_type)
            if not df.empty:
                warning = None
                if source_label == "binance_vision_spot_proxy_for_swap":
                    warning = "fapi.binance.com 在当前节点受限，已自动回退至官方 data-api.binance.vision 现货 K 线作为合约行情代理"
                if use_cache:
                    try:
                        pd.to_pickle({"df": df, "source": source_label, "warning": warning}, cpath)
                    except Exception:
                        pass
                return df, source_label, warning
        except urllib.error.HTTPError as e:
            if e.code in (403, 451):
                _BLOCKED_BASE_URLS.add(base_url)
            last_err = f"HTTP {e.code} from {base_url}"
            continue
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
            continue

    return pd.DataFrame(), "unavailable", f"{q_symbol} 获取失败 ({last_err})"


def fetch_crypto_ohlcv_bundle(
    symbols: List[str],
    interval: str = "1d",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    market_type: str = "swap",
    ensure_btc: bool = True,
    ensure_eth: bool = False,
    use_cache: bool = True,
    max_workers: int = 4,
    offline_data_dir: Optional[str] = None,
) -> Tuple[Dict[str, pd.DataFrame], Dict[str, Any]]:
    """Fetch a multi-symbol Binance crypto OHLCV bundle with BTC alignment and data_audit report.

    Never uses ``bfill()`` lookahead. Every returned DataFrame includes ``btc_close`` aligned
    strictly on ``candle_begin_time`` when ``ensure_btc=True``.
    """
    norm_symbols: List[str] = []
    seen = set()
    for s in symbols:
        ns = normalize_crypto_symbol(s)
        if ns and ns not in seen:
            norm_symbols.append(ns)
            seen.add(ns)

    fetch_list = list(norm_symbols)
    if ensure_btc and "BTC-USDT" not in seen:
        fetch_list.append("BTC-USDT")
        seen.add("BTC-USDT")
    if ensure_eth and "ETH-USDT" not in seen:
        fetch_list.append("ETH-USDT")
        seen.add("ETH-USDT")

    now_utc = datetime.now(timezone.utc)
    eff_end = end_date or now_utc.strftime("%Y-%m-%d")
    if start_date:
        eff_start = start_date
    else:
        default_days = 365 if interval == "1d" else (180 if interval == "4h" else 60)
        eff_start = (now_utc - timedelta(days=default_days)).strftime("%Y-%m-%d")

    raw_dfs: Dict[str, pd.DataFrame] = {}
    sources_used = set()
    warnings: List[str] = []
    seen_warnings = set()

    with ThreadPoolExecutor(max_workers=min(max_workers, max(1, len(fetch_list)))) as pool:
        fut_map = {
            pool.submit(
                fetch_single_crypto_ohlcv,
                sym,
                interval,
                eff_start,
                eff_end,
                market_type,
                use_cache,
                offline_data_dir,
            ): sym
            for sym in fetch_list
        }
        for fut in as_completed(fut_map):
            sym = fut_map[fut]
            try:
                df, src, warn = fut.result()
                if not df.empty:
                    raw_dfs[sym] = df
                    sources_used.add(src)
                if warn and warn not in seen_warnings:
                    warnings.append(warn)
                    seen_warnings.add(warn)
            except Exception as exc:
                msg = f"{sym} 拉取异常: {exc}"
                if msg not in seen_warnings:
                    warnings.append(msg)
                    seen_warnings.add(msg)

    # Align btc_close into every symbol dataframe (strict left join on timestamp, NO bfill)
    btc_series: Optional[pd.Series] = None
    if "BTC-USDT" in raw_dfs and not raw_dfs["BTC-USDT"].empty:
        btc_df = raw_dfs["BTC-USDT"][["candle_begin_time", "close"]].rename(columns={"close": "btc_close"})
        btc_series = btc_df.set_index("candle_begin_time")["btc_close"]

    panel: Dict[str, pd.DataFrame] = {}
    all_timestamps = set()
    for sym, df in raw_dfs.items():
        d = df.copy()
        if btc_series is not None:
            d["btc_close"] = d["candle_begin_time"].map(btc_series)
        else:
            d["btc_close"] = np.nan
        panel[sym] = d
        all_timestamps.update(d["candle_begin_time"].tolist())

    total_bars = len(all_timestamps)
    sorted_ts = sorted(all_timestamps)
    actual_start = sorted_ts[0].strftime("%Y-%m-%d %H:%M") if sorted_ts else None
    actual_end = sorted_ts[-1].strftime("%Y-%m-%d %H:%M") if sorted_ts else None

    coverage_by_symbol: Dict[str, float] = {}
    for sym in norm_symbols:
        if sym in panel and total_bars > 0:
            coverage_by_symbol[sym] = round(len(panel[sym]) / total_bars * 100.0, 2)
        else:
            coverage_by_symbol[sym] = 0.0

    missing_symbols = [s for s in norm_symbols if s not in panel]
    if missing_symbols:
        warnings.append(f"以下交易对未获取到行情数据: {', '.join(missing_symbols[:8])}")

    data_audit = {
        "market_type": market_type,
        "interval": interval,
        "sources": sorted(sources_used) if sources_used else ["unavailable"],
        "requested_start": eff_start,
        "requested_end": eff_end,
        "actual_start": actual_start,
        "actual_end": actual_end,
        "total_bars": total_bars,
        "symbols_requested": len(norm_symbols),
        "symbols_loaded": sum(1 for s in norm_symbols if s in panel),
        "btc_aligned": btc_series is not None,
        "no_lookahead_bfill": True,
        "survivorship_audit": {
            "includes_delisted": "quantclass_offline_history" in sources_used,
            "offline_data_dir": offline_data_dir or "",
            "note": (
                "已加载本地离线全量历史目录（可覆盖已退市币种，消除幸存者偏差）"
                if "quantclass_offline_history" in sources_used
                else "当前使用币安公开在市交易对 K 线，不含历史已退市币种（存在幸存者偏差；如需严格无偏差全量回测，可指定 Quantclass 本地离线历史目录）"
            ),
        },
        "coverage_by_symbol": coverage_by_symbol,
        "warnings": warnings,
    }
    return panel, data_audit
