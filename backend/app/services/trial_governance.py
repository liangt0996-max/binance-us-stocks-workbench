"""P1 Append-Only Trial Log, Dynamic Luck Bar (Bailey-López de Prado),
and Champion vs Challenger 3-Gate Promotion Evaluator.

Pure standard-library Python (zero scipy dependency required).
"""
from __future__ import annotations

import csv
import datetime
import math
from pathlib import Path
from typing import Any

TRIAL_COLS = [
    "trial",
    "timestamp_utc",
    "symbol",
    "interval",
    "idea",
    "area",
    "by",
    "verdict",
    "t_stat",
    "luck_bar",
    "trades",
    "exam_cutoff",
    "notes",
]

EULER_MASCHERONI = 0.5772156649015329
MIN_TRADES_FOR_AI_TUNING = 30
ALL_STRATEGY_RULES: tuple[str, ...] = (
    "trend50",
    "trend50_vol_filter",
    "ema_cross",
    "snapback",
    "donchian_20_10_bi",
    "vcp_breakout_bi",
    "trend50_bi",
    "lsr_contrarian_bi",
)


def norm_ppf(p: float) -> float:
    """Acklam's rational approximation to the inverse standard normal CDF (error < 1.15e-9)."""
    if p <= 0.0:
        return -math.inf
    if p >= 1.0:
        return math.inf
    if p == 0.5:
        return 0.0

    a = (
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    )

    p_low = 0.02425
    p_high = 1.0 - p_low

    if p < p_low:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )
    if p <= p_high:
        q = p - 0.5
        r = q * q
        return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (
            ((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0
        )
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
        (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
    )


def luck_bar(trials: int) -> float:
    """Expected maximum t-stat of `trials` worthless ideas (Bailey, Borwein, López de Prado & Zhu, 2014)."""
    n = int(trials)
    if n < 2:
        return 0.0
    g = EULER_MASCHERONI
    return (1.0 - g) * norm_ppf(1.0 - 1.0 / n) + g * norm_ppf(1.0 - 1.0 / (n * math.e))


def effective_luck_bar(trials: int, floor: float = 3.0) -> float:
    return round(max(floor, luck_bar(trials)), 3)


def calc_tstat(returns: list[float]) -> float:
    n = len(returns)
    if n < 2:
        return 0.0
    mean = sum(returns) / n
    var = sum((r - mean) ** 2 for r in returns) / (n - 1)
    sd = math.sqrt(var)
    if sd <= 1e-12 or math.isnan(sd):
        return 0.0
    return mean / sd * math.sqrt(n)


def calc_max_drawdown(returns: list[float]) -> float:
    eq = 1.0
    peak = 1.0
    max_dd = 0.0
    for r in returns:
        eq *= max(1e-6, 1.0 + r)
        if eq > peak:
            peak = eq
        dd = 1.0 - eq / peak
        if dd > max_dd:
            max_dd = dd
    return max_dd


def _trials_path(data_dir: Path) -> Path:
    return data_dir / "governance" / "trials.csv"


def list_trials(data_dir: Path) -> list[dict[str, Any]]:
    path = _trials_path(data_dir)
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def count_trials(data_dir: Path) -> int:
    return len(list_trials(data_dir))


def append_trial(
    data_dir: Path,
    *,
    symbol: str,
    interval: str,
    idea: str,
    area: str = "new ideas",
    by: str = "workbench",
    verdict: str = "PENDING",
    t_stat: float = 0.0,
    bar: float = 3.0,
    trades: int = 0,
    exam_cutoff: str = "",
    notes: str = "",
) -> dict[str, Any]:
    """Append-only trial log: every strategy test or promotion check increments N forever."""
    path = _trials_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    n = count_trials(data_dir) + 1
    is_new = not path.exists()
    row = {
        "trial": str(n),
        "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "symbol": symbol,
        "interval": interval,
        "idea": idea,
        "area": area,
        "by": by,
        "verdict": verdict,
        "t_stat": f"{t_stat:.2f}",
        "luck_bar": f"{bar:.2f}",
        "trades": str(trades),
        "exam_cutoff": exam_cutoff,
        "notes": notes,
    }
    with path.open("a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=TRIAL_COLS)
        if is_new:
            w.writeheader()
        w.writerow(row)
    return row


def evaluate_promotion_gate(
    *,
    champion_returns: list[float],
    challenger_returns: list[float],
    total_trials: int,
    challenger_trades: int = 0,
) -> dict[str, Any]:
    """3-gate Champion vs Challenger promotion check on unseen EXAM data."""
    n = min(len(champion_returns), len(challenger_returns))
    champ = champion_returns[:n]
    chall = challenger_returns[:n]

    t_chall = calc_tstat(chall)
    t_champ = calc_tstat(champ)
    bar = effective_luck_bar(total_trials, floor=3.0)
    diff = [c - h for c, h in zip(chall, champ)]
    t_gain = calc_tstat(diff)
    dd_chall = calc_max_drawdown(chall)
    dd_champ = calc_max_drawdown(champ)

    c1 = t_chall > bar
    c2 = t_gain > 2.0
    c3 = (dd_chall <= 1.2 * dd_champ) if dd_champ > 1e-6 else (dd_chall <= 0.02)

    promoted = bool(c1 and c2 and c3)
    return {
        "promoted": promoted,
        "verdict": "PROMOTED" if promoted else "REJECTED",
        "total_trials": total_trials,
        "luck_bar": bar,
        "t_champion": round(t_champ, 2),
        "t_challenger": round(t_chall, 2),
        "t_gain_vs_champion": round(t_gain, 2),
        "dd_champion_pct": round(dd_champ * 100.0, 2),
        "dd_challenger_pct": round(dd_chall * 100.0, 2),
        "challenger_trades": challenger_trades,
        "checks": [
            {
                "id": "luck_bar",
                "label": f"1. 挑战者 t-stat ({t_chall:.2f}) > 动态门槛 luck_bar({total_trials}) = {bar:.2f}",
                "passed": c1,
            },
            {
                "id": "beat_champion",
                "label": f"2. 样本外逐期超额收益 t-stat ({t_gain:.2f}) > 2.00",
                "passed": c2,
            },
            {
                "id": "drawdown_cap",
                "label": f"3. 挑战者最大回撤 ({dd_chall * 100:.1f}%) ≤ 1.2× 冠军 ({dd_champ * 100:.1f}%)",
                "passed": c3,
            },
        ],
    }


def _sma(closes: list[float], window: int) -> list[float | None]:
    out: list[float | None] = [None] * len(closes)
    acc = 0.0
    for i, c in enumerate(closes):
        acc += c
        if i >= window:
            acc -= closes[i - window]
        if i >= window - 1:
            out[i] = acc / window
    return out


def _ema(closes: list[float], window: int) -> list[float]:
    if not closes:
        return []
    k = 2.0 / (window + 1.0)
    out = [closes[0]]
    for c in closes[1:]:
        out.append(c * k + out[-1] * (1.0 - k))
    return out


def generate_rule_signals(bars: list[dict[str, Any]], rule: str) -> list[int]:
    """Deterministic next-bar-safe signal rules for Champion vs Challenger comparison."""
    closes = [float(b["close"]) for b in bars]
    n = len(closes)
    if n == 0:
        return []

    if rule == "trend50":
        ma = _sma(closes, 50)
        return [1 if (ma[i] is not None and closes[i] > ma[i]) else 0 for i in range(n)]

    if rule == "ema_cross":
        fast = _ema(closes, 12)
        slow = _ema(closes, 26)
        return [1 if (i >= 26 and fast[i] > slow[i]) else 0 for i in range(n)]

    if rule == "snapback":
        ma = _sma(closes, 20)
        sig = [0] * n
        for i in range(20, n):
            m = ma[i] or closes[i]
            sd = math.sqrt(sum((closes[j] - m) ** 2 for j in range(i - 19, i + 1)) / 20.0)
            if sd > 1e-9 and (closes[i] - m) / sd < -1.5:
                sig[i] = 1
        return sig

    if rule == "trend50_vol_filter":
        ma50 = _sma(closes, 50)
        rets = [0.0] + [(closes[i] - closes[i - 1]) / max(closes[i - 1], 1e-9) for i in range(1, n)]
        sig = [0] * n
        for i in range(50, n):
            base = 1 if (ma50[i] is not None and closes[i] > ma50[i]) else 0
            # Past-only rolling 20-bar volatility filter (avoid extreme spike entries)
            window_rets = rets[max(1, i - 20) : i]
            vol = math.sqrt(sum(r * r for r in window_rets) / max(len(window_rets), 1))
            long_rets = rets[max(1, i - 60) : i]
            long_vol = math.sqrt(sum(r * r for r in long_rets) / max(len(long_rets), 1))
            calm = vol <= max(long_vol * 1.6, 1e-9)
            sig[i] = 1 if (base == 1 and calm) else 0
        return sig

    if rule == "donchian_20_10_bi":
        highs = [float(b.get("high") or b["close"]) for b in bars]
        lows = [float(b.get("low") or b["close"]) for b in bars]
        sig = [0] * n
        state = 0
        for i in range(20, n):
            h20 = max(closes[i - 20 : i])
            l20 = min(closes[i - 20 : i])
            h10 = max(closes[i - 10 : i])
            l10 = min(closes[i - 10 : i])
            c = closes[i]
            if c > h20:
                state = 1
            elif c < l20:
                state = -1
            elif state == 1 and c < l10:
                state = 0
            elif state == -1 and c > h10:
                state = 0
            sig[i] = state
        return sig

    if rule == "vcp_breakout_bi":
        highs = [float(b.get("high") or b["close"]) for b in bars]
        lows = [float(b.get("low") or b["close"]) for b in bars]
        trs = [0.0] + [
            max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
            for i in range(1, n)
        ]
        sig = [0] * n
        state = 0
        for i in range(50, n):
            atr14 = sum(trs[i - 14 : i]) / 14.0
            atr50 = sum(trs[i - 50 : i]) / 50.0
            h20 = max(closes[i - 20 : i])
            l20 = min(closes[i - 20 : i])
            h10 = max(closes[i - 10 : i])
            l10 = min(closes[i - 10 : i])
            compressed = atr50 > 0 and (atr14 / atr50) <= 0.85
            if state == 0 and compressed:
                if closes[i] > h20:
                    state = 1
                elif closes[i] < l20:
                    state = -1
            elif state == 1 and closes[i] < l10:
                state = 0
            elif state == -1 and closes[i] > h10:
                state = 0
            sig[i] = state
        return sig

    if rule == "trend50_bi":
        ma50 = _sma(closes, 50)
        rets = [0.0] + [(closes[i] - closes[i - 1]) / max(closes[i - 1], 1e-9) for i in range(1, n)]
        sig = [0] * n
        for i in range(50, n):
            window_rets = rets[max(1, i - 20) : i]
            vol = math.sqrt(sum(r * r for r in window_rets) / max(len(window_rets), 1))
            long_rets = rets[max(1, i - 60) : i]
            long_vol = math.sqrt(sum(r * r for r in long_rets) / max(len(long_rets), 1))
            calm = vol <= max(long_vol * 1.6, 1e-9)
            if not calm or ma50[i] is None:
                sig[i] = 0
            elif closes[i] > ma50[i] * 1.003:
                sig[i] = 1
            elif closes[i] < ma50[i] * 0.997:
                sig[i] = -1
            else:
                sig[i] = 0
        return sig

    if rule == "lsr_contrarian_bi":
        ma20 = _sma(closes, 20)
        sig = [0] * n
        for i in range(20, n):
            m = ma20[i] or closes[i]
            sd = math.sqrt(sum((closes[j] - m) ** 2 for j in range(i - 19, i + 1)) / 20.0)
            z = (closes[i] - m) / sd if sd > 1e-9 else 0.0
            lsr_val = bars[i].get("lsr")
            if lsr_val is not None:
                lsr = float(lsr_val)
                if lsr >= 2.0 and z >= 1.2:
                    sig[i] = -1
                elif lsr <= 0.7 and z <= -1.2:
                    sig[i] = 1
                else:
                    sig[i] = 0
            else:
                # Price-crowding z-score proxy when live LSR column absent on historical bars
                if z >= 1.8:
                    sig[i] = -1
                elif z <= -1.8:
                    sig[i] = 1
                else:
                    sig[i] = 0
        return sig

    raise ValueError(f"未知规则: {rule}")


def calc_trade_stats(trades: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute independent-trade statistics (fixes bar-level autocorrelation inflation)."""
    n = len(trades)
    if n == 0:
        return {
            "trade_count": 0,
            "win_rate_pct": 0.0,
            "expectancy_r": 0.0,
            "profit_factor": 0.0,
            "trade_tstat": 0.0,
            "net_pnl": 0.0,
        }
    r_vals = [float(t.get("pnl_r") or 0.0) for t in trades]
    pnls = [float(t.get("net_pnl") or 0.0) for t in trades]
    wins = sum(1 for p in pnls if p > 0)
    gross_win = sum(p for p in pnls if p > 0)
    gross_loss = abs(sum(p for p in pnls if p < 0))
    pf = (gross_win / gross_loss) if gross_loss > 1e-9 else (99.0 if gross_win > 0 else 0.0)
    return {
        "trade_count": n,
        "win_rate_pct": round((wins / n) * 100.0, 2),
        "expectancy_r": round(sum(r_vals) / n, 3),
        "profit_factor": round(min(pf, 99.0), 2),
        "trade_tstat": round(calc_tstat(r_vals), 3),
        "net_pnl": round(sum(pnls), 2),
    }


def run_honest_backtest(
    bars: list[dict[str, Any]],
    rule: str,
    fee_bps: float = 10.0,
    *,
    stop_atr_mult: float = 2.0,
    risk_per_trade: float = 0.005,
    market: str = "crypto",
    interval: str = "1h",
) -> tuple[list[float], int]:
    """Unified execution-physics backtest (1:1 parity with `auto_trader.py`)."""
    from app.services.execution_core import FrictionModel, run_unified_backtest

    signals = generate_rule_signals(bars, rule)
    res = run_unified_backtest(
        bars,
        signals,
        risk_per_trade=risk_per_trade,
        stop_atr_mult=stop_atr_mult,
        interval=interval,
        market=market,
        friction=FrictionModel(fee_bps=fee_bps),
        use_stop_and_sizing=True,
    )
    return res["bar_returns"], int(res["trade_count"])


def run_honest_backtest_split(
    bars: list[dict[str, Any]],
    rule_name: str,
    split_idx: int,
    *,
    fee_bps: float = 10.0,
    stop_atr_mult: float = 2.0,
    risk_per_trade: float = 0.005,
    market: str = "crypto",
    interval: str = "1h",
) -> tuple[list[float], int, list[float], int]:
    """Causal unified-physics backtest split into Practice[:split_idx] and Exam[split_idx:].

    Uses the exact same stop-loss, position sizing, gap-through fills, slippage, and funding
    physics as `auto_trader.py` so backtest and paper trading obey one set of laws.
    """
    from app.services.execution_core import FrictionModel, run_unified_backtest

    if len(bars) < 60 or split_idx < 20 or split_idx >= len(bars) - 5:
        return [], 0, [], 0
    signals = generate_rule_signals(bars, rule_name)
    res = run_unified_backtest(
        bars,
        signals,
        risk_per_trade=risk_per_trade,
        stop_atr_mult=stop_atr_mult,
        interval=interval,
        market=market,
        friction=FrictionModel(fee_bps=fee_bps),
        use_stop_and_sizing=True,
    )
    rets = res["bar_returns"]
    trades = res["trades"]
    prac_rets = rets[1:split_idx]
    exam_rets = rets[split_idx:]
    prac_trades = sum(1 for t in trades if int(t.get("exit_idx", 0)) < split_idx)
    exam_trades = sum(1 for t in trades if int(t.get("exit_idx", 0)) >= split_idx)
    return prac_rets, prac_trades, exam_rets, exam_trades


def run_walk_forward_validation(
    bars: list[dict[str, Any]],
    rule_name: str,
    *,
    folds: int = 3,
    fee_bps: float = 10.0,
    stop_atr_mult: float = 2.0,
    risk_per_trade: float = 0.005,
    market: str = "crypto",
    interval: str = "1h",
    enable_tp1_trailing: bool = True,
    regime_series: list[int] | None = None,
) -> dict[str, Any]:
    """3-fold rolling out-of-sample (OOS) Walk-Forward falsification using unified execution physics."""
    from app.services.execution_core import FrictionModel, run_unified_backtest

    n = len(bars)
    k = max(2, min(5, int(folds)))
    if n < 90:
        return {
            "rule": rule_name,
            "verdict": "INSUFFICIENT_DATA",
            "folds": [],
            "oos_stats": calc_trade_stats([]),
            "positive_folds": 0,
            "total_folds": k,
            "total_return_pct": 0.0,
        }

    signals = generate_rule_signals(bars, rule_name)
    warmup = 55
    usable = n - warmup
    fold_len = max(15, usable // k)

    fold_reports: list[dict[str, Any]] = []
    oos_trades_all: list[dict[str, Any]] = []
    compounded_eq = 1.0
    positive_folds = 0

    for f_idx in range(k):
        oos_start = warmup + f_idx * fold_len
        oos_end = n if f_idx == k - 1 else min(n, oos_start + fold_len)
        if oos_end - oos_start < 10:
            continue
        # Feed full history up to oos_end so indicators/ATR are strictly causal, evaluate only OOS slice
        slice_bars = bars[:oos_end]
        slice_sigs = signals[:oos_end]
        slice_regime = regime_series[:oos_end] if regime_series is not None else None
        res = run_unified_backtest(
            slice_bars,
            slice_sigs,
            risk_per_trade=risk_per_trade,
            stop_atr_mult=stop_atr_mult,
            interval=interval,
            market=market,
            friction=FrictionModel(fee_bps=fee_bps),
            use_stop_and_sizing=True,
            enable_tp1_trailing=enable_tp1_trailing,
            regime_series=slice_regime,
        )
        fold_trades = [t for t in res["trades"] if int(t.get("exit_idx", -1)) >= oos_start]
        fold_rets = res["bar_returns"][oos_start:oos_end]
        fold_eq = 1.0
        for r in fold_rets:
            fold_eq *= max(1e-6, 1.0 + r)
        fold_ret_pct = round((fold_eq - 1.0) * 100.0, 2)
        compounded_eq *= fold_eq
        if fold_ret_pct > 0:
            positive_folds += 1
        oos_trades_all.extend(fold_trades)
        fold_reports.append({
            "fold": f_idx + 1,
            "start_idx": oos_start,
            "end_idx": oos_end,
            "return_pct": fold_ret_pct,
            "max_dd_pct": round(calc_max_drawdown(fold_rets) * 100.0, 2),
            "stats": calc_trade_stats(fold_trades),
        })

    oos_stats = calc_trade_stats(oos_trades_all)
    if oos_stats["trade_count"] < 6:
        verdict = "INSUFFICIENT_SAMPLES"
    elif oos_stats["expectancy_r"] > 0.0 and oos_stats["profit_factor"] >= 1.15 and positive_folds >= max(1, (len(fold_reports) + 1) // 2):
        verdict = "PASS_OOS"
    else:
        verdict = "REJECT_NEGATIVE_EDGE"

    return {
        "rule": rule_name,
        "verdict": verdict,
        "positive_folds": positive_folds,
        "total_folds": len(fold_reports),
        "oos_return_pct": round((compounded_eq - 1.0) * 100.0, 2),
        "oos_stats": oos_stats,
        "folds": fold_reports,
    }


def compare_rules_walk_forward(
    bars: list[dict[str, Any]],
    rules: tuple[str, ...] | list[str] | None = None,
    *,
    folds: int = 3,
    fee_bps: float = 10.0,
    stop_atr_mult: float = 2.0,
    market: str = "crypto",
    interval: str = "1h",
) -> dict[str, Any]:
    """Run 3-fold Walk-Forward falsification across all rules and rank by OOS Expectancy R."""
    rule_list = list(rules or ALL_STRATEGY_RULES)
    results = [
        run_walk_forward_validation(
            bars,
            r,
            folds=folds,
            fee_bps=fee_bps,
            stop_atr_mult=stop_atr_mult,
            market=market,
            interval=interval,
        )
        for r in rule_list
    ]
    results.sort(
        key=lambda x: (
            1 if x["verdict"] == "PASS_OOS" else 0,
            float(x["oos_stats"].get("expectancy_r") or -99.0),
            float(x.get("oos_return_pct") or -99.0),
        ),
        reverse=True,
    )
    passed = [r["rule"] for r in results if r["verdict"] == "PASS_OOS"]
    return {
        "bars_count": len(bars),
        "folds": folds,
        "fee_bps": fee_bps,
        "stop_atr_mult": stop_atr_mult,
        "passed_rules": passed,
        "best_rule": results[0]["rule"] if results else None,
        "results": results,
    }


def _build_causal_macro_regime_series(bars: list[dict[str, Any]], fast: int = 20, slow: int = 50) -> list[int]:
    """Strictly causal higher-level trend regime proxy (+1 bull / -1 bear / 0 neutral) for OOS ablation."""
    closes = [float(b.get("close") or 0.0) for b in bars]
    out: list[int] = []
    for i in range(len(closes)):
        if i + 1 < slow:
            out.append(0)
            continue
        sma_f = sum(closes[i + 1 - fast : i + 1]) / fast
        sma_s = sum(closes[i + 1 - slow : i + 1]) / slow
        if sma_f > sma_s * 1.003:
            out.append(1)
        elif sma_f < sma_s * 0.997:
            out.append(-1)
        else:
            out.append(0)
    return out


def run_walk_forward_ablation(
    bars: list[dict[str, Any]],
    rule_name: str,
    *,
    folds: int = 3,
    fee_bps: float = 10.0,
    stop_atr_mult: float = 2.0,
    market: str = "crypto",
    interval: str = "1h",
    regime_series: list[int] | None = None,
) -> dict[str, Any]:
    """Phase 7: 3-arm OOS Ablation falsification on identical folds.

    Arms:
      1. `baseline`: raw rule with stop-loss/sizing only (no 1.5R TP1/trailing, no regime gate)
      2. `with_tp1_trailing`: baseline + 1.5R partial TP1 + breakeven stop + ATR trailing
      3. `with_regime_gate`: with_tp1_trailing + causal Regime direction gate
    """
    eff_regime = regime_series if (regime_series is not None and len(regime_series) == len(bars)) else _build_causal_macro_regime_series(bars)

    arm_base = run_walk_forward_validation(
        bars, rule_name, folds=folds, fee_bps=fee_bps, stop_atr_mult=stop_atr_mult,
        market=market, interval=interval, enable_tp1_trailing=False, regime_series=None,
    )
    arm_tp1 = run_walk_forward_validation(
        bars, rule_name, folds=folds, fee_bps=fee_bps, stop_atr_mult=stop_atr_mult,
        market=market, interval=interval, enable_tp1_trailing=True, regime_series=None,
    )
    arm_reg = run_walk_forward_validation(
        bars, rule_name, folds=folds, fee_bps=fee_bps, stop_atr_mult=stop_atr_mult,
        market=market, interval=interval, enable_tp1_trailing=True, regime_series=eff_regime,
    )

    def _summarize(arm_id: str, label: str, r: dict[str, Any]) -> dict[str, Any]:
        stats = r.get("oos_stats") or {}
        folds_list = r.get("folds") or []
        max_dd = max((float(f.get("max_dd_pct") if f.get("max_dd_pct") is not None else (f.get("max_drawdown_pct") or 0.0)) for f in folds_list), default=0.0)
        return {
            "arm": arm_id,
            "label": label,
            "verdict": r.get("verdict"),
            "oos_return_pct": round(float(r.get("oos_return_pct") or 0.0), 2),
            "oos_max_dd_pct": round(max_dd, 2),
            "expectancy_r": round(float(stats.get("expectancy_r") or 0.0), 3),
            "win_rate_pct": round(float(stats.get("win_rate_pct") or 0.0), 1),
            "trade_count": int(stats.get("trade_count") if stats.get("trade_count") is not None else (stats.get("count") or 0)),
            "positive_folds": int(r.get("positive_folds") or 0),
            "total_folds": int(r.get("total_folds") or folds),
        }

    rows = [
        _summarize("baseline", "① 纯规则基线 (无TP1/无门控)", arm_base),
        _summarize("with_tp1_trailing", "② +1.5R半仓保本 & ATR跟踪", arm_tp1),
        _summarize("with_regime_gate", "③ +1.5R跟踪 & Regime方向门控", arm_reg),
    ]

    d_tp1_ret = round(rows[1]["oos_return_pct"] - rows[0]["oos_return_pct"], 2)
    d_tp1_dd = round(rows[1]["oos_max_dd_pct"] - rows[0]["oos_max_dd_pct"], 2)
    d_reg_ret = round(rows[2]["oos_return_pct"] - rows[1]["oos_return_pct"], 2)
    d_reg_dd = round(rows[2]["oos_max_dd_pct"] - rows[1]["oos_max_dd_pct"], 2)

    tp1_helped = (d_tp1_ret >= 0 and d_tp1_dd <= 0.5) or (d_tp1_dd <= -1.0 and d_tp1_ret >= -0.5)
    regime_helped = (d_reg_ret >= 0 and d_reg_dd <= 0.5) or (d_reg_dd <= -1.0 and d_reg_ret >= -0.5)

    viable_rows = [x for x in rows if x["oos_return_pct"] > 0.0 and x["expectancy_r"] > 0.0]
    if viable_rows:
        best_arm = max(viable_rows, key=lambda x: (x["expectancy_r"], x["oos_return_pct"], -x["oos_max_dd_pct"]))
        best_arm_id = best_arm["arm"]
        rec_text = (
            f"OOS 最优配置：{best_arm['label']}（收益 {best_arm['oos_return_pct']:+.2f}%, "
            f"最大回撤 {best_arm['oos_max_dd_pct']:.2f}%, 期望 {best_arm['expectancy_r']:+.3f}R）；"
            f"1.5R半仓跟踪 {'有效' if tp1_helped else '未产生正增量'}，Regime门控 {'有效' if regime_helped else '未产生正增量'}"
        )
    else:
        best_arm_id = "NO_VIABLE_EDGE"
        rec_text = (
            f"全军覆没（NO_VIABLE_EDGE）：3 组配置 OOS 均未达到正收益与正期望，禁止上线；"
            f"当前周期摩擦占比可能过高，建议切换 4h/1d 周期重新验证"
        )
    return {
        "rule": rule_name,
        "bars_count": len(bars),
        "folds": folds,
        "arms": rows,
        "deltas": {
            "tp1_return_delta_pct": d_tp1_ret,
            "tp1_dd_delta_pct": d_tp1_dd,
            "tp1_helped": tp1_helped,
            "regime_return_delta_pct": d_reg_ret,
            "regime_dd_delta_pct": d_reg_dd,
            "regime_helped": regime_helped,
        },
        "best_arm": best_arm_id,
        "recommendation": rec_text,
    }
