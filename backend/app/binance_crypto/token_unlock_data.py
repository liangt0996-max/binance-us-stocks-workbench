"""Public Token Unlock Calendar, Binance Spot Flag & CoinGecko Circulating Supply Provider.

Powers Quantclass Post 93514 (07_93514_代币解锁事件):
1. Binance Spot Base-Coin Registry (``本所现货标记``: 1 = Spot+Swap, 0 = Perp-only)
   - Source: ``https://data-api.binance.vision/api/v3/ticker/price`` (free, keyless, 6h cache).
2. DefiLlama Public Token Unlock Calendar (``TokenUnlockEvent``)
   - Source: ``https://defillama-datasets.llama.fi/emissionsProtocolsList`` (367 protocols)
     and ``https://defillama-datasets.llama.fi/emissions/{slug}`` (free, keyless, gzip, 12h cache).
   - Provides full historical + upcoming unlock timestamps, token amounts, unlock type,
     and unlock scale relative to circulating supply (``unlock_tokens / circulating_supply``).
3. CoinGecko Circulating Supply Snapshot History (``流通量增加事件``)
   - Source: ``https://api.coingecko.com/api/v3/coins/markets`` (free, keyless, 6h cache)
     with persistent daily history ledger so 24h circulating-supply delta is tracked online.
"""
from __future__ import annotations

import gzip
import json
import logging
import ssl
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (compatible; Google-Agent; "
    "+https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
)

CACHE_DIR = Path(__file__).resolve().parents[2] / "data_cache" / "crypto"
SPOT_BASES_CACHE_PATH = CACHE_DIR / "binance_spot_bases.json"
SUPPLY_CACHE_PATH = CACHE_DIR / "coingecko_supply_cache.json"
SUPPLY_HISTORY_PATH = CACHE_DIR / "coingecko_supply_history.json"
UNLOCK_PROTOCOLS_CACHE_PATH = CACHE_DIR / "defillama_unlock_protocols.json"
UNLOCK_EVENTS_CACHE_PATH = CACHE_DIR / "defillama_unlock_events_cache.json"
LIVE_LISTINGS_CACHE_PATH = CACHE_DIR / "other_market_listings_live.json"

_SPOT_TTL_SECONDS = 6 * 3600
_SUPPLY_TTL_SECONDS = 6 * 3600
_UNLOCK_LIST_TTL_SECONDS = 24 * 3600
_UNLOCK_EVENT_TTL_SECONDS = 12 * 3600
_LIVE_LISTINGS_TTL_SECONDS = 6 * 3600

_SPOT_MEM: Tuple[float, Set[str]] = (0.0, set())
_SUPPLY_MEM: Tuple[float, Dict[str, Dict[str, Any]]] = (0.0, {})
_UNLOCK_LIST_MEM: Tuple[float, List[str]] = (0.0, [])
_UNLOCK_EVENTS_MEM: Dict[str, Dict[str, Any]] = {}
_LIVE_LISTINGS_MEM: Tuple[float, Dict[str, float]] = (0.0, {})

# Explicit mapping from common perpetual base coins -> DefiLlama emissions slug(s)
_BASE_TO_DEFILLAMA_SLUGS: Dict[str, List[str]] = {
    "ARB": ["arbitrum-foundation", "arbitrum"],
    "OP": ["optimism-foundation", "optimism"],
    "STRK": ["starknet-bridge", "starknet"],
    "SUI": ["sui-foundation", "sui"],
    "APT": ["aptos"],
    "ENA": ["ethena"],
    "ONDO": ["ondo-finance", "ondo"],
    "ZK": ["zksync-era", "zksync"],
    "WLD": ["worldcoin"],
    "TIA": ["celestia"],
    "EIGEN": ["eigencloud", "eigenlayer"],
    "ZRO": ["layerzero"],
    "JUP": ["jupiter"],
    "PYTH": ["pyth"],
    "JTO": ["jito"],
    "DYDX": ["dydx"],
    "SEI": ["sei"],
    "MOVE": ["movement"],
    "HYPE": ["hyperliquid"],
    "BERA": ["berachain"],
    "KAITO": ["kaito"],
    "VIRTUAL": ["virtuals-protocol"],
    "ASTER": ["aster"],
    "IMX": ["immutable", "immutable-x"],
    "W": ["wormhole"],
    "ALT": ["altlayer"],
    "MANTA": ["manta-network"],
    "AEVO": ["aevo"],
    "SAGA": ["saga"],
    "OMNI": ["omni-network"],
    "IO": ["io-net"],
    "SCR": ["scroll"],
    "TAIKO": ["taiko"],
    "PENGU": ["pudgy-penguins"],
    "USUAL": ["usual"],
    "BIO": ["bio-protocol"],
    "IP": ["story"],
    "PLUME": ["plume"],
    "WAL": ["walrus"],
    "INIT": ["initia"],
    "BABY": ["babylon"],
    "SIGN": ["sign"],
    "SOPH": ["sophon"],
    "RESOLV": ["resolv"],
    "SAHARA": ["sahara"],
    "ERA": ["caldera"],
    "PROVE": ["succinct"],
    "SOMI": ["somnia"],
    "LINEA": ["linea"],
    "MON": ["monad"],
    "DRIFT": ["drift"],
    "KMNO": ["kamino"],
    "LISTA": ["lista-dao"],
    "EUL": ["euler"],
    "HFT": ["hashflow"],
    "IOTA": ["iota"],
    "AVAX": ["avalanche"],
    "SOL": ["solana"],
    "NEAR": ["near"],
    "DOT": ["polkadot"],
    "ATOM": ["cosmos"],
    "FIL": ["filecoin"],
    "ICP": ["internet-computer"],
    "STX": ["stacks"],
    "INJ": ["injective"],
    "RNDR": ["render"],
    "RENDER": ["render"],
    "FET": ["fetch-ai"],
    "TAO": ["bittensor"],
    "PENDLE": ["pendle"],
    "GMX": ["gmx"],
    "LDO": ["lido"],
    "CRV": ["curve-dao"],
    "UNI": ["uniswap"],
    "AAVE": ["aave"],
    "LINK": ["chainlink"],
    "MKR": ["maker"],
    "SNX": ["synthetix"],
    "COMP": ["compound"],
    "SUSHI": ["sushi"],
    "1INCH": ["1inch"],
    "ENS": ["ens"],
    "BLUR": ["blur"],
    "APE": ["apecoin"],
    "SAND": ["the-sandbox"],
    "MANA": ["decentraland"],
    "AXS": ["axie-infinity"],
    "GALA": ["gala"],
    "CHZ": ["chiliz"],
    "FLOW": ["flow"],
    "EGLD": ["multiversx"],
    "MINA": ["mina"],
    "CFX": ["conflux"],
    "ASTR": ["astar"],
    "GLMR": ["moonbeam"],
    "ROSE": ["oasis-network"],
    "KAVA": ["kava"],
    "OSMO": ["osmosis"],
    "AKT": ["akash"],
    "DYM": ["dymension"],
    "PIXEL": ["pixels"],
    "PORTAL": ["portal"],
    "ETHFI": ["ether.fi", "etherfi"],
    "REZ": ["renzo"],
    "BB": ["bouncebit"],
    "NOT": ["notcoin"],
    "LISTA": ["lista-dao"],
    "ZETA": ["zetachain"],
    "STRK": ["starknet-bridge", "starknet"],
    "ACE": ["fusionist"],
    "NFP": ["nfprompt"],
    "AI": ["sleepless-ai"],
    "XAI": ["xai"],
    "MNT": ["mantle"],
    "METIS": ["metis"],
    "AR": ["arweave"],
    "GRT": ["the-graph"],
    "OCEAN": ["ocean-protocol"],
    "AGIX": ["singularitynet"],
    "WOO": ["woo-network"],
    "SSV": ["ssv-network"],
    "RPL": ["rocket-pool"],
    "FXS": ["frax-share"],
    "CVX": ["convex-finance"],
    "BAL": ["balancer"],
    "YFI": ["yearn-finance"],
    "PERP": ["perpetual-protocol"],
    "RDNT": ["radiant"],
    "MAGIC": ["treasure"],
    "JOE": ["trader-joe"],
    "CAKE": ["pancakeswap"],
    "XVS": ["venus"],
    "TON": ["ton"],
    "TRX": ["tron"],
    "ADA": ["cardano"],
    "XRP": ["ripple"],
    "DOGE": ["dogecoin"],
    "SHIB": ["shiba-inu"],
    "PEPE": ["pepe"],
    "FLOKI": ["floki"],
    "BONK": ["bonk"],
    "WIF": ["dogwifhat"],
    "BOME": ["book-of-meme"],
    "MEW": ["cat-in-a-dogs-world"],
    "POPCAT": ["popcat"],
    "TRUMP": ["official-trump"],
    "MELANIA": ["melania-meme"],
    "FARTCOIN": ["fartcoin"],
    "AI16Z": ["ai16z"],
    "GRASS": ["grass"],
    "MORPHO": ["morpho"],
    "SAFE": ["safe"],
    "COW": ["cow-protocol"],
    "ACX": ["across"],
    "ORCA": ["orca"],
    "RAY": ["raydium"],
    "TNSR": ["tensor"],
    "CLOUD": ["sanctum"],
    "DBR": ["debridge"],
    "DEEP": ["deepbook"],
    "BLUE": ["bluefin"],
    "CETUS": ["cetus"],
    "NAVX": ["navi-protocol"],
    "SCA": ["scallop"],
    "SEND": ["suilend-protocol"],
    "PUMP": ["pump-fun", "pump"],
    "WLFI": ["world-liberty-financial"],
    "2Z": ["doublezero"],
}


def normalize_base_symbol(symbol: str) -> str:
    s = str(symbol or "").strip().upper().replace("/", "-").replace("_", "-")
    base = s.split("-")[0]
    if base.endswith("USDT") and len(base) > 4:
        base = base[:-4]
    for prefix in ("1000000", "100000", "10000", "1000", "1M"):
        if base.startswith(prefix) and len(base) > len(prefix):
            base = base[len(prefix):]
            break
    if base == "GRAM":
        base = "TON"
    return base


def _http_get_json(url: str, timeout: float = 15.0, retries: int = 2) -> Any:
    ctx = ssl.create_default_context()
    last_exc: Optional[Exception] = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
                "Accept-Encoding": "gzip",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw.decode("utf-8", errors="replace"))
        except Exception as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(0.35 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


def fetch_binance_spot_bases(force_refresh: bool = False) -> Set[str]:
    """Return the set of base coins that currently have a Binance Spot pair (USDT/FDUSD/USDC/BTC)."""
    global _SPOT_MEM
    now = time.time()
    ts_mem, mem_set = _SPOT_MEM
    if not force_refresh and mem_set and (now - ts_mem) < _SPOT_TTL_SECONDS:
        return mem_set

    if not force_refresh and SPOT_BASES_CACHE_PATH.exists():
        try:
            cached = json.loads(SPOT_BASES_CACHE_PATH.read_text(encoding="utf-8"))
            c_ts = float(cached.get("fetched_at") or 0.0)
            c_bases = {str(x).upper() for x in (cached.get("bases") or []) if x}
            if c_bases and (now - c_ts) < _SPOT_TTL_SECONDS:
                _SPOT_MEM = (c_ts, c_bases)
                return c_bases
        except Exception:
            pass

    bases: Set[str] = set()
    try:
        rows = _http_get_json("https://data-api.binance.vision/api/v3/ticker/price", timeout=10.0)
        if isinstance(rows, list):
            for row in rows:
                sym = str(row.get("symbol") or "").upper()
                for quote in ("USDT", "USDC", "FDUSD"):
                    if sym.endswith(quote) and len(sym) > len(quote):
                        bases.add(sym[:-len(quote)])
                        break
    except Exception as exc:
        logger.debug("Binance spot bases fetch failed: %s", exc)

    if bases:
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            SPOT_BASES_CACHE_PATH.write_text(
                json.dumps({"fetched_at": now, "bases": sorted(bases)}, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass
        _SPOT_MEM = (now, bases)
        return bases

    # Stale cache fallback
    if SPOT_BASES_CACHE_PATH.exists():
        try:
            cached = json.loads(SPOT_BASES_CACHE_PATH.read_text(encoding="utf-8"))
            c_bases = {str(x).upper() for x in (cached.get("bases") or []) if x}
            if c_bases:
                _SPOT_MEM = (now - _SPOT_TTL_SECONDS + 300, c_bases)
                return c_bases
        except Exception:
            pass

    return set()


def fetch_coingecko_supply_map(force_refresh: bool = False) -> Dict[str, Dict[str, Any]]:
    """Fetch CoinGecko top-500 coins: ``base -> {gecko_id, circulating_supply, total_supply, market_cap}``.

    Also persists a daily snapshot to ``coingecko_supply_history.json`` so 24h circulating-supply
    changes can be computed cleanly for 07_93514 ``流通量增加事件``.
    """
    global _SUPPLY_MEM
    now = time.time()
    ts_mem, mem_map = _SUPPLY_MEM
    if not force_refresh and mem_map and (now - ts_mem) < _SUPPLY_TTL_SECONDS:
        return mem_map

    if not force_refresh and SUPPLY_CACHE_PATH.exists():
        try:
            cached = json.loads(SUPPLY_CACHE_PATH.read_text(encoding="utf-8"))
            c_ts = float(cached.get("fetched_at") or 0.0)
            c_map = cached.get("coins") or {}
            if isinstance(c_map, dict) and c_map and (now - c_ts) < _SUPPLY_TTL_SECONDS:
                _SUPPLY_MEM = (c_ts, c_map)
                return c_map
        except Exception:
            pass

    coins: Dict[str, Dict[str, Any]] = {}
    for page in (1, 2):
        url = (
            "https://api.coingecko.com/api/v3/coins/markets"
            f"?vs_currency=usd&order=market_cap_desc&per_page=250&page={page}&sparkline=false"
        )
        try:
            rows = _http_get_json(url, timeout=10.0, retries=1)
            if isinstance(rows, list):
                for row in rows:
                    sym = str(row.get("symbol") or "").strip().upper()
                    gid = str(row.get("id") or "").strip().lower()
                    if not sym or sym in coins:
                        continue
                    cs = row.get("circulating_supply")
                    ts = row.get("total_supply")
                    mc = row.get("market_cap")
                    coins[sym] = {
                        "gecko_id": gid,
                        "circulating_supply": float(cs) if cs is not None else None,
                        "total_supply": float(ts) if ts is not None else None,
                        "market_cap": float(mc) if mc is not None else None,
                    }
        except Exception as exc:
            logger.debug("CoinGecko supply page %s failed: %s", page, exc)
            break

    if coins:
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            SUPPLY_CACHE_PATH.write_text(
                json.dumps({"fetched_at": now, "coins": coins}, ensure_ascii=False),
                encoding="utf-8",
            )
            _record_daily_supply_snapshot(coins)
        except Exception:
            pass
        _SUPPLY_MEM = (now, coins)
        return coins

    if SUPPLY_CACHE_PATH.exists():
        try:
            cached = json.loads(SUPPLY_CACHE_PATH.read_text(encoding="utf-8"))
            c_map = cached.get("coins") or {}
            if isinstance(c_map, dict) and c_map:
                _SUPPLY_MEM = (now - _SUPPLY_TTL_SECONDS + 300, c_map)
                return c_map
        except Exception:
            pass
    return {}


def _record_daily_supply_snapshot(coins: Dict[str, Dict[str, Any]]) -> None:
    day_key = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    history: Dict[str, Dict[str, float]] = {}
    if SUPPLY_HISTORY_PATH.exists():
        try:
            raw = json.loads(SUPPLY_HISTORY_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                history = raw
        except Exception:
            history = {}

    snap = {
        sym: float(info["circulating_supply"])
        for sym, info in coins.items()
        if info.get("circulating_supply") is not None and float(info["circulating_supply"]) > 0
    }
    if snap:
        history[day_key] = snap
        # Retain last 90 days of daily snapshots
        sorted_days = sorted(history.keys())[-90:]
        trimmed = {d: history[d] for d in sorted_days}
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        SUPPLY_HISTORY_PATH.write_text(json.dumps(trimmed, ensure_ascii=False), encoding="utf-8")


def load_supply_history_series(base_coin: str) -> pd.Series:
    """Return a UTC-naive daily DatetimeIndex Series of recorded ``circulating_supply`` snapshots."""
    if not SUPPLY_HISTORY_PATH.exists():
        return pd.Series(dtype=float)
    try:
        raw = json.loads(SUPPLY_HISTORY_PATH.read_text(encoding="utf-8"))
    except Exception:
        return pd.Series(dtype=float)
    if not isinstance(raw, dict):
        return pd.Series(dtype=float)
    b = normalize_base_symbol(base_coin)
    pts: Dict[pd.Timestamp, float] = {}
    for day_str, day_map in raw.items():
        if isinstance(day_map, dict) and b in day_map:
            try:
                pts[pd.Timestamp(day_str)] = float(day_map[b])
            except Exception:
                pass
    if not pts:
        return pd.Series(dtype=float)
    return pd.Series(pts).sort_index()


def fetch_defillama_protocol_list(force_refresh: bool = False) -> List[str]:
    """Fetch the full list of ~367 DefiLlama emission/unlock protocol slugs."""
    global _UNLOCK_LIST_MEM
    now = time.time()
    ts_mem, mem_list = _UNLOCK_LIST_MEM
    if not force_refresh and mem_list and (now - ts_mem) < _UNLOCK_LIST_TTL_SECONDS:
        return mem_list

    if not force_refresh and UNLOCK_PROTOCOLS_CACHE_PATH.exists():
        try:
            cached = json.loads(UNLOCK_PROTOCOLS_CACHE_PATH.read_text(encoding="utf-8"))
            c_ts = float(cached.get("fetched_at") or 0.0)
            c_list = [str(x) for x in (cached.get("slugs") or []) if x]
            if c_list and (now - c_ts) < _UNLOCK_LIST_TTL_SECONDS:
                _UNLOCK_LIST_MEM = (c_ts, c_list)
                return c_list
        except Exception:
            pass

    try:
        slugs = _http_get_json("https://defillama-datasets.llama.fi/emissionsProtocolsList", timeout=15.0)
        if isinstance(slugs, list) and slugs:
            clean = [str(s).strip() for s in slugs if str(s).strip()]
            try:
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                UNLOCK_PROTOCOLS_CACHE_PATH.write_text(
                    json.dumps({"fetched_at": now, "slugs": clean}, ensure_ascii=False),
                    encoding="utf-8",
                )
            except Exception:
                pass
            _UNLOCK_LIST_MEM = (now, clean)
            return clean
    except Exception as exc:
        logger.debug("DefiLlama emissionsProtocolsList fetch failed: %s", exc)

    if UNLOCK_PROTOCOLS_CACHE_PATH.exists():
        try:
            cached = json.loads(UNLOCK_PROTOCOLS_CACHE_PATH.read_text(encoding="utf-8"))
            c_list = [str(x) for x in (cached.get("slugs") or []) if x]
            if c_list:
                return c_list
        except Exception:
            pass
    return []


def _resolve_slug_for_base(
    base: str,
    slug_set: Set[str],
    supply_map: Dict[str, Dict[str, Any]],
) -> Optional[str]:
    b = normalize_base_symbol(base)
    if not b:
        return None
    # 1. Explicit curated mapping
    for cand in _BASE_TO_DEFILLAMA_SLUGS.get(b, []):
        if cand in slug_set:
            return cand
    # 2. CoinGecko gecko_id match
    cg_info = supply_map.get(b) or {}
    gid = str(cg_info.get("gecko_id") or "").strip().lower()
    if gid:
        if gid in slug_set:
            return gid
        for suffix in ("-foundation", "-protocol", "-network", "-dao", "-finance", "-bridge"):
            if f"{gid}{suffix}" in slug_set:
                return f"{gid}{suffix}"
    # 3. Direct lowercase base symbol match
    bl = b.lower()
    if bl in slug_set:
        return bl
    for suffix in ("-foundation", "-protocol", "-network", "-dao", "-finance"):
        if f"{bl}{suffix}" in slug_set:
            return f"{bl}{suffix}"
    return None


def _load_unlock_events_disk_cache() -> Dict[str, Dict[str, Any]]:
    global _UNLOCK_EVENTS_MEM
    if _UNLOCK_EVENTS_MEM:
        return _UNLOCK_EVENTS_MEM
    if UNLOCK_EVENTS_CACHE_PATH.exists():
        try:
            raw = json.loads(UNLOCK_EVENTS_CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                _UNLOCK_EVENTS_MEM = raw
                return _UNLOCK_EVENTS_MEM
        except Exception:
            pass
    return {}


def _save_unlock_events_disk_cache(cache: Dict[str, Dict[str, Any]]) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        UNLOCK_EVENTS_CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _fetch_single_protocol_unlocks(slug: str, circ_supply: Optional[float]) -> Optional[Dict[str, Any]]:
    try:
        d = _http_get_json(f"https://defillama-datasets.llama.fi/emissions/{slug}", timeout=20.0, retries=2)
        if isinstance(d, str):
            d = json.loads(d)
        body = d.get("body", d) if isinstance(d, dict) else {}
        if isinstance(body, str):
            body = json.loads(body)
        if not isinstance(body, dict):
            return None

        meta = body.get("metadata") or {}
        raw_events = meta.get("events") or []
        supply_metrics = body.get("supplyMetrics") or {}
        denom = float(circ_supply) if (circ_supply is not None and float(circ_supply) > 0) else 0.0
        if denom <= 0:
            adj = supply_metrics.get("adjustedSupply") or supply_metrics.get("maxSupply")
            if adj is not None and float(adj) > 0:
                denom = float(adj)

        # Aggregate unlock tokens by timestamp (same hour/timestamp merged)
        by_ts: Dict[int, Dict[str, Any]] = {}
        for ev in raw_events:
            ts = ev.get("timestamp")
            if ts is None:
                continue
            try:
                ts_int = int(float(ts))
            except Exception:
                continue
            toks_raw = ev.get("noOfTokens") or []
            toks = 0.0
            if isinstance(toks_raw, (list, tuple)):
                for v in toks_raw:
                    try:
                        fv = float(v)
                        if np.isfinite(fv) and fv > 0:
                            toks += fv
                    except Exception:
                        pass
            elif isinstance(toks_raw, (int, float)) and np.isfinite(toks_raw) and toks_raw > 0:
                toks = float(toks_raw)
            if toks <= 0:
                continue

            entry = by_ts.get(ts_int)
            if entry is None:
                by_ts[ts_int] = {
                    "timestamp": ts_int,
                    "tokens": toks,
                    "unlock_type": str(ev.get("unlockType") or "cliff"),
                    "category": str(ev.get("category") or ""),
                }
            else:
                entry["tokens"] += toks
                cat = str(ev.get("category") or "")
                if cat and cat not in entry["category"]:
                    entry["category"] = f"{entry['category']},{cat}".strip(",")

        events_out: List[Dict[str, Any]] = []
        for ts_int in sorted(by_ts.keys()):
            e = by_ts[ts_int]
            ratio = (e["tokens"] / denom) if denom > 0 else 0.0
            events_out.append({
                "timestamp": ts_int,
                "tokens": round(e["tokens"], 4),
                "unlock_ratio": round(ratio, 6),
                "unlock_type": e["unlock_type"],
                "category": e["category"],
            })

        return {
            "slug": slug,
            "name": str(body.get("name") or slug),
            "gecko_id": str(body.get("gecko_id") or ""),
            "denom_supply": denom,
            "fetched_at": time.time(),
            "events": events_out,
        }
    except Exception as exc:
        logger.debug("DefiLlama unlock fetch failed for %s: %s", slug, exc)
        return None


def fetch_token_unlock_events_for_symbols(
    symbols: Iterable[str],
    force_refresh: bool = False,
) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, Any]]:
    """Fetch DefiLlama unlock schedules for all symbols in the active universe.

    Returns ``(base_to_events, diagnostics)``.
    """
    slugs = fetch_defillama_protocol_list(force_refresh=force_refresh)
    slug_set = set(slugs)
    supply_map = fetch_coingecko_supply_map(force_refresh=False)
    cache = _load_unlock_events_disk_cache()
    now = time.time()

    base_to_slug: Dict[str, str] = {}
    to_fetch: List[Tuple[str, str, Optional[float]]] = []

    for sym in symbols:
        base = normalize_base_symbol(sym)
        if not base or base in base_to_slug:
            continue
        slug = _resolve_slug_for_base(base, slug_set, supply_map)
        if not slug:
            continue
        base_to_slug[base] = slug
        cached = cache.get(slug)
        if force_refresh or not cached or (now - float(cached.get("fetched_at") or 0.0)) >= _UNLOCK_EVENT_TTL_SECONDS:
            cs = (supply_map.get(base) or {}).get("circulating_supply")
            to_fetch.append((base, slug, cs))

    if to_fetch:
        # Deduplicate by slug
        unique_jobs: Dict[str, Optional[float]] = {}
        for _, slug, cs in to_fetch:
            if slug not in unique_jobs:
                unique_jobs[slug] = cs

        def _worker(item: Tuple[str, Optional[float]]) -> Tuple[str, Optional[Dict[str, Any]]]:
            sl, cs_val = item
            return sl, _fetch_single_protocol_unlocks(sl, cs_val)

        with ThreadPoolExecutor(max_workers=6) as ex:
            for slug, res in ex.map(_worker, list(unique_jobs.items())):
                if res is not None:
                    cache[slug] = res
        _UNLOCK_EVENTS_MEM.update(cache)
        _save_unlock_events_disk_cache(cache)

    base_to_events: Dict[str, List[Dict[str, Any]]] = {}
    for base, slug in base_to_slug.items():
        rec = cache.get(slug)
        if rec and isinstance(rec.get("events"), list):
            base_to_events[base] = rec["events"]

    diag = {
        "unlock_source": "defillama_public_datasets",
        "total_defillama_protocols": len(slugs),
        "matched_universe_coins": len(base_to_slug),
        "loaded_unlock_schedules": len(base_to_events),
        "fetched_fresh_count": len(to_fetch),
    }
    return base_to_events, diag


def _http_get_json_httpx(url: str, timeout: float = 12.0, retries: int = 1) -> Any:
    """HTTP JSON getter preferring httpx (handles OKX chunked gzip cleanly) with urllib fallback."""
    try:
        import httpx
        last_exc: Optional[Exception] = None
        for attempt in range(retries + 1):
            try:
                with httpx.Client(
                    headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                    timeout=timeout,
                ) as client:
                    resp = client.get(url)
                    resp.raise_for_status()
                    return resp.json()
            except Exception as exc:
                last_exc = exc
                if attempt < retries:
                    time.sleep(0.3 * (attempt + 1))
        assert last_exc is not None
        raise last_exc
    except ImportError:
        return _http_get_json(url, timeout=timeout, retries=retries)


_LEVERAGED_SUFFIXES = ("UP", "DOWN", "BULL", "BEAR", "3L", "3S", "5L", "5S", "2L", "2S")


def _is_clean_listing_base(base: str) -> bool:
    b = str(base or "").strip().upper()
    if not b or len(b) > 20:
        return False
    if b in {"USDT", "USDC", "FDUSD", "TUSD", "BUSD", "USDP", "DAI", "EUR", "USDE", "USD1", "RLUSD"}:
        return False
    if b.endswith(_LEVERAGED_SUFFIXES):
        return False
    return True


def fetch_live_other_market_listings(
    force_refresh: bool = False,
    fapi_base_url: Optional[str] = None,
) -> Dict[str, float]:
    """Fetch live external-exchange listing timestamps (unix seconds, UTC) for 06_75107 OtherMarketNewCoin.

    Aggregates keyless public listing endpoints concurrently (6h disk + memory cache):
    - OKX SPOT (``listTime``) & OKX SWAP (``listTime``)
    - Gate.io SPOT (``buy_start``) & Gate.io USDT Perpetual (``create_time``)
    - Optional Binance FAPI ``/fapi/v1/exchangeInfo`` (``onboardDate``, silent fallback on 451)

    For each base coin, retains the latest valid listing timestamp (matching 06_75107 semantics
    where new exchange listings trigger the 0..430h post-listing window).
    """
    global _LIVE_LISTINGS_MEM
    now = time.time()
    ts_mem, mem_map = _LIVE_LISTINGS_MEM
    if not force_refresh and mem_map and (now - ts_mem) < _LIVE_LISTINGS_TTL_SECONDS:
        return mem_map

    if not force_refresh and LIVE_LISTINGS_CACHE_PATH.exists():
        try:
            cached = json.loads(LIVE_LISTINGS_CACHE_PATH.read_text(encoding="utf-8"))
            c_ts = float(cached.get("fetched_at") or 0.0)
            c_map = cached.get("listings") or {}
            if isinstance(c_map, dict) and c_map and (now - c_ts) < _LIVE_LISTINGS_TTL_SECONDS:
                parsed_map = {str(k).upper(): float(v) for k, v in c_map.items() if v}
                _LIVE_LISTINGS_MEM = (c_ts, parsed_map)
                return parsed_map
        except Exception:
            pass

    def _fetch_okx(inst_type: str) -> Dict[str, float]:
        out: Dict[str, float] = {}
        try:
            payload = _http_get_json_httpx(
                f"https://www.okx.com/api/v5/public/instruments?instType={inst_type}",
                timeout=10.0,
                retries=1,
            )
            rows = payload.get("data", []) if isinstance(payload, dict) else []
            suffix = "-USDT-SWAP" if inst_type == "SWAP" else "-USDT"
            for r in rows:
                inst = str(r.get("instId") or "").upper()
                if not inst.endswith(suffix):
                    continue
                base = normalize_base_symbol(inst[:-len(suffix)])
                if not _is_clean_listing_base(base):
                    continue
                lt_raw = r.get("listTime")
                if not lt_raw:
                    continue
                lt_sec = float(lt_raw) / 1000.0
                if lt_sec > 1_400_000_000 and lt_sec <= now + 86400:
                    if lt_sec > out.get(base, 0.0):
                        out[base] = lt_sec
        except Exception as exc:
            logger.debug("OKX %s listing fetch failed: %s", inst_type, exc)
        return out

    def _fetch_gate_spot() -> Dict[str, float]:
        out: Dict[str, float] = {}
        try:
            rows = _http_get_json_httpx(
                "https://api.gateio.ws/api/v4/spot/currency_pairs",
                timeout=12.0,
                retries=1,
            )
            if isinstance(rows, list):
                for r in rows:
                    if str(r.get("quote") or "").upper() != "USDT":
                        continue
                    if str(r.get("trade_status") or "").lower() != "tradable":
                        continue
                    base = normalize_base_symbol(str(r.get("base") or ""))
                    if not _is_clean_listing_base(base):
                        continue
                    bs_raw = r.get("buy_start")
                    if not bs_raw:
                        continue
                    lt_sec = float(bs_raw)
                    if lt_sec > 1_400_000_000 and lt_sec <= now + 86400:
                        if lt_sec > out.get(base, 0.0):
                            out[base] = lt_sec
        except Exception as exc:
            logger.debug("Gate spot listing fetch failed: %s", exc)
        return out

    def _fetch_gate_futures() -> Dict[str, float]:
        out: Dict[str, float] = {}
        try:
            rows = _http_get_json_httpx(
                "https://api.gateio.ws/api/v4/futures/usdt/contracts",
                timeout=12.0,
                retries=1,
            )
            if isinstance(rows, list):
                for r in rows:
                    name = str(r.get("name") or "").upper()
                    if not name.endswith("_USDT"):
                        continue
                    base = normalize_base_symbol(name[:-5])
                    if not _is_clean_listing_base(base):
                        continue
                    ct_raw = r.get("create_time")
                    if not ct_raw:
                        continue
                    lt_sec = float(ct_raw)
                    if lt_sec > 1_400_000_000 and lt_sec <= now + 86400:
                        if lt_sec > out.get(base, 0.0):
                            out[base] = lt_sec
        except Exception as exc:
            logger.debug("Gate futures listing fetch failed: %s", exc)
        return out

    def _fetch_binance_fapi() -> Dict[str, float]:
        out: Dict[str, float] = {}
        try:
            base_url = (fapi_base_url or "https://fapi.binance.com").rstrip("/")
            payload = _http_get_json_httpx(
                f"{base_url}/fapi/v1/exchangeInfo",
                timeout=4.0,
                retries=0,
            )
            rows = payload.get("symbols", []) if isinstance(payload, dict) else []
            for r in rows:
                if str(r.get("quoteAsset") or "").upper() != "USDT":
                    continue
                if str(r.get("contractType") or "").upper() != "PERPETUAL":
                    continue
                base = normalize_base_symbol(str(r.get("baseAsset") or ""))
                if not _is_clean_listing_base(base):
                    continue
                ob_raw = r.get("onboardDate")
                if not ob_raw:
                    continue
                lt_sec = float(ob_raw) / 1000.0
                if lt_sec > 1_400_000_000 and lt_sec <= now + 86400:
                    if lt_sec > out.get(base, 0.0):
                        out[base] = lt_sec
        except Exception:
            pass
        return out

    merged: Dict[str, float] = {}
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = [
            ex.submit(_fetch_okx, "SPOT"),
            ex.submit(_fetch_okx, "SWAP"),
            ex.submit(_fetch_gate_spot),
            ex.submit(_fetch_gate_futures),
            ex.submit(_fetch_binance_fapi),
        ]
        for f in futs:
            try:
                part = f.result()
                for b, ts_val in part.items():
                    if ts_val > merged.get(b, 0.0):
                        merged[b] = ts_val
            except Exception:
                pass

    if merged:
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            LIVE_LISTINGS_CACHE_PATH.write_text(
                json.dumps({"fetched_at": now, "listings": merged}, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass
        _LIVE_LISTINGS_MEM = (now, merged)
        return merged

    # Stale cache fallback
    if LIVE_LISTINGS_CACHE_PATH.exists():
        try:
            cached = json.loads(LIVE_LISTINGS_CACHE_PATH.read_text(encoding="utf-8"))
            c_map = cached.get("listings") or {}
            if isinstance(c_map, dict) and c_map:
                parsed_map = {str(k).upper(): float(v) for k, v in c_map.items() if v}
                _LIVE_LISTINGS_MEM = (now - _LIVE_LISTINGS_TTL_SECONDS + 300, parsed_map)
                return parsed_map
        except Exception:
            pass
    return {}


def discover_recent_unlock_swap_symbols(
    window_hours: float = 72.0,
    active_swap_symbols: Optional[Iterable[str]] = None,
    perp_only: bool = False,
    min_ratio: float = 0.0,
    max_candidates: int = 30,
    now_ts: Optional[float] = None,
) -> List[str]:
    """Scan all active crypto USDT perpetuals for recent DefiLlama unlock events.

    Ensures event-driven 07_93514 strategies (``unlock_long_perponly``, ``unlock_short``)
    do not miss mid/small-cap perpetuals that sit outside the Top-60 24h volume universe.
    """
    if not active_swap_symbols:
        return []

    now = float(now_ts) if now_ts is not None else time.time()
    win_sec = max(1.0, float(window_hours)) * 3600.0
    spot_bases = fetch_binance_spot_bases(force_refresh=False) if perp_only else set()

    slugs = fetch_defillama_protocol_list(force_refresh=False)
    slug_set = set(slugs)
    if not slug_set:
        return []
    supply_map = fetch_coingecko_supply_map(force_refresh=False)

    # Filter down to active swaps that actually resolve to a DefiLlama unlock schedule
    base_to_sym: Dict[str, str] = {}
    candidate_syms: List[str] = []
    for sym in active_swap_symbols:
        base = normalize_base_symbol(sym)
        if not base or base in base_to_sym:
            continue
        if perp_only and spot_bases and base in spot_bases:
            continue
        if _resolve_slug_for_base(base, slug_set, supply_map):
            base_to_sym[base] = sym
            candidate_syms.append(sym)

    if not candidate_syms:
        return []

    events_map, _ = fetch_token_unlock_events_for_symbols(candidate_syms, force_refresh=False)
    matched: List[Tuple[float, str]] = []
    for base, evs in events_map.items():
        latest_hit: Optional[float] = None
        for ev in evs:
            ts = float(ev.get("timestamp") or 0.0)
            ratio = float(ev.get("unlock_ratio") or 0.0)
            age = now - ts
            if 0.0 <= age <= win_sec and ratio >= min_ratio:
                if latest_hit is None or ts > latest_hit:
                    latest_hit = ts
        if latest_hit is not None and base in base_to_sym:
            matched.append((latest_hit, base_to_sym[base]))

    # Most recent unlocks first
    matched.sort(key=lambda x: x[0], reverse=True)
    return [sym for _, sym in matched[: max(1, int(max_candidates))]]
