"""Multi-Strategy Crypto Portfolio Combiner (position-mgmt v2.3.0 style for Binance Crypto).

Combines 2+ Binance cryptocurrency multi-factor sub-strategies using:
- ``fixed_ratio``: fixed capital allocation across sub-strategies with optional portfolio equity-curve MA timing
- ``rotation``: rolling momentum rotation selecting the top-K strongest sub-strategies by recent equity return

Produces a combined equity curve, portfolio metrics, per-sub-strategy breakdown, pairwise return
correlation matrix, and combined signed target weights ready for 1-click paper rebalance or live reconcile diff.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from .multi_factor_backtest import CRYPTO_PRESETS, _bars_per_year, run_crypto_multi_factor_backtest

PORTFOLIO_COMBO_TEMPLATES: List[Dict[str, Any]] = [
    {
        "id": "event_long_trifecta_c1",
        "name": "三腿低频事件纯多 C1（#89921 C1 + #90204 95分位 + #97340 四龙）",
        "description": (
            "涨市领涨轮动（#89921 C1）+ 跌市抗跌超跌（#90204 95分位主流币池）+ 暴跌插针抄底（#97340 四龙）；"
            "三腿重叠率 <2%，共享保证金总敞口上限 1.0x，全年约 76% 时间空仓。"
        ),
        "preset_ids": [
            "crypto_89921_btc_solo_rally_c1",
            "crypto_90204_btc_lead_follow_q95",
            "crypto_97340_four_dragons_dip",
        ],
        "allocation_mode": "shared_margin",
        "max_gross_leverage": 1.0,
        "interval": "1h",
        "hold_period": "1H",
        "v241_position_strategy": "FixedRatioStrategy",
    },
    {
        "id": "event_long_trifecta_c4",
        "name": "三腿低频事件稳健 C4（#89921 C4横盘 + #90204 95分位 + #97340 四龙）",
        "description": (
            "将领涨腿切换为等 12H 横盘确认版（#89921 C4，单腿最大回撤仅 -3.9%），搭配 #90204 95分位与 #97340 四龙，"
            "共享保证金总敞口上限 1.0x。"
        ),
        "preset_ids": [
            "crypto_89921_btc_solo_rally_c4",
            "crypto_90204_btc_lead_follow_q95",
            "crypto_97340_four_dragons_dip",
        ],
        "allocation_mode": "shared_margin",
        "max_gross_leverage": 1.0,
        "interval": "1h",
        "hold_period": "1H",
        "v241_position_strategy": "FixedRatioStrategy",
    },
]



def run_crypto_portfolio_backtest(
    preset_ids: List[str],
    allocation_mode: str = "fixed_ratio",
    weights: Optional[List[float]] = None,
    top_k: int = 1,
    rotation_lookback_bars: int = 20,
    equity_ma_window: int = 0,
    interval: str = "1d",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    initial_capital: float = 10000.0,
    slippage_bps: float = 2.0,
    enable_funding_rate: bool = True,
    max_gross_leverage: float = 1.0,
) -> Dict[str, Any]:
    """Run a multi-strategy Binance crypto portfolio backtest (position-mgmt v2.3.0 layer)."""
    clean_ids = [pid for pid in preset_ids if pid in CRYPTO_PRESETS]
    if len(clean_ids) < 2:
        raise ValueError("多子策略组合至少需要选择 2 个有效的加密货币策略预设")

    mode = allocation_mode.lower()
    if mode not in ("fixed_ratio", "rotation", "shared_margin"):
        raise ValueError("allocation_mode 仅支持 fixed_ratio、rotation 或 shared_margin")

    # Normalize fixed weights
    if weights and len(weights) == len(clean_ids):
        raw_w = [max(0.0, float(w)) for w in weights]
        s = sum(raw_w)
        norm_w = [w / s for w in raw_w] if s > 0 else [1.0 / len(clean_ids)] * len(clean_ids)
    else:
        norm_w = [1.0 / len(clean_ids)] * len(clean_ids)

    sub_results: List[Dict[str, Any]] = []
    nav_series_map: Dict[str, pd.Series] = {}
    exp_series_map: Dict[str, pd.Series] = {}

    for pid in clean_ids:
        preset = CRYPTO_PRESETS[pid]
        # Respect ClassicTwoRiskResidual 1h requirement if selected, else use requested interval
        eff_iv = "1h" if pid == "crypto_multifactor_long_short" and interval != "1h" else interval
        res = run_crypto_multi_factor_backtest(
            preset_id=pid,
            interval=eff_iv,
            start_date=start_date,
            end_date=end_date,
            initial_capital=initial_capital,
            slippage_bps=slippage_bps,
            enable_funding_rate=enable_funding_rate,
        )
        sub_results.append(res)
        eq = res["equity_curve"]
        ser = pd.Series(
            {pt["date"]: float(pt["nav"]) for pt in eq},
            dtype=float,
        ).sort_index()
        nav_series_map[pid] = ser
        exp_ser = pd.Series({pt["date"]: float(pt.get("gross_exposure", 0.0)) for pt in eq}, dtype=float).sort_index()
        exp_series_map[pid] = exp_ser

    nav_df = pd.DataFrame(nav_series_map).sort_index().ffill().dropna(how="all")
    if len(nav_df) < 3:
        raise ValueError("各子策略重叠的有效交易日不足 3 天，无法合成多策略组合")

    ret_df = nav_df.pct_change().fillna(0.0)
    exp_df = pd.DataFrame(exp_series_map).reindex(nav_df.index).fillna(0.0)
    max_gross_cap = max(0.1, float(max_gross_leverage or 1.0))
    dates = nav_df.index.tolist()
    n_bars = len(dates)

    # Benchmark from first sub-strategy
    bench_map = {pt["date"]: float(pt["benchmark_nav"]) for pt in sub_results[0]["equity_curve"]}
    bench_series = pd.Series([bench_map.get(d, np.nan) for d in dates], index=dates).ffill().fillna(1.0)
    if bench_series.iloc[0] > 0:
        bench_series = bench_series / bench_series.iloc[0]

    port_nav = 1.0
    peak_nav = 1.0
    nav_hist: List[float] = []
    port_rets: List[float] = []
    equity_curve: List[Dict[str, Any]] = []
    latest_sub_weights: Dict[str, float] = {pid: norm_w[idx] for idx, pid in enumerate(clean_ids)}

    k = max(1, min(len(clean_ids), int(top_k)))
    lb = max(3, int(rotation_lookback_bars))

    for i in range(n_bars):
        if mode == "fixed_ratio":
            cur_sub_w = {pid: norm_w[idx] for idx, pid in enumerate(clean_ids)}
        elif mode == "shared_margin":
            row_e = exp_df.iloc[i]
            raw_sum = float(sum(max(0.0, float(row_e.get(pid, 0.0))) for pid in clean_ids))
            scale = (max_gross_cap / raw_sum) if raw_sum > max_gross_cap else 1.0
            cur_sub_w = {
                pid: (scale if float(row_e.get(pid, 0.0)) > 1e-4 else 0.0)
                for pid in clean_ids
            }
        else:
            if i < lb:
                cur_sub_w = {pid: 1.0 / len(clean_ids) for pid in clean_ids}
            else:
                mom = {}
                for pid in clean_ids:
                    prev_v = float(nav_df[pid].iloc[i - lb])
                    cur_v = float(nav_df[pid].iloc[i - 1])
                    mom[pid] = (cur_v / prev_v - 1.0) if prev_v > 1e-9 else 0.0
                ranked = sorted(mom.items(), key=lambda kv: kv[1], reverse=True)
                chosen = [p for p, _ in ranked[:k]]
                cur_sub_w = {pid: (1.0 / len(chosen) if pid in chosen else 0.0) for pid in clean_ids}

        # Portfolio-level equity curve MA re-timing
        if equity_ma_window > 1 and len(nav_hist) >= equity_ma_window:
            if port_nav < float(np.mean(nav_hist[-equity_ma_window:])):
                cur_sub_w = {pid: 0.0 for pid in clean_ids}

        bar_ret = 0.0
        if i > 0:
            row_r = ret_df.iloc[i]
            for pid, w in cur_sub_w.items():
                bar_ret += w * float(row_r.get(pid, 0.0))

        port_nav = max(1e-6, port_nav * (1.0 + bar_ret))
        peak_nav = max(peak_nav, port_nav)
        dd = (port_nav / peak_nav - 1.0) * 100.0
        nav_hist.append(port_nav)
        if i > 0:
            port_rets.append(bar_ret)

        equity_curve.append(
            {
                "date": dates[i],
                "nav": round(port_nav, 4),
                "benchmark_nav": round(float(bench_series.iloc[i]), 4),
                "drawdown": round(dd, 2),
                "active_strategies": sum(1 for w in cur_sub_w.values() if w > 1e-6),
            }
        )
        latest_sub_weights = cur_sub_w

    # Combined target coin weights across active sub-strategies
    combined_weights: Dict[str, float] = {}
    for res in sub_results:
        pid = res["preset_id"]
        sw = latest_sub_weights.get(pid, 0.0)
        if sw <= 1e-6:
            continue
        for pos in res.get("latest_positions", []):
            sym = pos["symbol"]
            combined_weights[sym] = combined_weights.get(sym, 0.0) + float(pos["weight"]) * sw

    combined_weights = {k: round(v, 4) for k, v in sorted(combined_weights.items(), key=lambda kv: abs(kv[1]), reverse=True) if abs(v) > 1e-4}

    # Metrics
    ann_factor = _bars_per_year(interval)
    years = max(1e-4, (n_bars - 1) / ann_factor) if n_bars > 1 else 1.0
    total_ret = (port_nav - 1.0) * 100.0
    ann_ret = (math.pow(max(port_nav, 1e-6), 1.0 / years) - 1.0) * 100.0
    max_dd = min((pt["drawdown"] for pt in equity_curve), default=0.0)
    arr = np.array(port_rets, dtype=float)
    std = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0
    mean_r = float(np.mean(arr)) if len(arr) > 0 else 0.0
    sharpe = (mean_r / std) * math.sqrt(ann_factor) if std > 1e-12 else 0.0
    calmar = (ann_ret / abs(max_dd)) if abs(max_dd) > 1e-6 else 0.0

    # Pairwise correlation matrix
    corr_df = ret_df.corr().fillna(0.0)
    corr_matrix = {
        pid: {other: round(float(corr_df.loc[pid, other]), 3) for other in clean_ids}
        for pid in clean_ids
    }

    sub_summary = []
    for idx, res in enumerate(sub_results):
        pid = res["preset_id"]
        sub_summary.append(
            {
                "preset_id": pid,
                "name": CRYPTO_PRESETS[pid]["name"],
                "configured_weight": round(norm_w[idx], 3),
                "latest_active_weight": round(latest_sub_weights.get(pid, 0.0), 3),
                "total_return_pct": res["metrics"]["total_return_pct"],
                "max_drawdown_pct": res["metrics"]["max_drawdown_pct"],
                "sharpe": res["metrics"]["sharpe"],
            }
        )

    return {
        "allocation_mode": mode,
        "interval": interval,
        "preset_ids": clean_ids,
        "metrics": {
            "total_return_pct": round(total_ret, 2),
            "annual_return_pct": round(ann_ret, 2),
            "max_drawdown_pct": round(max_dd, 2),
            "sharpe": round(sharpe, 2),
            "calmar": round(calmar, 2),
            "final_equity": round(initial_capital * port_nav, 2),
            "benchmark_return_pct": round((float(bench_series.iloc[-1]) - 1.0) * 100.0, 2),
        },
        "equity_curve": equity_curve,
        "sub_strategies": sub_summary,
        "correlation_matrix": corr_matrix,
        "combined_target_weights": combined_weights,
    }


def export_v241_portfolio_config(
    preset_ids: List[str],
    allocation_mode: str = "shared_margin",
    leverage: float = 1.0,
    hold_period: str = "1H",
    combo_name: str = "event_long_trifecta_v241",
    max_gross_leverage: float = 1.0,
) -> Dict[str, Any]:
    """Generate a ready-to-run position-mgmt-trading v2.4.1 multi-strategy pool config.py."""
    clean_ids = [pid for pid in (preset_ids or []) if pid in CRYPTO_PRESETS]
    if not clean_ids:
        raise ValueError("请至少选择一个有效的策略预设")

    mode = (allocation_mode or "shared_margin").lower()
    pool_entries: List[Dict[str, Any]] = []
    for pid in clean_ids:
        pr = CRYPTO_PRESETS[pid]
        direction = pr["direction"]
        long_cap = 0.0 if direction == "short_only" else (0.5 if direction == "long_short" else 1.0)
        short_cap = 0.0 if direction == "long_only" else (0.5 if direction == "long_short" else 1.0)
        offsets = list(range(max(1, int(pr.get("offset_count", 1)))))
        f_tuples = [
            (f["name"], bool(f.get("is_sort_asc", False)), f.get("param", 14), float(f.get("weight", 1.0)))
            for f in pr.get("factor_list", [])
        ]
        pre_tuples = [
            (f["name"], f.get("param", 20), f.get("expr", "val:>0"), bool(f.get("ascending", True)))
            for f in pr.get("filter_list", [])
        ]
        post_tuples = [
            (f["name"], f.get("param", 20), f.get("expr", "val:>0"), bool(f.get("ascending", True)))
            for f in pr.get("filter_list_post", [])
        ]
        pool_entries.append(
            {
                "name": pid,
                "strategy_list": [
                    {
                        "strategy": pid,
                        "offset_list": offsets,
                        "hold_period": hold_period,
                        "is_use_spot": pr.get("market_type") == "spot",
                        "cap_weight": 1,
                        "long_cap_weight": long_cap,
                        "short_cap_weight": short_cap,
                        "long_select_coin_num": pr["select_coin_num"] if long_cap > 0 else 0,
                        "short_select_coin_num": pr["select_coin_num"] if short_cap > 0 else 0,
                        "factor_list": f_tuples,
                        "filter_list": pre_tuples,
                        "filter_list_post": post_tuples,
                    }
                ],
            }
        )

    n = len(pool_entries)
    if mode == "shared_margin":
        # Shared-margin overlay: each low-frequency event leg requests 1.0x when triggered;
        # real total exposure is capped by leverage_cap (<= max_gross_leverage) at account level.
        cap_ratios = [1.0 for _ in range(n)]
        mode_note = (
            f"共享保证金叠加模式：各低频事件腿触发时申请 1.0x 仓位，偶发重叠由账户总杠杆上限 "
            f"max_gross_leverage={max_gross_leverage:.2f}x 约束。"
        )
    else:
        cap_ratios = [round(1.0 / n, 6) for _ in range(n)]
        mode_note = f"固定等权配比模式：每条子策略分配固定资金占比 {cap_ratios[0]:.2%}。"

    strategy_config = {
        "name": "FixedRatioStrategy",
        "hold_period": hold_period,
        "params": {"cap_ratios": cap_ratios},
    }

    safe_name = "".join(ch if (ch.isalnum() or ch in ("_", "-")) else "_" for ch in combo_name).strip("_") or "event_combo_v241"
    lines = [
        '"""Quantclass position-mgmt-trading v2.4.1 Multi-Strategy Event Pool Config.',
        "",
        f"组合名称: {safe_name}",
        f"包含子策略 ({n} 腿): {', '.join(clean_ids)}",
        f"仓位模式: {mode_note}",
        "注意: 实盘请确认对应自定义截面因子（BtcSoloRallyEvent / BtcExcessQuantileGate / BtcCrashExtendHold / QuoteVolumeMean）已同步至工作台或 v2.4.1 factors/sections 目录。",
        '"""',
        "",
        f"leverage = {float(leverage):.2f}",
        f"max_gross_leverage_cap = {float(max_gross_leverage):.2f}",
        f'allocation_mode = "{mode}"',
        "",
        f"strategy_config = {strategy_config!r}",
        "",
        "strategy_pool = [",
    ]
    for entry in pool_entries:
        lines.append(f"    {entry!r},")
    lines.append("]")
    lines.append("")

    return {
        "filename": f"{safe_name}_v241_config.py",
        "combo_name": safe_name,
        "preset_ids": clean_ids,
        "allocation_mode": mode,
        "cap_ratios": cap_ratios,
        "code": "\n".join(lines),
    }
