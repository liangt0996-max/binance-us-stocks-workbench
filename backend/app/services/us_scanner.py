"""美股异动跳空扫描、期权异动/Max Pain 雷达与盘后复盘摘要引擎。

替代原 A 股集合竞价 (auction_scan) / A 股异动 (abnormal) / 龙虎榜复盘 (review) 模块：
- scan_us_movers: 盘前/盘中跳空 (Gap%)、涨跌幅、日内振幅与成交活跃扫描
- analyze_us_options_activity: Max Pain、Put/Call Ratio、ATM IV、Expected Move、Unusual Options Activity
- build_us_market_recap: 美股结构化盘后复盘摘要（供前端展示与 AI 助手上下文注入）
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from tivelo_market_us.rules import normalize_us_symbol

from app.data_providers.us_market_provider import USMarketProvider
from app.data_providers.us_universes import get_us_preset_symbols
from app.market_time import current_us_session, us_now

logger = logging.getLogger(__name__)


def scan_us_movers(
    *,
    preset: str = "core",
    symbols: list[str] | None = None,
    sort_by: str = "gainers",
    limit: int = 30,
) -> dict[str, Any]:
    """扫描美股池的涨跌幅、跳空缺口 (Gap%)、日内振幅与活跃度。"""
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
