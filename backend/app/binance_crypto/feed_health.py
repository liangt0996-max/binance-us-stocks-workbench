"""Multi-Source Crypto Data Feed Health Monitor.

Reports cache freshness, record coverage, and optional live connectivity latency across all
five external data sources powering the workbench:
1. Binance (FAPI / Spot Vision)
2. Gate.io (USDT Perpetual / Spot Listings)
3. OKX (SPOT / SWAP Listings & Tickers)
4. DefiLlama (Public Token Unlock Calendar)
5. CoinGecko (Circulating Supply & Market Cap)
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .crypto_client import get_crypto_live_status
from .proxy_detect import detect_system_proxy
from .token_unlock_data import (
    CACHE_DIR,
    LIVE_LISTINGS_CACHE_PATH,
    SPOT_BASES_CACHE_PATH,
    SUPPLY_CACHE_PATH,
    UNLOCK_EVENTS_CACHE_PATH,
    UNLOCK_PROTOCOLS_CACHE_PATH,
    USER_AGENT,
)

ALL_SWAPS_CACHE_PATH = CACHE_DIR / "all_active_swap_symbols.json"


def _read_cache_meta(path: Path, count_key: Optional[str] = None) -> Dict[str, Any]:
    if not path.exists():
        return {"cached": False, "age_minutes": None, "count": 0}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        ts = float(raw.get("fetched_at") or path.stat().st_mtime) if isinstance(raw, dict) else path.stat().st_mtime
        age_min = round(max(0.0, (time.time() - ts) / 60.0), 1)
        cnt = 0
        if isinstance(raw, dict):
            if count_key and count_key in raw:
                val = raw[count_key]
                cnt = len(val) if isinstance(val, (list, dict)) else 0
            else:
                cnt = len(raw)
        elif isinstance(raw, list):
            cnt = len(raw)
        return {"cached": True, "age_minutes": age_min, "count": cnt}
    except Exception:
        return {"cached": False, "age_minutes": None, "count": 0}


def _probe_url(url: str, timeout: float = 3.5) -> Dict[str, Any]:
    t0 = time.time()
    try:
        import httpx
        with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=timeout) as client:
            resp = client.get(url)
            ms = int((time.time() - t0) * 1000)
            ok = 200 <= resp.status_code < 300
            return {
                "reachable": ok,
                "http_status": resp.status_code,
                "latency_ms": ms,
                "note": "直连正常" if ok else f"HTTP {resp.status_code}（可走代理/备用源）",
            }
    except Exception as exc:
        ms = int((time.time() - t0) * 1000)
        return {
            "reachable": False,
            "http_status": None,
            "latency_ms": ms,
            "note": str(exc)[:80],
        }


def get_data_feed_health(active_probe: bool = False) -> Dict[str, Any]:
    """Return health snapshot for all 5 external crypto data feeds."""
    spot_meta = _read_cache_meta(SPOT_BASES_CACHE_PATH, "bases")
    swaps_meta = _read_cache_meta(ALL_SWAPS_CACHE_PATH, "symbols")
    listings_meta = _read_cache_meta(LIVE_LISTINGS_CACHE_PATH, "listings")
    unlock_list_meta = _read_cache_meta(UNLOCK_PROTOCOLS_CACHE_PATH, "slugs")
    unlock_ev_meta = _read_cache_meta(UNLOCK_EVENTS_CACHE_PATH)
    supply_meta = _read_cache_meta(SUPPLY_CACHE_PATH, "coins")

    live_st = get_crypto_live_status()
    fapi_base = str(live_st.get("fapi_base_url") or "https://fapi.binance.com").rstrip("/")

    probes: Dict[str, Dict[str, Any]] = {}
    if active_probe:
        targets = {
            "binance_vision": "https://data-api.binance.vision/api/v3/ping",
            "binance_fapi": f"{fapi_base}/fapi/v1/ping",
            "gate": "https://api.gateio.ws/api/v4/spot/time",
            "okx": "https://www.okx.com/api/v5/public/time",
            "defillama": "https://defillama-datasets.llama.fi/emissionsProtocolsList",
            "coingecko": "https://api.coingecko.com/api/v3/ping",
        }
        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = {k: ex.submit(_probe_url, u, 3.5) for k, u in targets.items()}
            for k, f in futs.items():
                try:
                    probes[k] = f.result()
                except Exception as exc:
                    probes[k] = {"reachable": False, "http_status": None, "latency_ms": None, "note": str(exc)[:60]}

    def _status_from(probe_key: Optional[str], cache_meta: Dict[str, Any], stale_min: float = 360.0) -> str:
        if active_probe and probe_key and probe_key in probes:
            if probes[probe_key].get("reachable"):
                return "ok"
            return "degraded" if cache_meta.get("cached") else "offline"
        if cache_meta.get("cached"):
            age = cache_meta.get("age_minutes")
            if age is not None and age <= stale_min:
                return "ok"
            return "degraded"
        return "idle"

    binance_status = _status_from("binance_vision", spot_meta, 360.0)
    if active_probe and probes.get("binance_vision", {}).get("reachable") and not probes.get("binance_fapi", {}).get("reachable"):
        binance_status = "degraded"

    feeds: List[Dict[str, Any]] = [
        {
            "id": "binance",
            "name": "Binance 现货/永续",
            "role": "本所现货标记 + K线/实盘",
            "status": binance_status,
            "cache_age_minutes": spot_meta["age_minutes"],
            "records": spot_meta["count"],
            "latency_ms": (probes.get("binance_vision") or {}).get("latency_ms"),
            "detail": (
                f"Spot Vision OK / FAPI {(probes.get('binance_fapi') or {}).get('http_status') or '待代理'}"
                if active_probe
                else f"现货库 {spot_meta['count']} 币"
            ),
        },
        {
            "id": "gate",
            "name": "Gate.io 永续/新币",
            "role": "全市场永续池 + 75107 上线源",
            "status": _status_from("gate", swaps_meta, 360.0),
            "cache_age_minutes": swaps_meta["age_minutes"],
            "records": swaps_meta["count"],
            "latency_ms": (probes.get("gate") or {}).get("latency_ms"),
            "detail": f"活跃永续池 {swaps_meta['count']} 币",
        },
        {
            "id": "okx",
            "name": "OKX SPOT/SWAP",
            "role": "75107 外所新币 + 备用永续源",
            "status": _status_from("okx", listings_meta, 360.0),
            "cache_age_minutes": listings_meta["age_minutes"],
            "records": listings_meta["count"],
            "latency_ms": (probes.get("okx") or {}).get("latency_ms"),
            "detail": f"外所新币库 {listings_meta['count']} 币",
        },
        {
            "id": "defillama",
            "name": "DefiLlama 解锁日历",
            "role": "93514 代币解锁事件源",
            "status": _status_from("defillama", unlock_list_meta, 1440.0),
            "cache_age_minutes": unlock_list_meta["age_minutes"],
            "records": unlock_list_meta["count"],
            "latency_ms": (probes.get("defillama") or {}).get("latency_ms"),
            "detail": f"{unlock_list_meta['count']} 协议 / 已缓存 {unlock_ev_meta['count']} 份日历",
        },
        {
            "id": "coingecko",
            "name": "CoinGecko 流通量",
            "role": "93514 流通量增发 + 94598 市值",
            "status": _status_from("coingecko", supply_meta, 360.0),
            "cache_age_minutes": supply_meta["age_minutes"],
            "records": supply_meta["count"],
            "latency_ms": (probes.get("coingecko") or {}).get("latency_ms"),
            "detail": f"市值/流通量库 {supply_meta['count']} 币",
        },
    ]

    ok_cnt = sum(1 for f in feeds if f["status"] == "ok")
    return {
        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "active_probe": active_probe,
        "healthy_count": ok_cnt,
        "total_count": len(feeds),
        "proxy": detect_system_proxy(),
        "feeds": feeds,
    }
