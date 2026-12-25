"""P0/Phase-2 Hard Pre-Trade & Portfolio Risk Gate, Drawdown Brake, 4 Kill Switches & Trade Autopsy.

Pure deterministic Python — zero AI calls, zero external dependencies.
Upgraded in Phase 2 (v29) with portfolio-level mark-to-market & exposure controls:
  - Full multi-position MTM valuation (no frozen static notional on non-ticked symbols)
  - Total open risk-to-stop cap (`max_portfolio_risk_pct = 2.5%`)
  - Correlated directional bucket cap (`CRYPTO_BETA`, `US_TECH_BETA`, `METALS` <= 80% equity)
  - Gross leverage cap (`<= 1.5x`)
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

DEFAULT_LIMITS: dict[str, float] = {
    "risk_per_trade": 0.005,   # 0.5% account risk per trade
    "max_spread_bps": 25.0,    # reject if top-of-book spread > 25 bps
    "max_data_age_ms": 5000.0, # reject if quote older than 5 seconds
}

PORTFOLIO_LIMITS: dict[str, float] = {
    "max_portfolio_risk_pct": 0.025,       # max 2.5% of equity at risk across all open stops
    "max_correlated_notional_pct": 0.80,   # max 80% net directional notional in one beta bucket
    "max_gross_leverage": 1.50,            # max 1.5x gross notional / equity
}

_CRYPTO_BETA_COINS = {
    "BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "ADA", "AVAX", "LINK", "SUI", "ARB", "OP", "LTC", "BCH", "NEAR", "APT",
}
_US_TECH_BETA = {
    "NVDA", "AMD", "AAPL", "MSFT", "META", "GOOGL", "GOOG", "AMZN", "TSLA", "QQQ", "TQQQ", "AVGO", "MU", "TSM", "PLTR", "NFLX", "SOXX", "SMH",
}
_METALS_BETA = {"XAU", "XAUUSD", "GOLD", "GLD", "SLV", "XAG", "XAGUSD", "PAXG"}


def classify_risk_bucket(symbol: str) -> str:
    """Group correlated assets into risk buckets so BTC+ETH+SOL longs don't bypass exposure limits."""
    sym = str(symbol or "").upper().strip()
    base = sym
    for suf in ("USDT", "USDC", "USD", "-PERP", "PERP"):
        if base.endswith(suf) and len(base) > len(suf):
            base = base[: -len(suf)]
            break
    if base in _CRYPTO_BETA_COINS or sym.endswith(("USDT", "USDC")):
        return "CRYPTO_BETA"
    if sym in _US_TECH_BETA:
        return "US_TECH_BETA"
    if sym in _METALS_BETA or base in _METALS_BETA:
        return "METALS_BETA"
    return sym or "OTHER"


def drawdown_brake(drawdown: float) -> tuple[float, str]:
    """Stepped drawdown brake: deeper drawdown -> smaller position; >=15% forces flat."""
    dd = max(0.0, float(drawdown))
    if dd < 0.05:
        return 1.0, "正常全速 (1.0x)"
    if dd < 0.10:
        return 0.5, "一级降档 (0.5x)"
    if dd < 0.15:
        return 0.25, "二级降档 (0.25x)"
    return 0.0, "强制空仓 (0x · 需人工解锁)"


def compute_portfolio_mtm(
    *,
    cash: float,
    positions: list[dict[str, Any]],
    mark_prices: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Mark ALL open positions to market simultaneously and compute portfolio-level risk metrics."""
    marks = {str(k).upper(): float(v) for k, v in (mark_prices or {}).items() if float(v or 0.0) > 0}
    total_mtm = float(cash)
    total_unrealized = 0.0
    total_open_risk_usd = 0.0
    gross_notional = 0.0
    bucket_net_notional: dict[str, float] = {}

    for p in positions or []:
        sym = str(p.get("symbol") or "").upper()
        entry = float(p.get("entry_price") or 0.0)
        units = float(p.get("units") or 0.0)
        notional = float(p.get("notional") or (entry * units))
        margin_used = float(p.get("margin_used") or 0.0)
        if margin_used <= 0:
            margin_used = notional
        sl = float(p.get("stop_loss") or 0.0)
        funding = float(p.get("funding_accrued") or 0.0)
        is_short = str(p.get("side") or "long").lower() == "short"
        sign = -1.0 if is_short else 1.0

        mark = marks.get(sym) or float(p.get("last_mark_price") or 0.0) or entry
        unrealized = (mark - entry) * units * sign - funding
        total_unrealized += unrealized
        total_mtm += margin_used + unrealized

        cur_notional = abs(mark * units) if mark > 0 and units > 0 else abs(notional)
        gross_notional += cur_notional
        bkt = classify_risk_bucket(sym)
        bucket_net_notional[bkt] = bucket_net_notional.get(bkt, 0.0) + cur_notional * sign

        # Risk-to-stop from current mark price (if already past stop, use current loss distance)
        if sl > 0 and units > 0:
            dist = max(0.0, (sl - mark) if is_short else (mark - sl))
            total_open_risk_usd += dist * units
        elif units > 0:
            # Fallback 5% risk estimate if position somehow lacks a stop
            total_open_risk_usd += cur_notional * 0.05

    safe_eq = max(total_mtm, 1e-6)
    return {
        "equity": round(safe_eq, 2),
        "cash": round(float(cash), 2),
        "unrealized_pnl": round(total_unrealized, 2),
        "open_positions": len(positions or []),
        "open_risk_usd": round(total_open_risk_usd, 2),
        "open_risk_pct": round((total_open_risk_usd / safe_eq) * 100.0, 2),
        "gross_notional": round(gross_notional, 2),
        "gross_leverage": round(gross_notional / safe_eq, 2),
        "bucket_net_notional": {k: round(v, 2) for k, v in bucket_net_notional.items()},
    }


def evaluate_portfolio_risk(
    *,
    equity: float,
    positions: list[dict[str, Any]],
    candidate_symbol: str,
    candidate_side: str,
    candidate_notional: float,
    candidate_risk_usd: float,
    mark_prices: dict[str, float] | None = None,
    limits: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Portfolio-level hard gate: total open risk, correlated bucket exposure, and gross leverage."""
    cfg = {**PORTFOLIO_LIMITS, **(limits or {})}
    safe_eq = max(float(equity), 1e-6)
    mtm = compute_portfolio_mtm(cash=0.0, positions=positions, mark_prices=mark_prices)

    projected_risk_usd = float(mtm["open_risk_usd"]) + max(0.0, float(candidate_risk_usd))
    projected_risk_pct = projected_risk_usd / safe_eq

    if projected_risk_pct > cfg["max_portfolio_risk_pct"]:
        return {
            "allowed": False,
            "reason": (
                f"PortfolioRiskCap: 组合总风险敞口 {projected_risk_pct * 100:.2f}% "
                f"超过上限 {cfg['max_portfolio_risk_pct'] * 100:.2f}%"
            ),
            "projected_risk_pct": round(projected_risk_pct * 100.0, 2),
            "projected_leverage": round((float(mtm["gross_notional"]) + abs(candidate_notional)) / safe_eq, 2),
            "bucket": classify_risk_bucket(candidate_symbol),
        }

    sign = -1.0 if str(candidate_side or "long").lower() == "short" else 1.0
    bkt = classify_risk_bucket(candidate_symbol)
    cur_bkt_net = float(mtm["bucket_net_notional"].get(bkt, 0.0))
    projected_bkt_net = abs(cur_bkt_net + abs(float(candidate_notional)) * sign)
    projected_bkt_pct = projected_bkt_net / safe_eq

    if projected_bkt_pct > cfg["max_correlated_notional_pct"]:
        return {
            "allowed": False,
            "reason": (
                f"CorrelatedBucketCap: {bkt} 同向净敞口 {projected_bkt_pct * 100:.1f}% "
                f"超过上限 {cfg['max_correlated_notional_pct'] * 100:.0f}%"
            ),
            "projected_risk_pct": round(projected_risk_pct * 100.0, 2),
            "projected_leverage": round((float(mtm["gross_notional"]) + abs(candidate_notional)) / safe_eq, 2),
            "bucket": bkt,
        }

    projected_leverage = (float(mtm["gross_notional"]) + abs(float(candidate_notional))) / safe_eq
    if projected_leverage > cfg["max_gross_leverage"]:
        return {
            "allowed": False,
            "reason": (
                f"GrossLeverageCap: 组合总杠杆 {projected_leverage:.2f}x "
                f"超过上限 {cfg['max_gross_leverage']:.2f}x"
            ),
            "projected_risk_pct": round(projected_risk_pct * 100.0, 2),
            "projected_leverage": round(projected_leverage, 2),
            "bucket": bkt,
        }

    return {
        "allowed": True,
        "reason": None,
        "projected_risk_pct": round(projected_risk_pct * 100.0, 2),
        "projected_leverage": round(projected_leverage, 2),
        "bucket": bkt,
    }


@dataclass
class PreTradeResult:
    allowed: bool
    reason: str | None
    recommended_units: float
    recommended_notional: float
    risk_usd: float
    drawdown_pct: float
    brake_scale: float
    brake_label: str
    spread_bps: float
    data_age_ms: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_pre_trade(
    *,
    equity: float,
    peak: float,
    entry: float,
    stop: float,
    spread_bps: float = 2.0,
    data_age_ms: float = 0.0,
    round_trip_cost_bps: float = 0.0,
    min_stop_to_cost_ratio: float = 4.0,
    limits: dict[str, float] | None = None,
) -> PreTradeResult:
    """Every order passes through this deterministic risk gate before execution."""
    cfg = {**DEFAULT_LIMITS, **(limits or {})}
    safe_peak = max(float(peak), float(equity), 1e-9)
    dd = max(0.0, 1.0 - float(equity) / safe_peak)
    scale, brake_label = drawdown_brake(dd)

    def _reject(reason: str) -> PreTradeResult:
        return PreTradeResult(
            allowed=False,
            reason=reason,
            recommended_units=0.0,
            recommended_notional=0.0,
            risk_usd=0.0,
            drawdown_pct=round(dd * 100.0, 2),
            brake_scale=scale,
            brake_label=brake_label,
            spread_bps=round(float(spread_bps), 2),
            data_age_ms=round(float(data_age_ms), 1),
        )

    if data_age_ms > cfg["max_data_age_ms"]:
        return _reject(f"StaleData: 行情延迟 {data_age_ms:.0f}ms 超过上限 {cfg['max_data_age_ms']:.0f}ms")
    if spread_bps > cfg["max_spread_bps"]:
        return _reject(f"SpreadTooWide: 盘口点差 {spread_bps:.1f}bps 超过上限 {cfg['max_spread_bps']:.1f}bps")
    if entry <= 0:
        return _reject("BadEntry: 入场价必须大于 0")
    risk_per_unit = abs(float(entry) - float(stop))
    if risk_per_unit <= 0.0:
        return _reject("BadStop: 止损价不能等于入场价")
    if round_trip_cost_bps > 0.0 and min_stop_to_cost_ratio > 0.0:
        stop_bps = (risk_per_unit / float(entry)) * 1e4
        min_req_bps = float(round_trip_cost_bps) * float(min_stop_to_cost_ratio)
        if stop_bps < min_req_bps:
            return _reject(
                f"FrictionTooHigh: 止损距离 {stop_bps:.1f}bps 不足双边摩擦 {round_trip_cost_bps:.1f}bps 的 "
                f"{min_stop_to_cost_ratio:.0f} 倍（最低需 {min_req_bps:.1f}bps），建议切换 4h/1d 周期"
            )
    if scale == 0.0:
        return _reject(f"DrawdownFlat: 当前回撤 {dd * 100:.2f}% >= 15%，已强制空仓等待人工恢复")

    risk_usd = float(equity) * float(cfg["risk_per_trade"]) * scale
    units = risk_usd / risk_per_unit
    notional = units * float(entry)
    return PreTradeResult(
        allowed=True,
        reason=None,
        recommended_units=round(units, 6),
        recommended_notional=round(notional, 2),
        risk_usd=round(risk_usd, 2),
        drawdown_pct=round(dd * 100.0, 2),
        brake_scale=scale,
        brake_label=brake_label,
        spread_bps=round(float(spread_bps), 2),
        data_age_ms=round(float(data_age_ms), 1),
    )


def evaluate_kill_switches(
    *,
    day_pnl_pct: float = 0.0,
    silent_minutes: float = 0.0,
    order_size: float = 0.0,
    normal_size: float = 0.0,
    promotions_this_week: int = 0,
) -> list[dict[str, Any]]:
    """Evaluate all 4 hard kill switches; returns list of switch states."""
    switches = [
        {
            "code": "DAILY_LOSS",
            "label": "单日亏损熔断 (-2%)",
            "tripped": day_pnl_pct <= -0.02,
            "detail": f"当日盈亏 {day_pnl_pct * 100:+.2f}%（阈值 -2.00%）",
        },
        {
            "code": "HEARTBEAT",
            "label": "心跳静默熔断 (120m)",
            "tripped": silent_minutes >= 120.0,
            "detail": f"距上次心跳 {silent_minutes:.0f} 分钟（阈值 120 分钟）",
        },
        {
            "code": "FAT_FINGER",
            "label": "胖手指单量拦截 (>3x)",
            "tripped": normal_size > 0 and order_size > 3.0 * normal_size,
            "detail": (
                f"当前单量 {order_size:.2f} vs 常态 {normal_size:.2f}"
                if normal_size > 0
                else "未触发（无常态基准超限）"
            ),
        },
        {
            "code": "COACH_LOCK",
            "label": "周策略晋升锁 (≤1次/周)",
            "tripped": promotions_this_week > 1,
            "detail": f"本周晋升 {promotions_this_week} 次（上限 1 次）",
        },
    ]
    return switches


def evaluate_trade_autopsy(
    *,
    side: str,
    expected_fill: float,
    actual_fill: float,
    stop_loss: float,
    exit_price: float,
    worst_price: float,
    best_price: float,
    costs: float = 0.0,
) -> dict[str, Any]:
    """Compute post-trade quantitative autopsy metrics (MAE_R, MFE_R, PnL_R, slippage_bps)."""
    is_long = side.lower() == "long"
    risk_unit = max(abs(actual_fill - stop_loss), 1e-9)
    slip_bps = (
        ((actual_fill - expected_fill) / max(expected_fill, 1e-9))
        * (1.0 if is_long else -1.0)
        * 1e4
    )
    if is_long:
        mae_r = (worst_price - actual_fill) / risk_unit
        mfe_r = (best_price - actual_fill) / risk_unit
        pnl_r = (exit_price - actual_fill) / risk_unit
    else:
        mae_r = (actual_fill - worst_price) / risk_unit
        mfe_r = (actual_fill - best_price) / risk_unit
        pnl_r = (actual_fill - exit_price) / risk_unit

    if pnl_r > 0:
        diagnosis = "顺风达标" if mfe_r - pnl_r < 0.8 else "盈利但回吐偏大"
    elif mfe_r >= 1.0:
        diagnosis = "浮盈回吐未锁利"
    elif mae_r <= -1.0 and mfe_r >= 0.4:
        diagnosis = "止损过窄被扫"
    else:
        diagnosis = "方向失效"

    return {
        "slippage_bps": round(slip_bps, 2),
        "mae_r": round(mae_r, 2),
        "mfe_r": round(mfe_r, 2),
        "pnl_r": round(pnl_r, 2),
        "costs": round(float(costs), 4),
        "diagnosis": diagnosis,
    }
