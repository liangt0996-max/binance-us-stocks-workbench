"""P0 Hard Pre-Trade Risk Gate, Drawdown Brake, 4 Kill Switches & Trade Autopsy (MAE/MFE).

Pure deterministic Python — zero AI calls, zero external dependencies.
Inspired by maxdeg0/opus-5.6 risk/gate.py & coach/autopsy.py, adapted for
Binance US Stocks & Crypto Workbench.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

DEFAULT_LIMITS: dict[str, float] = {
    "risk_per_trade": 0.005,   # 0.5% account risk per trade
    "max_spread_bps": 25.0,    # reject if top-of-book spread > 25 bps
    "max_data_age_ms": 5000.0, # reject if quote older than 5 seconds
}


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
