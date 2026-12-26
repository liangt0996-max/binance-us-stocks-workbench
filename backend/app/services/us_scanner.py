"""美股异动跳空扫描、期权异动/Max Pain 雷达与盘后复盘摘要引擎。

替代原 A 股集合竞价 (auction_scan) / A 股异动 (abnormal) / 龙虎榜复盘 (review) 模块：
- scan_us_movers: 盘前/盘中跳空 (Gap%)、涨跌幅、日内振幅与成交活跃扫描
- analyze_us_options_activity: Max Pain、Put/Call Ratio、ATM IV、Expected Move、Unusual Options Activity
- build_us_market_recap: 美股结构化盘后复盘摘要（供前端展示与 AI 助手上下文注入）
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

from tivelo_market_us.rules import normalize_us_symbol

from app.data_providers.us_market_provider import USMarketProvider
from app.data_providers.us_universes import get_us_preset_symbols
from app.market_time import current_us_session, us_now

logger = logging.getLogger(__name__)


# ── 加密货币 24/7 永续合约异动扫描 (Binance FAPI -> Gate.io -> OKX 自动降级) ──
_CRYPTO_MOVERS_CACHE: dict[str, tuple[float, list[dict[str, Any]], str]] = {}
_CRYPTO_MOVERS_TTL_SEC = 30.0
_CRYPTO_PRESET_ALIASES = {
    "crypto": "top60",
    "crypto_top60": "top60",
    "crypto_majors": "majors",
    "crypto_all": "all",
}


def _safe_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        v = float(val)
        return v if v == v else None  # guard NaN
    except (TypeError, ValueError):
        return None


def _fetch_live_crypto_tickers() -> tuple[list[dict[str, Any]], str]:
    """按 Binance FAPI -> Gate.io USDT Perp -> OKX SWAP 顺序拉取 24h 永续合约行情。"""
    from app.binance_crypto.crypto_client import get_crypto_live_status
    from app.binance_crypto.quantclass_bridge import (
        _http_get_json_simple,
        _is_valid_crypto_base,
    )

    # 1. Binance FAPI USDT-M 24hr tickers
    try:
        live_st = get_crypto_live_status()
        fapi_base = str(live_st.get("fapi_base_url") or "https://fapi.binance.com").rstrip("/")
        raw = _http_get_json_simple(f"{fapi_base}/fapi/v1/ticker/24hr", timeout=6.0)
        if isinstance(raw, list) and raw:
            out: list[dict[str, Any]] = []
            for r in raw:
                sym = str(r.get("symbol", "")).upper()
                if not sym.endswith("USDT"):
                    continue
                base = sym[:-4]
                if not _is_valid_crypto_base(base):
                    continue
                last_p = _safe_float(r.get("lastPrice"))
                if last_p is None or last_p <= 0:
                    continue
                out.append({
                    "symbol": sym,
                    "base_asset": base,
                    "last_price": last_p,
                    "open": _safe_float(r.get("openPrice")),
                    "prev_close": _safe_float(r.get("openPrice")),
                    "high": _safe_float(r.get("highPrice")),
                    "low": _safe_float(r.get("lowPrice")),
                    "change_pct": _safe_float(r.get("priceChangePercent")),
                    "volume": _safe_float(r.get("volume")) or 0.0,
                    "dollar_volume": _safe_float(r.get("quoteVolume")) or 0.0,
                    "source": "binance_fapi",
                })
            if out:
                return out, "binance_fapi"
    except Exception as exc:
        logger.debug("Binance FAPI crypto movers fetch failed: %s", exc)

    # 2. Gate.io USDT Perpetual tickers
    try:
        raw = _http_get_json_simple("https://api.gateio.ws/api/v4/futures/usdt/tickers", timeout=8.0)
        if isinstance(raw, list) and raw:
            out = []
            for r in raw:
                contract = str(r.get("contract", "")).upper()
                if not contract.endswith("_USDT"):
                    continue
                base = contract[:-5]
                if base == "GRAM":
                    base = "TON"
                if not _is_valid_crypto_base(base):
                    continue
                last_p = _safe_float(r.get("last"))
                if last_p is None or last_p <= 0:
                    continue
                chg = _safe_float(r.get("change_percentage"))
                prev_c = round(last_p / (1.0 + chg / 100.0), 8) if (chg is not None and (1.0 + chg / 100.0) > 0) else None
                out.append({
                    "symbol": f"{base}USDT",
                    "base_asset": base,
                    "last_price": last_p,
                    "open": prev_c,
                    "prev_close": prev_c,
                    "high": _safe_float(r.get("high_24h")),
                    "low": _safe_float(r.get("low_24h")),
                    "change_pct": chg,
                    "volume": _safe_float(r.get("volume_24h_base")) or 0.0,
                    "dollar_volume": _safe_float(r.get("volume_24h_quote")) or 0.0,
                    "source": "gate_perp",
                })
            if out:
                return out, "gate_perp"
    except Exception as exc:
        logger.debug("Gate.io crypto movers fetch failed: %s", exc)

    # 3. OKX USDT SWAP tickers
    try:
        resp = _http_get_json_simple("https://www.okx.com/api/v5/market/tickers?instType=SWAP", timeout=8.0)
        raw = resp.get("data", []) if isinstance(resp, dict) else []
        if isinstance(raw, list) and raw:
            out = []
            for r in raw:
                inst = str(r.get("instId", "")).upper()
                if not inst.endswith("-USDT-SWAP"):
                    continue
                base = inst.split("-")[0]
                if not _is_valid_crypto_base(base):
                    continue
                last_p = _safe_float(r.get("last"))
                if last_p is None or last_p <= 0:
                    continue
                open_p = _safe_float(r.get("open24h"))
                chg = round((last_p - open_p) / open_p * 100.0, 2) if (open_p and open_p > 0) else None
                vol_ccy = _safe_float(r.get("volCcy24h")) or 0.0
                dollar_vol = round(vol_ccy * last_p, 2)
                out.append({
                    "symbol": f"{base}USDT",
                    "base_asset": base,
                    "last_price": last_p,
                    "open": open_p,
                    "prev_close": open_p,
                    "high": _safe_float(r.get("high24h")),
                    "low": _safe_float(r.get("low24h")),
                    "change_pct": chg,
                    "volume": vol_ccy,
                    "dollar_volume": dollar_vol,
                    "source": "okx_swap",
                })
            if out:
                return out, "okx_swap"
    except Exception as exc:
        logger.debug("OKX SWAP crypto movers fetch failed: %s", exc)

    return [], "offline_fallback"


def scan_crypto_movers(
    *,
    universe: str = "top60",
    sort_by: str = "gainers",
    limit: int = 30,
    raw_tickers: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """扫描加密货币 USDT 永续合约 24h 异动（暴涨/暴跌/高振幅/巨量活跃）。

    Args:
        universe: ``top60`` (24h 成交额前 60 活跃永续), ``majors`` (24 主流币), ``all`` (全市场 >=2M USDT)
        sort_by: ``gainers`` / ``losers`` / ``volatility`` (别名 ``gap_up``) / ``abs_move`` (别名 ``gap_down``) / ``active``
        limit: 返回条数上限 (1..100)
        raw_tickers: 可选注入原始行情列表（用于离线单测）
    """
    from app.binance_crypto.market_data import DEFAULT_CRYPTO_UNIVERSE
    from app.binance_crypto.quantclass_bridge import _is_valid_crypto_base

    uni = _CRYPTO_PRESET_ALIASES.get(str(universe or "top60").strip().lower(), str(universe or "top60").strip().lower())
    if uni not in ("top60", "majors", "all"):
        uni = "top60"

    if raw_tickers is not None:
        tickers: list[dict[str, Any]] = []
        source_name = "injected"
        for item in raw_tickers:
            sym = str(item.get("symbol", "")).upper().replace("-", "").replace("_", "")
            if sym.endswith("USDT"):
                base = str(item.get("base_asset") or sym[:-4]).upper()
            else:
                base = str(item.get("base_asset") or sym).upper()
                sym = f"{base}USDT"
            if not _is_valid_crypto_base(base):
                continue
            last_p = _safe_float(item.get("last_price"))
            if last_p is None or last_p <= 0:
                continue
            tickers.append({
                "symbol": sym,
                "base_asset": base,
                "last_price": last_p,
                "open": _safe_float(item.get("open")),
                "prev_close": _safe_float(item.get("prev_close") or item.get("open")),
                "high": _safe_float(item.get("high")),
                "low": _safe_float(item.get("low")),
                "change_pct": _safe_float(item.get("change_pct")),
                "volume": _safe_float(item.get("volume")) or 0.0,
                "dollar_volume": _safe_float(item.get("dollar_volume")) or 0.0,
                "source": str(item.get("source") or "injected"),
            })
            source_name = str(item.get("source") or source_name)
    else:
        now_ts = time.monotonic()
        cached = _CRYPTO_MOVERS_CACHE.get("live")
        if cached and (now_ts - cached[0]) < _CRYPTO_MOVERS_TTL_SEC and cached[1]:
            tickers, source_name = cached[1], cached[2]
        else:
            tickers, source_name = _fetch_live_crypto_tickers()
            if tickers:
                _CRYPTO_MOVERS_CACHE["live"] = (now_ts, tickers, source_name)

    # 按标的池过滤
    major_bases = {s.split("-")[0].upper() for s in DEFAULT_CRYPTO_UNIVERSE}
    if uni == "majors":
        pool = [t for t in tickers if t["base_asset"] in major_bases]
    elif uni == "all":
        pool = [t for t in tickers if t["dollar_volume"] >= 2_000_000.0]
        pool.sort(key=lambda r: -r["dollar_volume"])
        pool = pool[:150]
    else:  # top60
        pool = [t for t in tickers if t["dollar_volume"] >= 5_000_000.0]
        if not pool and tickers:
            pool = list(tickers)
        pool.sort(key=lambda r: -r["dollar_volume"])
        pool = pool[:60]

    rows: list[dict[str, Any]] = []
    for t in pool:
        last_p = t["last_price"]
        high_p = t.get("high")
        low_p = t.get("low")
        chg = t.get("change_pct")
        dvol = float(t.get("dollar_volume") or 0.0)

        range_pct: float | None = None
        if high_p is not None and low_p is not None and low_p > 0:
            range_pct = round((high_p - low_p) / low_p * 100.0, 2)

        tags: list[str] = []
        if chg is not None:
            if chg >= 12.0:
                tags.append("暴涨异动")
            elif chg >= 6.0:
                tags.append("强势拉升")
            elif chg <= -12.0:
                tags.append("暴跌异动")
            elif chg <= -6.0:
                tags.append("剧烈回调")
        if range_pct is not None and range_pct >= 10.0:
            tags.append("高振幅")
        if dvol >= 200_000_000.0:
            tags.append("巨量活跃")

        rows.append({
            "symbol": t["symbol"],
            "base_asset": t["base_asset"],
            "market": "crypto",
            "last_price": last_p,
            "prev_close": t.get("prev_close"),
            "open": t.get("open"),
            "high_24h": high_p,
            "low_24h": low_p,
            "change_pct": round(float(chg), 2) if chg is not None else None,
            "gap_pct": None,
            "range_pct": range_pct,
            "volume": float(t.get("volume") or 0.0),
            "dollar_volume": round(dvol, 2),
            "tags": tags,
            "source": t.get("source", source_name),
        })

    sb = str(sort_by or "gainers").strip().lower()
    if sb == "losers":
        rows.sort(key=lambda r: (r["change_pct"] is None, r["change_pct"] if r["change_pct"] is not None else 9999.0))
    elif sb in ("volatility", "gap_up"):
        rows.sort(key=lambda r: (r["range_pct"] is None, -(r["range_pct"] if r["range_pct"] is not None else -9999.0)))
    elif sb in ("abs_move", "gap_down"):
        rows.sort(key=lambda r: (r["change_pct"] is None, -abs(r["change_pct"]) if r["change_pct"] is not None else 0.0))
    elif sb == "active":
        rows.sort(key=lambda r: -r["dollar_volume"])
    else:  # gainers
        rows.sort(key=lambda r: (r["change_pct"] is None, -(r["change_pct"] if r["change_pct"] is not None else -9999.0)))

    now_utc = datetime.now(timezone.utc)
    warning = None
    if not rows and source_name == "offline_fallback":
        warning = "加密货币实时行情源暂不可达（Binance/Gate/OKX 均超时），请检查网络或代理设置。"

    return {
        "as_of_et": now_utc.strftime("%Y-%m-%d %H:%M UTC"),
        "session": "CRYPTO_24_7",
        "market": "crypto",
        "preset": f"crypto_{uni}",
        "sort_by": sb,
        "source": source_name,
        "total_scanned": len(rows),
        "abnormal_count": sum(1 for r in rows if r["tags"]),
        "warning": warning,
        "rows": rows[: max(1, min(100, int(limit)))],
    }


def scan_us_movers(
    *,
    preset: str = "core",
    symbols: list[str] | None = None,
    sort_by: str = "gainers",
    limit: int = 30,
) -> dict[str, Any]:
    """扫描美股池或加密货币永续池的涨跌幅、跳空/振幅与活跃度。"""
    preset_key = str(preset or "core").strip().lower()
    if not symbols and preset_key in _CRYPTO_PRESET_ALIASES:
        res = scan_crypto_movers(
            universe=_CRYPTO_PRESET_ALIASES[preset_key],
            sort_by=sort_by,
            limit=limit,
        )
        res["preset"] = preset
        return res
    provider = USMarketProvider()
    target = (
        [normalize_us_symbol(s) for s in symbols if s and s.strip()]
        if symbols
        else get_us_preset_symbols(preset)[:60]
    )
    quotes = provider.get_realtime(target)

    rows: list[dict[str, Any]] = []
    for q in quotes:
        last_p = q.get("last_price")
        prev_c = q.get("prev_close")
        open_p = q.get("open")
        high_p = q.get("high")
        low_p = q.get("low")
        vol = float(q.get("volume") or 0.0)
        chg = q.get("change_pct")

        gap_pct: float | None = None
        if open_p is not None and prev_c and prev_c > 0:
            gap_pct = round((open_p - prev_c) / prev_c * 100.0, 2)

        range_pct: float | None = None
        if high_p is not None and low_p is not None and prev_c and prev_c > 0:
            range_pct = round((high_p - low_p) / prev_c * 100.0, 2)

        dollar_vol = round(last_p * vol, 2) if last_p is not None else 0.0

        # 异动标签
        tags: list[str] = []
        if gap_pct is not None and gap_pct >= 2.0:
            tags.append("高开跳空")
        elif gap_pct is not None and gap_pct <= -2.0:
            tags.append("低开跳空")
        if chg is not None and chg >= 4.0:
            tags.append("强势大涨")
        elif chg is not None and chg <= -4.0:
            tags.append("显著回调")
        if range_pct is not None and range_pct >= 5.0:
            tags.append("高振幅")

        rows.append({
            "symbol": q["symbol"],
            "last_price": last_p,
            "prev_close": prev_c,
            "open": open_p,
            "change_pct": round(float(chg), 2) if chg is not None else None,
            "gap_pct": gap_pct,
            "range_pct": range_pct,
            "volume": vol,
            "dollar_volume": dollar_vol,
            "tags": tags,
            "source": q.get("source", "yfinance"),
        })

    if sort_by == "losers":
        rows.sort(key=lambda r: (r["change_pct"] is None, r["change_pct"] if r["change_pct"] is not None else 9999.0))
    elif sort_by == "gap_up":
        rows.sort(key=lambda r: (r["gap_pct"] is None, -(r["gap_pct"] if r["gap_pct"] is not None else -9999.0)))
    elif sort_by == "gap_down":
        rows.sort(key=lambda r: (r["gap_pct"] is None, r["gap_pct"] if r["gap_pct"] is not None else 9999.0))
    elif sort_by == "active":
        rows.sort(key=lambda r: -r["dollar_volume"])
    else:  # gainers
        rows.sort(key=lambda r: (r["change_pct"] is None, -(r["change_pct"] if r["change_pct"] is not None else -9999.0)))

    now_et = us_now()
    return {
        "as_of_et": now_et.strftime("%Y-%m-%d %H:%M ET"),
        "session": str(current_us_session(now_et)),
        "preset": preset,
        "sort_by": sort_by,
        "total_scanned": len(rows),
        "rows": rows[: max(1, min(100, limit))],
    }


def compute_max_pain(chain: list[dict[str, Any]]) -> float | None:
    """根据期权链各行权价的 Call/Put 未平仓量 (OI) 计算到期最大痛点行权价 (Max Pain)。"""
    strikes_oi: dict[float, list[float]] = {}  # strike -> [call_oi, put_oi]
    for c in chain:
        try:
            k = float(c.get("strikePrice") or c.get("strike") or 0)
        except (TypeError, ValueError):
            continue
        if k <= 0:
            continue
        oi = float(c.get("openInterest") or c.get("open_interest") or 0)
        ctype = str(c.get("contractType") or c.get("type") or "").upper()
        slot = strikes_oi.setdefault(k, [0.0, 0.0])
        if ctype == "CALL":
            slot[0] += max(0.0, oi)
        elif ctype == "PUT":
            slot[1] += max(0.0, oi)

    if not strikes_oi:
        return None
    total_oi = sum(v[0] + v[1] for v in strikes_oi.values())
    if total_oi <= 0:
        return None

    strikes = sorted(strikes_oi.keys())
    best_strike: float | None = None
    min_payout: float | None = None
    for settle in strikes:
        payout = 0.0
        for k, (call_oi, put_oi) in strikes_oi.items():
            if settle > k and call_oi > 0:
                payout += (settle - k) * call_oi
            elif settle < k and put_oi > 0:
                payout += (k - settle) * put_oi
        if min_payout is None or payout < min_payout:
            min_payout = payout
            best_strike = settle
    return best_strike


def analyze_us_options_activity(
    symbol: str,
    expiration: str | None = None,
) -> dict[str, Any]:
    """计算美股指定标的的期权情绪 (Put/Call Ratio)、Max Pain、ATM IV、预期波动与异动合约榜。"""
    sym = normalize_us_symbol(symbol)
    provider = USMarketProvider()

    # 1. 获取现价
    quotes = provider.get_realtime([sym])
    underlying_price = quotes[0].get("last_price") if quotes else None

    # 2. 获取到期日列表
    expirations = provider.get_option_expirations(sym)
    exp_dates = [e["expirationDate"] for e in expirations if e.get("expirationDate")]
    chosen_exp = expiration if (expiration and expiration in exp_dates) else (exp_dates[0] if exp_dates else None)

    if not chosen_exp:
        return {
            "symbol": sym,
            "underlying_price": underlying_price,
            "expiration": None,
            "expirations": [],
            "summary": None,
            "unusual_contracts": [],
            "error": "暂无可用期权到期日数据",
        }

    chain = provider.get_option_chain_quotes(sym, chosen_exp)
    if not chain:
        return {
            "symbol": sym,
            "underlying_price": underlying_price,
            "expiration": chosen_exp,
            "expirations": exp_dates[:12],
            "summary": None,
            "unusual_contracts": [],
            "error": "该到期日暂无期权链报价",
        }

    call_vol = 0.0
    put_vol = 0.0
    call_oi = 0.0
    put_oi = 0.0
    unusual: list[dict[str, Any]] = []

    # 查找 ATM 合约以估算 ATM IV 和 Straddle Expected Move
    atm_call: dict[str, Any] | None = None
    atm_put: dict[str, Any] | None = None
    best_call_dist = float("inf")
    best_put_dist = float("inf")

    for row in chain:
        ctype = str(row.get("contractType") or "").upper()
        strike = float(row.get("strikePrice") or 0.0)
        vol = float(row.get("volume") or 0.0)
        oi = float(row.get("openInterest") or 0.0)
        iv = row.get("impliedVolatility")
        last_p = row.get("lastPrice")
        bid = row.get("bid")
        ask = row.get("ask")
        mid = (
            (float(bid) + float(ask)) / 2.0
            if bid is not None and ask is not None and float(ask) > 0
            else (float(last_p) if last_p is not None else None)
        )

        if ctype == "CALL":
            call_vol += vol
            call_oi += oi
            if underlying_price and strike > 0:
                dist = abs(strike - underlying_price)
                if dist < best_call_dist:
                    best_call_dist = dist
                    atm_call = {"iv": iv, "mid": mid, "strike": strike}
        elif ctype == "PUT":
            put_vol += vol
            put_oi += oi
            if underlying_price and strike > 0:
                dist = abs(strike - underlying_price)
                if dist < best_put_dist:
                    best_put_dist = dist
                    atm_put = {"iv": iv, "mid": mid, "strike": strike}

        if vol >= 50:
            vol_oi = round(vol / max(oi, 1.0), 2)
            unusual.append({
                "contract": row.get("symbol") or f"{sym}_{chosen_exp}_{ctype}_{strike}",
                "contract_type": ctype,
                "strike": strike,
                "last_price": round(float(last_p), 2) if last_p is not None else None,
                "bid": round(float(bid), 2) if bid is not None else None,
                "ask": round(float(ask), 2) if ask is not None else None,
                "volume": int(vol),
                "open_interest": int(oi),
                "vol_oi_ratio": vol_oi,
                "iv_pct": round(float(iv) * 100.0, 1) if iv is not None else None,
                "premium_usd": round(vol * (mid or 0.0) * 100.0, 0),
                "is_unusual": vol_oi >= 1.5 and vol >= 200,
            })

    # 优先按是否异动 + 成交额 + Vol/OI 排序
    unusual.sort(key=lambda r: (not r["is_unusual"], -r["premium_usd"], -r["vol_oi_ratio"]))

    max_pain = compute_max_pain(chain)
    max_pain_diff_pct = (
        round((max_pain - underlying_price) / underlying_price * 100.0, 2)
        if max_pain is not None and underlying_price and underlying_price > 0
        else None
    )

    iv_vals = [float(x["iv"]) for x in (atm_call, atm_put) if x and x.get("iv") is not None]
    atm_iv_pct = round(sum(iv_vals) / len(iv_vals) * 100.0, 1) if iv_vals else None

    expected_move_pct: float | None = None
    if atm_call and atm_put and atm_call.get("mid") and atm_put.get("mid") and underlying_price:
        straddle = float(atm_call["mid"]) + float(atm_put["mid"])
        expected_move_pct = round(straddle / underlying_price * 100.0, 2)

    pcr_vol = round(put_vol / call_vol, 2) if call_vol > 0 else None
    pcr_oi = round(put_oi / call_oi, 2) if call_oi > 0 else None

    sentiment = "中性偏均衡"
    if pcr_vol is not None:
        if pcr_vol < 0.7:
            sentiment = "偏多 (Call 活跃)"
        elif pcr_vol > 1.15:
            sentiment = "偏空 / 对冲升温 (Put 活跃)"

    return {
        "symbol": sym,
        "underlying_price": underlying_price,
        "expiration": chosen_exp,
        "expirations": exp_dates[:12],
        "summary": {
            "total_contracts": len(chain),
            "call_volume": int(call_vol),
            "put_volume": int(put_vol),
            "call_oi": int(call_oi),
            "put_oi": int(put_oi),
            "put_call_vol_ratio": pcr_vol,
            "put_call_oi_ratio": pcr_oi,
            "max_pain": max_pain,
            "max_pain_diff_pct": max_pain_diff_pct,
            "atm_iv_pct": atm_iv_pct,
            "expected_move_pct": expected_move_pct,
            "sentiment": sentiment,
        },
        "unusual_contracts": unusual[:20],
        "updated_at": int(datetime.now().timestamp() * 1000),
    }


def build_us_market_recap(repo: Any = None) -> dict[str, Any]:
    """生成美股结构化盘后/实时复盘摘要与 Markdown 简报（供前端与 AI 助手复用）。"""
    from app.services.us_regime import get_us_market_regime

    regime = get_us_market_regime(repo=repo, history_days=20)
    movers_up = scan_us_movers(preset="core", sort_by="gainers", limit=5)
    movers_dn = scan_us_movers(preset="core", sort_by="losers", limit=5)

    idx_lines = [
        f"- **{i['symbol']}** ({i['name']}): `${i['last_price']}` ({'+' if (i['change_pct'] or 0) >= 0 else ''}{i['change_pct']}%)"
        for i in regime["indices"]
        if i.get("last_price") is not None
    ]
    top_sec = regime["sector_summary"]["leaders"]
    bot_sec = regime["sector_summary"]["laggards"]
    top_sec_str = " / ".join(f"{s['symbol']} {s['name']} ({s['change_pct']}%)" for s in top_sec if s.get("change_pct") is not None)
    bot_sec_str = " / ".join(f"{s['symbol']} {s['name']} ({s['change_pct']}%)" for s in bot_sec if s.get("change_pct") is not None)

    gainers_str = "、".join(
        f"{r['symbol']} ({'+' if (r['change_pct'] or 0) >= 0 else ''}{r['change_pct']}%)"
        for r in movers_up["rows"][:5]
        if r.get("change_pct") is not None
    )
    losers_str = "、".join(
        f"{r['symbol']} ({r['change_pct']}%)"
        for r in movers_dn["rows"][:5]
        if r.get("change_pct") is not None
    )

    markdown = "\n".join([
        f"### 美股复盘简报 ({regime['as_of_et']} · {regime['session']})",
        f"- **市场周期**: **{regime['phase']['label']}**（情绪分 {regime['phase']['score']}/100）· VIX `{regime['vix']['last_price']}` ({regime['vix']['zone']['label']})",
        f"- **交易应对**: {regime['phase']['action']}",
        "",
        "#### 四大宽基指数",
        *idx_lines,
        "",
        f"#### 11 大 GICS 行业轮动 (涨 {regime['sector_summary']['advancing']} / 跌 {regime['sector_summary']['declining']})",
        f"- **领涨板块**: {top_sec_str or '暂无'}",
        f"- **领跌板块**: {bot_sec_str or '暂无'}",
        "",
        "#### 核心美股异动",
        f"- **领涨前列**: {gainers_str or '暂无'}",
        f"- **领跌前列**: {losers_str or '暂无'}",
    ])

    return {
        "as_of_et": regime["as_of_et"],
        "session": regime["session"],
        "phase": regime["phase"],
        "vix": regime["vix"],
        "indices": regime["indices"],
        "sector_summary": regime["sector_summary"],
        "top_gainers": movers_up["rows"],
        "top_losers": movers_dn["rows"],
        "markdown": markdown,
    }
