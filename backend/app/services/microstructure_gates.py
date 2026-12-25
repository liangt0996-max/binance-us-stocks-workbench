"""Phase 7 High-SNR Microstructure Gates & Live Alpha-Decay Auto-Demote Monitor.

Provides three deterministic, zero-hallucination safety & falsification layers:
  1. Crypto Perpetual Crowding Gate: blocks chasing extreme Funding Rate + OI surges
  2. US Equity Earnings Blackout Gate: blocks new swing entries within [-6h, +24h] of earnings
  3. Rolling Alpha-Decay Monitor: compares rolling realized `pnl_r` & slippage against Walk-Forward
     OOS baselines and auto-demotes `live`/`paper` back to `shadow` on significant drift.
"""
from __future__ import annotations

import datetime
import json
import math
import time
import urllib.request
from pathlib import Path
from typing import Any

from app.services.workbench_db import connect_db, _get_kv, _set_kv, record_audit_db

_FUNDING_CACHE: dict[str, tuple[float, float]] = {}
_FUNDING_CACHE_TTL = 180.0


def _utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_binance_funding_rate(symbol: str, *, timeout_sec: float = 2.0) -> float | None:
    """Fast, fail-soft fetch of latest 8h Binance Futures funding rate (cached 3m)."""
    sym = symbol.upper().strip()
    now = time.time()
    cached = _FUNDING_CACHE.get(sym)
    if cached and (now - cached[0]) < _FUNDING_CACHE_TTL:
        return cached[1]
    try:
        url = f"https://fapi.binance.com/fapi/v1/premiumIndex?symbol={sym}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        rate = float(data.get("lastFundingRate"))
        _FUNDING_CACHE[sym] = (now, rate)
        return rate
    except Exception:
        return None


def evaluate_crypto_crowding_gate(
    *,
    symbol: str,
    side: str,
    funding_rate: float | None = None,
    oi_change_pct: float | None = None,
    fetch_live: bool = False,
) -> dict[str, Any]:
    """Block chasing into extreme crypto perpetual crowding (Funding Rate + OI surge).

    Thresholds (per 8h funding interval):
      - Extreme hard block: |funding_rate| >= 0.0008 (0.08%/8h, ~87% APR) in the same direction
      - Crowded combo block: |funding_rate| >= 0.0005 AND oi_change_pct >= 12.0%
      - Moderate warning (size_mult=0.5): |funding_rate| >= 0.0004 in the same direction
    """
    sym = symbol.upper().strip()
    s = str(side or "long").lower()
    rate = funding_rate
    if rate is None and fetch_live:
        rate = fetch_binance_funding_rate(sym)
    if rate is None:
        return {
            "allowed": True,
            "size_mult": 1.0,
            "degraded": True,
            "funding_rate": None,
            "oi_change_pct": oi_change_pct,
            "reason": "",
        }

    oi_chg = float(oi_change_pct) if oi_change_pct is not None else 0.0
    if s == "long":
        if rate >= 0.0008 or (rate >= 0.0005 and oi_chg >= 12.0):
            return {
                "allowed": False,
                "size_mult": 0.0,
                "degraded": False,
                "funding_rate": round(rate, 6),
                "oi_change_pct": round(oi_chg, 2),
                "reason": (
                    f"CryptoLongCrowded: {sym} 永续资金费率过热 ({rate*100:.3f}%/8h, OI变化 {oi_chg:+.1f}%)，"
                    "禁止高位追多"
                ),
            }
        if rate >= 0.0004:
            return {
                "allowed": True,
                "size_mult": 0.5,
                "degraded": False,
                "funding_rate": round(rate, 6),
                "oi_change_pct": round(oi_chg, 2),
                "reason": f"多头偏拥挤 ({rate*100:.3f}%/8h)，仓位自动减半",
            }
    else:
        if rate <= -0.0008 or (rate <= -0.0005 and oi_chg >= 12.0):
            return {
                "allowed": False,
                "size_mult": 0.0,
                "degraded": False,
                "funding_rate": round(rate, 6),
                "oi_change_pct": round(oi_chg, 2),
                "reason": (
                    f"CryptoShortCrowded: {sym} 永续负费率极值 ({rate*100:.3f}%/8h, OI变化 {oi_chg:+.1f}%)，"
                    "禁止低位追空防逼空"
                ),
            }
        if rate <= -0.0004:
            return {
                "allowed": True,
                "size_mult": 0.5,
                "degraded": False,
                "funding_rate": round(rate, 6),
                "oi_change_pct": round(oi_chg, 2),
                "reason": f"空头偏拥挤 ({rate*100:.3f}%/8h)，仓位自动减半",
            }

    return {
        "allowed": True,
        "size_mult": 1.0,
        "degraded": False,
        "funding_rate": round(rate, 6),
        "oi_change_pct": round(oi_chg, 2),
        "reason": "",
    }


def _parse_iso_ts(val: str | float | int | None) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    try:
        if len(s) == 10 and s[4] == "-" and s[7] == "-":
            dt = datetime.datetime.strptime(s, "%Y-%m-%d").replace(
                hour=20, minute=0, tzinfo=datetime.timezone.utc
            )
            return dt.timestamp()
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


def get_earnings_calendar(data_dir: Path) -> dict[str, str]:
    """Return {SYMBOL: ISO_DATETIME} map of upcoming US equity earnings dates."""
    with connect_db(data_dir) as conn:
        cal = _get_kv(conn, "earnings_calendar", {}) or {}
    return {str(k).upper(): str(v) for k, v in cal.items() if v}


def set_earnings_calendar(data_dir: Path, entries: dict[str, str]) -> dict[str, str]:
    """Merge/update upcoming US equity earnings dates in SQLite KV."""
    cal = get_earnings_calendar(data_dir)
    for k, v in (entries or {}).items():
        sym = str(k).upper().strip()
        if not sym:
            continue
        if not v:
            cal.pop(sym, None)
        else:
            cal[sym] = str(v).strip()
    with connect_db(data_dir) as conn:
        _set_kv(conn, "earnings_calendar", cal)
    return cal


def evaluate_us_earnings_blackout(
    data_dir: Path,
    *,
    symbol: str,
    now_ts: float | None = None,
    earnings_override: dict[str, str | float] | None = None,
    pre_hours: float = 24.0,
    post_hours: float = 6.0,
) -> dict[str, Any]:
    """Block new US swing entries within [-post_hours, +pre_hours] of scheduled earnings."""
    sym = symbol.upper().strip()
    ts_now = float(now_ts) if now_ts is not None else time.time()
    cal = get_earnings_calendar(data_dir)
    if earnings_override:
        for k, v in earnings_override.items():
            cal[str(k).upper()] = v  # type: ignore[assignment]

    raw_dt = cal.get(sym)
    earn_ts = _parse_iso_ts(raw_dt)
    if earn_ts is None:
        return {
            "allowed": True,
            "symbol": sym,
            "earnings_at": None,
            "hours_to_earnings": None,
            "reason": "",
        }

    hours_to = (earn_ts - ts_now) / 3600.0
    if -abs(post_hours) <= hours_to <= abs(pre_hours):
        return {
            "allowed": False,
            "symbol": sym,
            "earnings_at": str(raw_dt),
            "hours_to_earnings": round(hours_to, 2),
            "reason": (
                f"UsEarningsBlackout: {sym} 距离财报发布仅 {hours_to:+.1f}h "
                f"（保护窗口 -{post_hours:.0f}h ~ +{pre_hours:.0f}h），禁止新开波段仓规避跳空穿仓"
            ),
        }

    return {
        "allowed": True,
        "symbol": sym,
        "earnings_at": str(raw_dt),
        "hours_to_earnings": round(hours_to, 2),
        "reason": "",
    }


def evaluate_alpha_decay_and_demote(
    data_dir: Path,
    *,
    min_trades: int = 20,
    oos_baseline_r: float = 0.20,
    oos_baseline_slip_bps: float = 6.0,
    auto_demote: bool = True,
) -> dict[str, Any]:
    """Compare rolling realized `pnl_r` & slippage vs OOS baseline; auto-demote to SHADOW on decay."""
    from app.services.auto_trader import load_paper_state
    from app.services.order_router import get_execution_status, set_execution_mode

    st = load_paper_state(data_dir)
    closed = list(st.get("closed_trades") or [])
    exec_st = get_execution_status(data_dir)
    current_mode = str(exec_st.get("mode") or "paper")

    sample = closed[:min_trades]
    n = len(sample)
    if n < min_trades:
        report = {
            "status": "warming_up",
            "decay_detected": False,
            "demoted": False,
            "mode_before": current_mode,
            "mode_after": current_mode,
            "sample_size": n,
            "min_trades": min_trades,
            "avg_pnl_r": None,
            "avg_slippage_bps": None,
            "t_stat": None,
            "checked_at": _utc_iso(),
            "note": f"实盘衰减监控样本积累中（{n}/{min_trades} 笔），暂不触发降级",
        }
        with connect_db(data_dir) as conn:
            _set_kv(conn, "last_alpha_decay", report)
        return report

    r_vals = [float(t.get("pnl_r") or 0.0) for t in sample]
    slips = [float(t.get("slippage_bps") or 0.0) for t in sample]
    avg_r = sum(r_vals) / n
    var_r = sum((x - avg_r) ** 2 for x in r_vals) / max(1, n - 1)
    std_r = math.sqrt(max(var_r, 1e-9))
    t_stat = (avg_r - float(oos_baseline_r)) / (std_r / math.sqrt(n))
    avg_slip = sum(slips) / n

    slip_breach = avg_slip > max(12.0, float(oos_baseline_slip_bps) * 2.0)
    expectancy_breach = (avg_r < -0.15) and (t_stat <= -1.65)
    decay_detected = bool(slip_breach or expectancy_breach)

    reasons: list[str] = []
    if slip_breach:
        reasons.append(f"实盘均滑点 {avg_slip:.1f}bps > 2x基线 ({oos_baseline_slip_bps:.1f}bps)")
    if expectancy_breach:
        reasons.append(f"近{n}笔均期望 {avg_r:+.2f}R (t={t_stat:.2f}) 显著跌破 OOS 基线 {oos_baseline_r:+.2f}R")

    demoted = False
    mode_after = current_mode
    if decay_detected and auto_demote and current_mode in ("paper", "live"):
        set_execution_mode(data_dir, "shadow")
        demoted = True
        mode_after = "shadow"
        record_audit_db(
            data_dir,
            kind="alpha_decay_demote",
            ok=False,
            summary=f"Alpha 衰减自动降级 {current_mode.upper()} -> SHADOW：" + "；".join(reasons),
            detail={"avg_pnl_r": round(avg_r, 3), "t_stat": round(t_stat, 2), "avg_slippage_bps": round(avg_slip, 2)},
        )

    report = {
        "status": "decayed_demoted" if demoted else ("decayed_warning" if decay_detected else "healthy"),
        "decay_detected": decay_detected,
        "demoted": demoted,
        "mode_before": current_mode,
        "mode_after": mode_after,
        "sample_size": n,
        "min_trades": min_trades,
        "avg_pnl_r": round(avg_r, 3),
        "avg_slippage_bps": round(avg_slip, 2),
        "t_stat": round(t_stat, 2),
        "oos_baseline_r": round(float(oos_baseline_r), 3),
        "oos_baseline_slip_bps": round(float(oos_baseline_slip_bps), 2),
        "reasons": reasons,
        "checked_at": _utc_iso(),
        "note": (
            f"Alpha 衰减触发自动降级（{current_mode.upper()} → SHADOW）：{'；'.join(reasons)}"
            if demoted
            else (
                f"Alpha 衰减告警：{'；'.join(reasons)}"
                if decay_detected
                else f"近 {n} 笔实盘健康（均 {avg_r:+.2f}R, 均滑点 {avg_slip:.1f}bps）"
            )
        ),
    }
    with connect_db(data_dir) as conn:
        _set_kv(conn, "last_alpha_decay", report)
    return report
