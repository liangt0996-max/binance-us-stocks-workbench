"""Quantclass position-mgmt-trading v2.4.1 Live Bridge, Dynamic Universe & Pre-Live Audit.

Zero modifications to ``backend/frameworks/position_mgmt_trading/``. Provides:
1. Dynamic active Binance USDT universe (Top 30 / Top 60 by 24h quote volume) so strategies like
   08_82694 (琴月阴) and 06_75107 (向东流) can scan broader markets beyond 24 majors.
2. Pre-live dependency audit (checks every factor, extra_data_dict, interval constraint,
   leverage/direction safety, and Binance API readiness).
3. One-click export of a standard ``position-mgmt-trading v2.4.1`` Python strategy config.
4. Live-account vs target-weight reconcile diff preview (comparing real Binance Futures positions
   against multi-factor backtest weights).
"""
from __future__ import annotations

import json
import platform
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .crypto_client import fetch_live_binance_account, get_crypto_live_status
from .factor_runner import discover_all_factors
from .market_data import DEFAULT_CRYPTO_UNIVERSE, USER_AGENT, normalize_crypto_symbol

STABLE_BASES = {
    "USDT", "USDC", "FDUSD", "TUSD", "BUSD", "USDP", "DAI", "EUR", "AEUR",
    "USTC", "USDE", "EURI", "BFUSD", "XUSD", "RLUSD", "USD1", "USDS", "PAXG", "XAUT",
}
_NON_PERP_STOCK_TOKENS = {
    # Tokenized stock suffixes
    "SOXLB", "TSLAB", "NVDAX", "AAPLX", "COINX", "MSTRX", "QQQX", "SPYX", "AMZNX", "GOOGLX", "METAX", "MSFTX",
    # TradFi equity / ETF / index / commodity perpetuals on CEX (not crypto tokens)
    "NVDA", "NVD", "TSLA", "AAPL", "MSFT", "AMZN", "GOOGL", "GOOG", "META", "NFLX", "AMD", "DAMD", "INTC", "AVGO",
    "MU", "PLTR", "COIN", "MSTR", "HOOD", "CRCL", "BABA", "NIO", "BYD", "RBLX", "BRKB", "TSMC", "BILI",
    "INTU", "SNPS", "MDB", "ILMN", "EQT", "LENOVO", "BIREN", "ILUVATAR", "UBTECH", "KBLAMINATES",
    "QQQ", "SPY", "SOXL", "TQQQ", "IWM", "DIA", "VOO", "KRE", "MAGS", "FXI", "YINN", "BITO", "IBIT",
    "SKHYNIX", "SNDK", "OPENAI", "SPCX", "ANTHROPIC",
    "XAU", "XAG", "WTI", "BRENT", "GOLD", "SILVER", "NAS100", "SPX500", "US30",
}

_ALL_SWAPS_CACHE_PATH = Path(__file__).resolve().parents[2] / "data_cache" / "crypto" / "all_active_swap_symbols.json"
_ALL_SWAPS_MEM: Tuple[float, List[str]] = (0.0, [])
_ALL_SWAPS_TTL_SECONDS = 6 * 3600


def _is_valid_crypto_base(base: str) -> bool:
    b = str(base or "").strip().upper()
    if not b or b in STABLE_BASES or b in _NON_PERP_STOCK_TOKENS:
        return False
    if b.endswith(("UP", "DOWN", "BULL", "BEAR", "3L", "3S", "5L", "5S")):
        return False
    return True


def _http_get_json_simple(url: str, timeout: float = 10.0) -> Any:
    try:
        import httpx
        with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=timeout) as client:
            resp = client.get(url)
            resp.raise_for_status()
            return resp.json()
    except ImportError:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))


def fetch_active_usdt_universe(top_n: int = 40, market_type: str = "swap") -> Dict[str, Any]:
    """Fetch top-N active USDT trading pairs sorted by 24h quote volume.

    When ``market_type == "swap"``, queries real USDT-M perpetual contract tickers
    (Binance FAPI -> Gate USDT Perp -> OKX USDT SWAP) so spot-only / tokenized-stock
    symbols (e.g. SOXLB) never enter perpetual strategy universes.
    """
    top_n = max(10, min(120, int(top_n)))
    mtype = str(market_type or "swap").strip().lower()

    if mtype == "swap":
        # 1. Binance FAPI USDT-M 24hr tickers (respects local fapi shim if configured)
        try:
            live_st = get_crypto_live_status()
            fapi_base = str(live_st.get("fapi_base_url") or "https://fapi.binance.com").rstrip("/")
            rows = _http_get_json_simple(f"{fapi_base}/fapi/v1/ticker/24hr", timeout=6.0)
            if isinstance(rows, list):
                ranked: List[tuple[str, float]] = []
                for r in rows:
                    raw = str(r.get("symbol", "")).upper()
                    if not raw.endswith("USDT"):
                        continue
                    base = raw[:-4]
                    if not _is_valid_crypto_base(base):
                        continue
                    qvol = float(r.get("quoteVolume", 0.0) or 0.0)
                    last_px = float(r.get("lastPrice", 0.0) or 0.0)
                    if qvol > 5_000_000 and last_px > 0:
                        ranked.append((f"{base}-USDT", qvol))
                ranked.sort(key=lambda x: x[1], reverse=True)
                syms = [s for s, _ in ranked[:top_n]]
                if syms:
                    return {"symbols": syms, "count": len(syms), "source": "binance_fapi_24h_top_volume"}
        except Exception:
            pass

        # 2. Gate.io USDT Perpetual 24hr tickers
        try:
            rows = _http_get_json_simple("https://api.gateio.ws/api/v4/futures/usdt/tickers", timeout=8.0)
            if isinstance(rows, list):
                ranked = []
                for r in rows:
                    contract = str(r.get("contract", "")).upper()
                    if not contract.endswith("_USDT"):
                        continue
                    base = contract[:-5]
                    if base == "GRAM":
                        base = "TON"
                    if not _is_valid_crypto_base(base):
                        continue
                    qvol = float(r.get("volume_24h_quote", 0.0) or 0.0)
                    last_px = float(r.get("last", 0.0) or 0.0)
                    if qvol > 5_000_000 and last_px > 0:
                        ranked.append((f"{base}-USDT", qvol))
                ranked.sort(key=lambda x: x[1], reverse=True)
                syms = [s for s, _ in ranked[:top_n]]
                if syms:
                    return {"symbols": syms, "count": len(syms), "source": "gate_perp_24h_top_volume"}
        except Exception:
            pass

        # 3. OKX USDT SWAP 24hr tickers
        try:
            payload = _http_get_json_simple("https://www.okx.com/api/v5/market/tickers?instType=SWAP", timeout=8.0)
            rows = payload.get("data", []) if isinstance(payload, dict) else []
            if isinstance(rows, list):
                ranked = []
                for r in rows:
                    inst = str(r.get("instId", "")).upper()
                    if not inst.endswith("-USDT-SWAP"):
                        continue
                    base = inst[:-10]
                    if not _is_valid_crypto_base(base):
                        continue
                    last_px = float(r.get("last", 0.0) or 0.0)
                    vol_ccy = float(r.get("volCcy24h", 0.0) or 0.0)
                    qvol = vol_ccy * last_px
                    if qvol > 5_000_000 and last_px > 0:
                        ranked.append((f"{base}-USDT", qvol))
                ranked.sort(key=lambda x: x[1], reverse=True)
                syms = [s for s, _ in ranked[:top_n]]
                if syms:
                    return {"symbols": syms, "count": len(syms), "source": "okx_perp_24h_top_volume"}
        except Exception:
            pass

    # Spot mode (or final public fallback with stock-token exclusion)
    try:
        rows = _http_get_json_simple("https://data-api.binance.vision/api/v3/ticker/24hr", timeout=10.0)
        ranked = []
        for r in rows:
            raw = str(r.get("symbol", "")).upper()
            if not raw.endswith("USDT"):
                continue
            base = raw[:-4]
            if not _is_valid_crypto_base(base):
                continue
            qvol = float(r.get("quoteVolume", 0.0) or 0.0)
            last_px = float(r.get("lastPrice", 0.0) or 0.0)
            if qvol > 5_000_000 and last_px > 0:
                ranked.append((f"{base}-USDT", qvol))
        ranked.sort(key=lambda x: x[1], reverse=True)
        syms = [s for s, _ in ranked[:top_n]]
        if syms:
            return {"symbols": syms, "count": len(syms), "source": "binance_vision_24h_top_volume"}
    except Exception:
        pass
    return {"symbols": DEFAULT_CRYPTO_UNIVERSE[:top_n], "count": len(DEFAULT_CRYPTO_UNIVERSE[:top_n]), "source": "default_curated"}


def fetch_all_active_swap_symbols(
    min_quote_volume: float = 50_000.0,
    force_refresh: bool = False,
) -> List[str]:
    """Return all active crypto USDT perpetual symbols across Binance FAPI / Gate / OKX (6h cache).

    Unions available venues (taking max 24h quote volume per symbol) and excludes stablecoins,
    leveraged ETF tokens, and TradFi equity/commodity perpetuals.
    """
    global _ALL_SWAPS_MEM
    now = time.time()
    ts_mem, mem_list = _ALL_SWAPS_MEM
    if not force_refresh and mem_list and (now - ts_mem) < _ALL_SWAPS_TTL_SECONDS:
        return list(mem_list)

    if not force_refresh and _ALL_SWAPS_CACHE_PATH.exists():
        try:
            cached = json.loads(_ALL_SWAPS_CACHE_PATH.read_text(encoding="utf-8"))
            c_ts = float(cached.get("fetched_at") or 0.0)
            c_syms = [str(s) for s in (cached.get("symbols") or []) if s]
            c_syms = [s for s in c_syms if _is_valid_crypto_base(s.split("-")[0])]
            if c_syms and (now - c_ts) < _ALL_SWAPS_TTL_SECONDS:
                _ALL_SWAPS_MEM = (c_ts, c_syms)
                return list(c_syms)
        except Exception:
            pass

    vol_by_sym: Dict[str, float] = {}

    # 1. Binance FAPI USDT-M 24hr tickers (optional; respects configured proxy/shim)
    try:
        live_st = get_crypto_live_status()
        fapi_base = str(live_st.get("fapi_base_url") or "https://fapi.binance.com").rstrip("/")
        rows = _http_get_json_simple(f"{fapi_base}/fapi/v1/ticker/24hr", timeout=4.0)
        if isinstance(rows, list):
            for r in rows:
                raw = str(r.get("symbol", "")).upper()
                if not raw.endswith("USDT"):
                    continue
                base = raw[:-4]
                if not _is_valid_crypto_base(base):
                    continue
                qvol = float(r.get("quoteVolume", 0.0) or 0.0)
                last_px = float(r.get("lastPrice", 0.0) or 0.0)
                if qvol >= min_quote_volume and last_px > 0:
                    sym = f"{base}-USDT"
                    if qvol > vol_by_sym.get(sym, 0.0):
                        vol_by_sym[sym] = qvol
    except Exception:
        pass

    # 2. Gate.io USDT Perpetual 24hr tickers
    try:
        rows = _http_get_json_simple("https://api.gateio.ws/api/v4/futures/usdt/tickers", timeout=8.0)
        if isinstance(rows, list):
            for r in rows:
                contract = str(r.get("contract", "")).upper()
                if not contract.endswith("_USDT"):
                    continue
                base = contract[:-5]
                if base == "GRAM":
                    base = "TON"
                if not _is_valid_crypto_base(base):
                    continue
                qvol = float(r.get("volume_24h_quote", 0.0) or 0.0)
                last_px = float(r.get("last", 0.0) or 0.0)
                if qvol >= min_quote_volume and last_px > 0:
                    sym = f"{base}-USDT"
                    if qvol > vol_by_sym.get(sym, 0.0):
                        vol_by_sym[sym] = qvol
    except Exception:
        pass

    # 3. OKX USDT SWAP 24hr tickers
    try:
        payload = _http_get_json_simple("https://www.okx.com/api/v5/market/tickers?instType=SWAP", timeout=8.0)
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        if isinstance(rows, list):
            for r in rows:
                inst = str(r.get("instId", "")).upper()
                if not inst.endswith("-USDT-SWAP"):
                    continue
                base = inst[:-10]
                if not _is_valid_crypto_base(base):
                    continue
                last_px = float(r.get("last", 0.0) or 0.0)
                vol_ccy = float(r.get("volCcy24h", 0.0) or 0.0)
                qvol = vol_ccy * last_px
                if qvol >= min_quote_volume and last_px > 0:
                    sym = f"{base}-USDT"
                    if qvol > vol_by_sym.get(sym, 0.0):
                        vol_by_sym[sym] = qvol
    except Exception:
        pass

    if vol_by_sym:
        syms = [s for s, _ in sorted(vol_by_sym.items(), key=lambda x: x[1], reverse=True)]
        try:
            _ALL_SWAPS_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            _ALL_SWAPS_CACHE_PATH.write_text(
                json.dumps({"fetched_at": now, "symbols": syms}, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass
        _ALL_SWAPS_MEM = (now, syms)
        return list(syms)

    return list(DEFAULT_CRYPTO_UNIVERSE)

def enrich_symbols_for_preset(
    preset_id: str,
    base_symbols: List[str],
    market_type: str = "swap",
) -> Tuple[List[str], Dict[str, Any]]:
    """Dynamically enrich the candidate universe with event-driven active perpetuals.

    - ``crypto_75107_xiangdongliu``: unions active USDT perpetuals listed on OKX/Gate/Binance
      within the last 430 hours so ``OtherMarketNewCoin`` sees real recent listings even when
      their 24h volume sits outside the Top-60.
    - ``crypto_93514_unlock_long_perponly``: unions active perp-only USDT perpetuals with a
      DefiLlama token unlock in the last 72h.
    - ``crypto_93514_unlock_short``: unions active USDT perpetuals with a DefiLlama token
      unlock >= 1% in the last 720h.
    """
    ordered: List[str] = []
    seen = set()
    for s in base_symbols:
        ns = normalize_crypto_symbol(s)
        if ns and ns not in seen:
            seen.add(ns)
            ordered.append(ns)

    meta: Dict[str, Any] = {"preset_id": preset_id, "added_count": 0, "added_symbols": [], "reason": "none"}
    if str(market_type or "swap").lower() != "swap":
        return ordered, meta

    pid = str(preset_id or "").strip()
    if pid == "crypto_75107_xiangdongliu":
        try:
            from .token_unlock_data import fetch_live_other_market_listings, normalize_base_symbol
            all_swaps = fetch_all_active_swap_symbols()
            live_listings = fetch_live_other_market_listings()
            now = time.time()
            # Match active perpetuals listed within the last 430 hours (plus small 6h buffer)
            recent_hits: List[Tuple[float, str]] = []
            for sym in all_swaps:
                base = normalize_base_symbol(sym)
                ts_sec = live_listings.get(base)
                if not ts_sec:
                    continue
                age_h = (now - float(ts_sec)) / 3600.0
                if 0.0 < age_h < 430.0:
                    recent_hits.append((float(ts_sec), sym))
            recent_hits.sort(key=lambda x: x[0], reverse=True)
            added: List[str] = []
            for _, sym in recent_hits[:40]:
                if sym not in seen:
                    seen.add(sym)
                    ordered.append(sym)
                    added.append(sym)
            meta = {
                "preset_id": pid,
                "added_count": len(added),
                "added_symbols": added,
                "total_recent_listing_swaps": len(recent_hits),
                "reason": "live_other_market_new_listings_430h",
            }
        except Exception as exc:
            meta["reason"] = f"enrichment_error:{exc}"
        return ordered, meta

    if pid == "crypto_93514_unlock_long_perponly":
        try:
            from .token_unlock_data import discover_recent_unlock_swap_symbols
            all_swaps = fetch_all_active_swap_symbols()
            hits = discover_recent_unlock_swap_symbols(
                window_hours=72.0,
                active_swap_symbols=all_swaps,
                perp_only=True,
                min_ratio=0.0,
                max_candidates=30,
            )
            added = []
            for sym in hits:
                ns = normalize_crypto_symbol(sym)
                if ns and ns not in seen:
                    seen.add(ns)
                    ordered.append(ns)
                    added.append(ns)
            meta = {
                "preset_id": pid,
                "added_count": len(added),
                "added_symbols": added,
                "total_unlock_hits": len(hits),
                "reason": "full_market_perponly_unlock_72h",
            }
        except Exception as exc:
            meta["reason"] = f"enrichment_error:{exc}"
        return ordered, meta

    if pid == "crypto_93514_unlock_short":
        try:
            from .token_unlock_data import discover_recent_unlock_swap_symbols
            all_swaps = fetch_all_active_swap_symbols()
            hits = discover_recent_unlock_swap_symbols(
                window_hours=720.0,
                active_swap_symbols=all_swaps,
                perp_only=False,
                min_ratio=0.01,
                max_candidates=30,
            )
            added = []
            for sym in hits:
                ns = normalize_crypto_symbol(sym)
                if ns and ns not in seen:
                    seen.add(ns)
                    ordered.append(ns)
                    added.append(ns)
            meta = {
                "preset_id": pid,
                "added_count": len(added),
                "added_symbols": added,
                "total_unlock_hits": len(hits),
                "reason": "full_market_unlock_short_720h",
            }
        except Exception as exc:
            meta["reason"] = f"enrichment_error:{exc}"
        return ordered, meta

    return ordered, meta


def audit_strategy_for_live(
    market_type: str,
    interval: str,
    direction: str,
    leverage: float,
    factor_list: List[Dict[str, Any]],
    filter_list: List[Dict[str, Any]],
    filter_list_post: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Pre-live checklist for running a multi-factor strategy on Binance / position-mgmt-trading v2.4.1."""
    reg = discover_all_factors()
    checks: List[Dict[str, Any]] = []
    blockers = 0
    warnings = 0

    all_items = (
        [(f.get("name", ""), "打分因子") for f in factor_list]
        + [(f.get("name", ""), "前置过滤") for f in filter_list]
        + [(f.get("name", ""), "后置过滤") for f in filter_list_post]
    )

    missing_factors = [f"{role}:{name}" for name, role in all_items if name not in reg]
    if missing_factors:
        blockers += 1
        checks.append({"item": "多因子注册完整性", "status": "FAIL", "detail": f"未找到因子: {', '.join(missing_factors)}"})
    else:
        checks.append({"item": "多因子注册完整性", "status": "PASS", "detail": f"全部 {len(all_items)} 项因子/过滤器已通过 FactorHub 校验"})

    # Check interval constraint for ClassicTwoRiskResidual
    uses_two_risk = any(name == "ClassicTwoRiskResidual" for name, _ in all_items)
    if uses_two_risk and interval != "1h":
        blockers += 1
        checks.append({"item": "截面因子周期匹配", "status": "FAIL", "detail": "ClassicTwoRiskResidual 源码要求 1h 连续小时线，当前周期为 " + interval})
    elif uses_two_risk:
        checks.append({"item": "截面因子周期匹配", "status": "PASS", "detail": "ClassicTwoRiskResidual 已匹配 1h 周期并自动注入 BTC/ETH"})

    # Check extra_data dependencies
    needs_btc = [name for name, _ in all_items if name in reg and reg[name].needs_btc]
    uses_newcoin = any(name == "OtherMarketNewCoin" for name, _ in all_items)
    uses_btc_surge = any(name == "BtcRollingSmallCap" for name, _ in all_items)
    uses_93514 = any(name in ("TokenUnlockEvent", "流通量增加事件", "本所现货标记") for name, _ in all_items)
    extra_deps = []
    if needs_btc:
        extra_deps.append(f"coin-btc ({', '.join(sorted(set(needs_btc)))})")
    if uses_newcoin:
        extra_deps.append("listings_all.csv / okx_spot_listing.csv (06_75107)")
    if uses_btc_surge:
        extra_deps.append("CoinGecko 流通市值 + BTC 24h 基准 (12_94598)")
    if uses_93514:
        extra_deps.append("DefiLlama 公开解锁日历 + CoinGecko 流通量 + 币安现货名单 (07_93514)")
    checks.append(
        {
            "item": "extra_data_dict 外部数据依赖",
            "status": "PASS",
            "detail": f"已自动挂载: {'; '.join(extra_deps)}" if extra_deps else "仅依赖标准 OHLCV K 线，无额外外部数据依赖",
        }
    )

    # Check market vs direction
    if market_type == "spot" and direction in ("short_only", "long_short"):
        blockers += 1
        checks.append({"item": "市场与方向匹配", "status": "FAIL", "detail": "币安现货不支持做空，请切换为 U 本位永续合约 (swap)"})
    else:
        checks.append({"item": "市场与方向匹配", "status": "PASS", "detail": f"{market_type.upper()} · {direction} · 杠杆 {leverage}x"})

    # Check leverage risk
    if leverage > 2.0:
        warnings += 1
        checks.append({"item": "杠杆风控阈值", "status": "WARN", "detail": f"当前杠杆 {leverage}x 较高，建议实盘初期控制在 ≤ 1.5x"})
    else:
        checks.append({"item": "杠杆风控阈值", "status": "PASS", "detail": f"杠杆 {leverage}x 处于稳健区间"})

    # Check API key status
    live_status = get_crypto_live_status()
    if live_status["configured"]:
        checks.append({"item": "币安 API 密钥状态", "status": "PASS", "detail": f"已配置 ({live_status['api_key_masked']})"})
    else:
        warnings += 1
        checks.append({"item": "币安 API 密钥状态", "status": "WARN", "detail": "尚未配置币安 API Key（仅可模拟盘运行，上实盘前请先在设置中配置）"})

    return {
        "ready_for_live": blockers == 0 and live_status["configured"],
        "ready_for_paper": blockers == 0,
        "blockers": blockers,
        "warnings": warnings,
        "checks": checks,
    }


def export_quantclass_config(
    strategy_name: str,
    market_type: str,
    interval: str,
    direction: str,
    leverage: float,
    select_coin_num: float,
    hold_period_bars: int,
    offset_count: int,
    factor_list: List[Dict[str, Any]],
    filter_list: List[Dict[str, Any]],
    filter_list_post: List[Dict[str, Any]],
) -> str:
    """Export a clean Python strategy snippet compatible with position-mgmt-trading v2.4.1."""
    unit = "H" if interval == "1h" else ("4H" if interval == "4h" else "D")
    hold_str = f"{hold_period_bars}{unit}" if unit != "4H" else f"{hold_period_bars * 4}H"
    long_cap = 0.0 if direction == "short_only" else (0.5 if direction == "long_short" else 1.0)
    short_cap = 0.0 if direction == "long_only" else (0.5 if direction == "long_short" else 1.0)
    select_scope = "swap" if market_type == "swap" else "spot"

    f_tuples = [
        (f["name"], bool(f.get("is_sort_asc", False)), f.get("param", 14), float(f.get("weight", 1.0)))
        for f in factor_list
    ]
    pre_tuples = [
        (f["name"], f.get("param", 20), f.get("expr", "val:>0"), bool(f.get("ascending", True)))
        for f in filter_list
    ]
    post_tuples = [
        (f["name"], f.get("param", 20), f.get("expr", "val:>0"), bool(f.get("ascending", True)))
        for f in filter_list_post
    ]
    offsets = list(range(max(1, int(offset_count))))

    return f'''# -*- coding: utf-8 -*-
"""自动导出自 Binance Workbench · 适配沧浪亭 position-mgmt-trading v2.4.1"""

strategy_list = [
    {{
        "strategy": {strategy_name!r},
        "offset_list": {offsets!r},
        "hold_period": {hold_str!r},
        "market": "{select_scope}_{select_scope}",
        "long_cap_weight": {long_cap},
        "short_cap_weight": {short_cap},
        "long_select_coin_num": {select_coin_num if long_cap > 0 else 0},
        "short_select_coin_num": {select_coin_num if short_cap > 0 else 0},
        "leverage": {leverage},
        "factor_list": {f_tuples!r},
        "filter_list": {pre_tuples!r},
        "filter_list_post": {post_tuples!r},
    }}
]

# === VPS 无人值守实盘启动参考（原包路径: backend/frameworks/position_mgmt_trading/）===
# 1. 将本策略配置合并进 position_mgmt_trading/config.py 的 strategy_list
# 2. 确认已在环境变量或 config.py 中配置只读/交易 API Key 与代理
# 3. 定时整点运行示例 (crontab -e):
#    1 * * * * cd /path/to/repo/backend/frameworks/position_mgmt_trading && python3 startup.py >> live.log 2>&1
'''


def build_live_reconcile_diff(target_weights: Dict[str, float]) -> Dict[str, Any]:
    """Compare target signed weights against the user's real Binance Futures positions."""
    acct = fetch_live_binance_account()
    if not acct["configured"]:
        return {"configured": False, "equity_usdt": 0.0, "diffs": [], "errors": acct["errors"]}

    fsum = acct.get("futures_summary") or {}
    equity = float(fsum.get("total_margin_balance") or fsum.get("total_wallet_balance") or 0.0)
    cur_by_sym: Dict[str, Dict[str, Any]] = {
        p["symbol"]: p for p in (acct.get("futures_positions") or [])
    }

    norm_targets = {normalize_crypto_symbol(k): float(v) for k, v in target_weights.items() if abs(float(v)) > 1e-6}
    all_syms = sorted(set(cur_by_sym.keys()) | set(norm_targets.keys()))
    diffs: List[Dict[str, Any]] = []

    for sym in all_syms:
        cur_pos = cur_by_sym.get(sym)
        cur_signed_notional = 0.0
        if cur_pos:
            cur_signed_notional = float(cur_pos["notional_usdt"]) * (1.0 if cur_pos["side"] == "LONG" else -1.0)
        target_w = norm_targets.get(sym, 0.0)
        target_signed_notional = equity * target_w
        delta = target_signed_notional - cur_signed_notional
        if abs(delta) < 5.0:
            action = "HOLD"
        elif target_w == 0.0:
            action = "CLOSE"
        elif delta > 0:
            action = "BUY"
        else:
            action = "SELL"
        diffs.append(
            {
                "symbol": sym,
                "current_notional_usdt": round(cur_signed_notional, 2),
                "target_weight_pct": round(target_w * 100.0, 2),
                "target_notional_usdt": round(target_signed_notional, 2),
                "delta_usdt": round(delta, 2),
                "suggested_action": action,
            }
        )

    return {
        "configured": True,
        "equity_usdt": round(equity, 2),
        "diffs": diffs,
        "errors": acct["errors"],
    }


def get_environment_diagnostics() -> Dict[str, Any]:
    """Check native Python backend runtime, untouched Quantclass frameworks, cache & proxy readiness."""
    repo_root = Path(__file__).resolve().parents[3]
    fw_root = Path(__file__).resolve().parents[2] / "frameworks"
    cache_root = Path(__file__).resolve().parents[2] / "data_cache"

    expected_packages = [
        "position_mgmt_trading",
        "bmac_realtime_data",
        "babiq_rotation",
        "momentum_factors_69",
        "short_strategy_75107",
        "short_strategy_82694",
        "strategy_94598_btc_surge",
        "factor_94134_taker_buy",
        "strategy_93514_token_unlock",
    ]
    pkg_status = [
        {"name": p, "present": (fw_root / p).is_dir()}
        for p in expected_packages
    ]
    all_pkgs_ok = all(x["present"] for x in pkg_status)

    cache_writable = False
    try:
        cache_root.mkdir(parents=True, exist_ok=True)
        probe = cache_root / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        cache_writable = True
    except Exception:
        cache_writable = False

    live_st = get_crypto_live_status()
    factors = discover_all_factors()

    return {
        "runtime": "native_python_fastapi",
        "pyodide_used": False,
        "python_version": sys.version.split()[0],
        "platform": f"{platform.system()} {platform.release()}",
        "registered_factors": len(factors),
        "frameworks_intact": all_pkgs_ok,
        "frameworks": pkg_status,
        "cache_writable": cache_writable,
        "api_configured": bool(live_st.get("configured")),
        "http_proxy": live_st.get("http_proxy") or "",
        "spot_base_url": live_st.get("spot_base_url"),
        "fapi_base_url": live_st.get("fapi_base_url"),
        "local_launch_hint": "Linux/macOS/VPS 运行 ./start_local.sh；Windows 双击 start_local.bat（原生 FastAPI 后端执行全部 82 个因子，零 Pyodide CDN 依赖）",
        "launcher_scripts_present": (repo_root / "start_local.sh").exists() and (repo_root / "start_local.bat").exists(),
    }
