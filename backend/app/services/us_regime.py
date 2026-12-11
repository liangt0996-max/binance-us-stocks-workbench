"""美股市场周期与宽度分析引擎 (US Market Regime & Breadth).

替代原版基于 A 股涨停/连板/ST/沪深股通的 regime_builder，构建符合美股交易特征的宏观情绪与宽度指标：
- 恐慌指数 VIX (^VIX) 区间与单日波动
- 四大宽基指数 ETF (SPY / QQQ / DIA / IWM) 趋势与涨跌
- 11 大 GICS 行业 SPDR ETF 轮动宽度 (上涨板块占比、领涨/领跌板块)
- 本地美股池市场宽度 (涨跌家数、% Above MA20、% Above MA50、近 250 日新高/新低及历史时序)
- 美股市场周期综合判定 (risk_on / rotation / caution / risk_off / panic) 与仓位建议
"""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any

import polars as pl
from tivelo_market_us.rules import US_CORE_INDEX_NAMES, US_CORE_INDEX_SYMBOLS

from app.data_providers.us_market_provider import USMarketProvider
from app.market_time import current_us_session, us_now

logger = logging.getLogger(__name__)

US_PHASE_META: dict[str, dict[str, str]] = {
    "risk_on": {
        "label": "Risk-On 主升多头",
        "meaning": "VIX 处于低位区间，宽基与多数 GICS 板块共振走强，市场宽度健康扩张",
        "action": "顺势持股 · 优先科技/成长主线与强势突破标的，可适度放大仓位",
        "tone": "bull",
    },
    "rotation": {
        "label": "结构轮动",
        "meaning": "指数整体温和，但板块分化明显，资金在成长、价值与防御行业间切换",
        "action": "精选领涨行业 ETF 与个股 · 控制追高，关注高 RS 动量轮动",
        "tone": "accent",
    },
    "caution": {
        "label": "高位震荡 / 警惕",
        "meaning": "VIX 抬升或上涨宽度走弱，指数与个股开始背离，短线波动加剧",
        "action": "收紧止损与单笔仓位 · 兑现高位浮盈，避免杠杆追涨",
        "tone": "warning",
    },
    "risk_off": {
        "label": "Risk-Off 避险防守",
        "meaning": "VIX 突破警戒线且多数板块承压，市场宽度跌破中轴，风险偏好显著收缩",
        "action": "降低净多头敞口 · 转向防御板块 (XLP/XLU/XLV)、现金或保护性 Put 对冲",
        "tone": "bear",
    },
    "panic": {
        "label": "恐慌出清 / 极端波动",
        "meaning": "VIX 飙升至恐慌高位 (>30) 且普跌扩散，流动性冲击占主导",
        "action": "严控回撤 · 以观望为主，等待 VIX 见顶回落与宽度底背离信号",
        "tone": "bear",
    },
}


def _vix_zone(vix_price: float | None) -> dict[str, str]:
    if vix_price is None:
        return {"code": "unknown", "label": "暂无数据", "tone": "muted"}
    if vix_price < 15:
        return {"code": "calm", "label": "低波乐观 (<15)", "tone": "bull"}
    if vix_price < 20:
        return {"code": "normal", "label": "常态偏多 (15-20)", "tone": "accent"}
    if vix_price < 30:
        return {"code": "elevated", "label": "波动加剧 (20-30)", "tone": "warning"}
    return {"code": "panic", "label": "极端恐慌 (>30)", "tone": "bear"}


def _fetch_vix_snapshot() -> dict[str, Any]:
    try:
        import yfinance as yf
        fi = yf.Ticker("^VIX").fast_info
        last_price = float(fi.get("lastPrice")) if fi.get("lastPrice") is not None else None
        prev_close = float(fi.get("previousClose")) if fi.get("previousClose") is not None else None
        change_pct = (
            round((last_price - prev_close) / prev_close * 100.0, 2)
            if last_price is not None and prev_close and prev_close > 0
            else None
        )
        return {
            "symbol": "^VIX",
            "last_price": round(last_price, 2) if last_price is not None else None,
            "prev_close": round(prev_close, 2) if prev_close is not None else None,
            "change_pct": change_pct,
            "zone": _vix_zone(last_price),
        }
    except Exception as exc:  # noqa: BLE001
        logger.debug("VIX snapshot fetch failed: %s", exc)
        return {
            "symbol": "^VIX",
            "last_price": None,
            "prev_close": None,
            "change_pct": None,
            "zone": _vix_zone(None),
        }


def _compute_local_breadth(repo: Any, history_days: int = 45) -> dict[str, Any]:
    """从本地 kline_daily 分区计算美股池市场宽度与历史时序。"""
    empty = {
        "available": False,
        "latest_date": None,
        "universe_size": 0,
        "advancers": 0,
        "decliners": 0,
        "unchanged": 0,
        "advance_ratio_pct": None,
        "above_ma20_pct": None,
        "above_ma50_pct": None,
        "new_high_52w": 0,
        "new_low_52w": 0,
        "history": [],
    }
    store = getattr(repo, "store", None)
    data_dir = getattr(store, "data_dir", None)
    if data_dir is None:
        return empty
    daily_dir = Path(data_dir) / "kline_daily"
    if not daily_dir.exists():
        return empty
    files = list(daily_dir.glob("date=*/part.parquet")) + list(daily_dir.glob("*.parquet"))
    if not files:
        return empty

    try:
        df = pl.scan_parquet(str(daily_dir / "**" / "*.parquet")).select(
            ["symbol", "date", "close", "high", "low"]
        ).collect()
    except Exception as exc:  # noqa: BLE001
        logger.debug("Local breadth read failed: %s", exc)
        return empty

    if df.is_empty():
        return empty

    # 仅保留美股标的 (排除带 .SH/.SZ/.BJ 后缀的 A 股残留)
    df = df.filter(
        ~pl.col("symbol").str.ends_with(".SH")
        & ~pl.col("symbol").str.ends_with(".SZ")
        & ~pl.col("symbol").str.ends_with(".BJ")
    ).sort(["symbol", "date"])
    if df.is_empty():
        return empty

    df = df.with_columns([
        pl.col("close").shift(1).over("symbol").alias("prev_close"),
        pl.col("close").rolling_mean(window_size=20, min_samples=10).over("symbol").alias("ma20"),
        pl.col("close").rolling_mean(window_size=50, min_samples=20).over("symbol").alias("ma50"),
        pl.col("high").rolling_max(window_size=250, min_samples=60).over("symbol").alias("high_250"),
        pl.col("low").rolling_min(window_size=250, min_samples=60).over("symbol").alias("low_250"),
    ]).with_columns([
        ((pl.col("close") - pl.col("prev_close")) / pl.col("prev_close") * 100.0).alias("ret_pct"),
        (pl.col("close") > pl.col("ma20")).alias("is_above_ma20"),
        (pl.col("close") > pl.col("ma50")).alias("is_above_ma50"),
        (pl.col("high") >= pl.col("high_250") * 0.999).alias("is_new_high"),
        (pl.col("low") <= pl.col("low_250") * 1.001).alias("is_new_low"),
    ])

    by_date = (
        df.group_by("date")
        .agg([
            pl.len().alias("total"),
            (pl.col("ret_pct") > 0).sum().alias("advancers"),
            (pl.col("ret_pct") < 0).sum().alias("decliners"),
            pl.col("is_above_ma20").mean().alias("above_ma20_ratio"),
            pl.col("is_above_ma50").mean().alias("above_ma50_ratio"),
            pl.col("is_new_high").sum().alias("new_high_52w"),
            pl.col("is_new_low").sum().alias("new_low_52w"),
        ])
        .sort("date")
    )

    spy_df = (
        df.filter(pl.col("symbol") == "SPY")
        .select(["date", pl.col("close").alias("spy_close"), pl.col("ret_pct").alias("spy_ret_pct")])
    )
    if not spy_df.is_empty():
        by_date = by_date.join(spy_df, on="date", how="left")

    recent = by_date.tail(max(10, history_days))
    if recent.is_empty():
        return empty

    history: list[dict[str, Any]] = []
    for row in recent.iter_rows(named=True):
        total = int(row["total"] or 0)
        adv = int(row["advancers"] or 0)
        dec = int(row["decliners"] or 0)
        ma20_r = row.get("above_ma20_ratio")
        ma50_r = row.get("above_ma50_ratio")
        spy_c = row.get("spy_close")
        spy_r = row.get("spy_ret_pct")
        history.append({
            "date": str(row["date"]),
            "total": total,
            "advancers": adv,
            "decliners": dec,
            "advance_ratio_pct": round(adv / total * 100.0, 1) if total > 0 else None,
            "above_ma20_pct": round(float(ma20_r) * 100.0, 1) if ma20_r is not None else None,
            "above_ma50_pct": round(float(ma50_r) * 100.0, 1) if ma50_r is not None else None,
            "new_high_52w": int(row.get("new_high_52w") or 0),
            "new_low_52w": int(row.get("new_low_52w") or 0),
            "spy_close": round(float(spy_c), 2) if spy_c is not None else None,
            "spy_ret_pct": round(float(spy_r), 2) if spy_r is not None else None,
        })

    latest = history[-1]
    unchanged = max(0, latest["total"] - latest["advancers"] - latest["decliners"])
    return {
        "available": True,
        "latest_date": latest["date"],
        "universe_size": latest["total"],
        "advancers": latest["advancers"],
        "decliners": latest["decliners"],
        "unchanged": unchanged,
        "advance_ratio_pct": latest["advance_ratio_pct"],
        "above_ma20_pct": latest["above_ma20_pct"],
        "above_ma50_pct": latest["above_ma50_pct"],
        "new_high_52w": latest["new_high_52w"],
        "new_low_52w": latest["new_low_52w"],
        "history": history,
    }


def classify_us_market_phase(
    *,
    vix_price: float | None,
    spy_change_pct: float | None,
    sector_adv_pct: float | None,
    above_ma50_pct: float | None,
) -> tuple[str, int]:
    """根据 VIX、SPY、行业宽度与 MA50 宽度综合评定美股市场周期与 0-100 情绪分。"""
    score = 50

    if vix_price is not None:
        if vix_price >= 30:
            score -= 35
        elif vix_price >= 22:
            score -= 18
        elif vix_price <= 15:
            score += 18
        elif vix_price <= 19:
            score += 8

    if spy_change_pct is not None:
        if spy_change_pct >= 0.8:
            score += 14
        elif spy_change_pct >= 0.1:
            score += 6
        elif spy_change_pct <= -1.2:
            score -= 16
        elif spy_change_pct <= -0.3:
            score -= 8

    if sector_adv_pct is not None:
        if sector_adv_pct >= 70:
            score += 14
        elif sector_adv_pct >= 55:
            score += 6
        elif sector_adv_pct <= 25:
            score -= 14
        elif sector_adv_pct <= 40:
            score -= 6

    if above_ma50_pct is not None:
        if above_ma50_pct >= 65:
            score += 12
        elif above_ma50_pct <= 35:
            score -= 12

    score = max(0, min(100, int(round(score))))

    if vix_price is not None and vix_price >= 30:
        return "panic", score
    if score >= 68:
        return "risk_on", score
    if score >= 52:
        return "rotation", score
    if score >= 36:
        return "caution", score
    return "risk_off", score


def get_us_market_regime(repo: Any = None, *, history_days: int = 45) -> dict[str, Any]:
    """汇总美股实时市场周期、VIX、四大宽基、11 行业板块宽度与本地池历史宽度。"""
    provider = USMarketProvider()

    vix = _fetch_vix_snapshot()
    idx_quotes = provider.get_realtime(list(US_CORE_INDEX_SYMBOLS))
    indices = []
    spy_chg: float | None = None
    for q in idx_quotes:
        sym = q["symbol"]
        chg = q.get("change_pct")
        if sym == "SPY":
            spy_chg = chg
        indices.append({
            "symbol": sym,
            "name": US_CORE_INDEX_NAMES.get(sym, sym),
            "last_price": q.get("last_price"),
            "change_pct": chg,
            "volume": q.get("volume"),
        })

    sectors = provider.get_sector_etf_quotes()
    sec_valid = [s for s in sectors if s.get("change_pct") is not None]
    sec_up = sum(1 for s in sec_valid if float(s["change_pct"]) > 0)
    sec_down = sum(1 for s in sec_valid if float(s["change_pct"]) < 0)
    sec_adv_pct = round(sec_up / len(sec_valid) * 100.0, 1) if sec_valid else None

    breadth = _compute_local_breadth(repo, history_days=history_days) if repo is not None else {
        "available": False,
        "latest_date": None,
        "universe_size": 0,
        "advancers": 0,
        "decliners": 0,
        "unchanged": 0,
        "advance_ratio_pct": None,
        "above_ma20_pct": None,
        "above_ma50_pct": None,
        "new_high_52w": 0,
        "new_low_52w": 0,
        "history": [],
    }

    phase_code, score = classify_us_market_phase(
        vix_price=vix.get("last_price"),
        spy_change_pct=spy_chg,
        sector_adv_pct=sec_adv_pct,
        above_ma50_pct=breadth.get("above_ma50_pct"),
    )
    phase_meta = US_PHASE_META[phase_code]

    now_et = us_now()
    return {
        "as_of_et": now_et.strftime("%Y-%m-%d %H:%M ET"),
        "session": str(current_us_session(now_et)),
        "phase": {
            "code": phase_code,
            "score": score,
            **phase_meta,
        },
        "vix": vix,
        "indices": indices,
        "sector_summary": {
            "total": len(sectors),
            "advancing": sec_up,
            "declining": sec_down,
            "advance_ratio_pct": sec_adv_pct,
            "leaders": sectors[:3],
            "laggards": list(reversed(sectors[-3:])) if len(sectors) >= 3 else [],
        },
        "sectors": sectors,
        "breadth": breadth,
        "updated_at": int(datetime.now().timestamp() * 1000),
    }
