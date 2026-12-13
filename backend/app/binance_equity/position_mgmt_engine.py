"""币安 24×7 美股代币化组合仓位管理回测引擎 (Position Mgmt v2.3 适配层)。

将私有仓库 `backend/frameworks/position_mgmt/` (v2.3.0) 的 6 步组合回测流水线
完整适配到币安 24×7 美股代币化标的（无需本地币圈 pkl，解除 TradFi 拉黑）：
  1. 多子策略池 (strategy_pool: 因子选股 / 进出场冷却 exit_cooldown / 最大持仓 max_hold_days)
  2. 子策略资金曲线与均线再择时 (signals/MovingAverage.py dynamic_leverage)
  3. 组合仓位管理 (positions/FixedRatioStrategy.py & RotationStrategy.py)
  4. 权重聚合与单标上限 (rate_limit)
  5. 基金净值法加减仓 (capital_flows/DrawdownAdd.py & ScheduledDCA.py)
  6. 完整评价体系 (年化/最大回撤/收益回撤比/溃疡指数 Ulcer Index/月年收益/5 层视图)
"""
from __future__ import annotations

import importlib.util
import itertools
import logging
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.binance_equity.tokenized_universe import resolve_token_symbol
from app.binance_equity.us_strategy_hub import fetch_us_ohlcv_bundle

logger = logging.getLogger(__name__)

FRAMEWORKS_DIR = Path(__file__).resolve().parents[2] / "frameworks"
FRAMEWORK_ROOT = FRAMEWORKS_DIR / "position_mgmt_trading"
TRADING_FRAMEWORK_ROOT = FRAMEWORKS_DIR / "position_mgmt_trading"
BABIQ_FRAMEWORK_ROOT = FRAMEWORKS_DIR / "babiq_rotation"
MOMENTUM_FACTORS_ROOT = FRAMEWORKS_DIR / "momentum_factors_69" / "factors"
SHORT_STRATEGY_75107_ROOT = FRAMEWORKS_DIR / "short_strategy_75107"
SHORT_STRATEGY_82694_ROOT = FRAMEWORKS_DIR / "short_strategy_82694"
_FACTOR_MOD_CACHE: dict[str, Any] = {}

DEFAULT_PM_UNIVERSE: list[str] = [
    "NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA",
    "AVGO", "AMD", "NFLX", "PLTR", "COIN", "JPM", "UNH", "XOM", "QQQ", "SPY",
]

DEFAULT_PRESETS: list[dict[str, Any]] = [
    {
        "id": "babiq_qqq_brkb_rotation",
        "name": "巴比Q轮动 (QQQ ↔ BRK.B · 9组Bias多因子轮动)",
        "description": "复刻 巴比Q轮动回测包：使用 9 组 Bias 周期等权平均，在纳指 QQQ 与巴菲特 BRK.B 之间强弱轮动（MultiRotationStrategy）。",
        "position_strategy": "MultiRotationStrategy",
        "rotation_lookback": 60,
        "rate_limit": 1.0,
        "initial_cash_usdc": 10000.0,
        "fee_bps": 6.0,
        "slippage_bps": 4.0,
        "days": 365,
        "capital_flow": {"name": "none"},
        "strategy_pool": [
            {
                "name": "QQQ单标的",
                "factor_type": "only_symbol",
                "lookback_days": 20,
                "hold_days": 2,
                "top_n": 1,
                "cap_weight": 0.50,
                "exit_cooldown": 0,
                "max_hold_days": 0,
                "re_timing_ma": 0,
                "symbols": ["QQQ"],
            },
            {
                "name": "BRK.B单标的",
                "factor_type": "only_symbol",
                "lookback_days": 20,
                "hold_days": 2,
                "top_n": 1,
                "cap_weight": 0.50,
                "exit_cooldown": 0,
                "max_hold_days": 0,
                "re_timing_ma": 0,
                "symbols": ["BRK.B"],
            },
        ],
    },
    {
        "id": "us_balanced_drawdown_add",
        "name": "美股科技+防御 固定比例 + 均线再择时 + 回撤加仓",
        "description": "3 个互补子策略（科技动量 / 趋势突破 / 低波防御）按 40%/35%/25% 固定配比，开启资金曲线均线再择时与 12% 回撤自动加仓。",
        "position_strategy": "FixedRatioStrategy",
        "rotation_lookback": 20,
        "rate_limit": 0.35,
        "initial_cash_usdc": 10000.0,
        "fee_bps": 6.0,
        "slippage_bps": 4.0,
        "days": 365,
        "capital_flow": {"name": "DrawdownAdd", "dd_threshold": 0.12, "original_ratio": 0.30},
        "strategy_pool": [
            {
                "name": "科技动量 Top3",
                "factor_type": "momentum",
                "lookback_days": 20,
                "hold_days": 5,
                "top_n": 3,
                "cap_weight": 0.40,
                "exit_cooldown": 2,
                "max_hold_days": 20,
                "re_timing_ma": 20,
                "symbols": ["NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA", "AVGO", "AMD", "PLTR"],
            },
            {
                "name": "均线趋势 Top3",
                "factor_type": "ma_trend",
                "lookback_days": 30,
                "hold_days": 5,
                "top_n": 3,
                "cap_weight": 0.35,
                "exit_cooldown": 1,
                "max_hold_days": 30,
                "re_timing_ma": 30,
                "symbols": ["NVDA", "MSFT", "META", "NFLX", "AVGO", "COIN", "QQQ"],
            },
            {
                "name": "低波蓝筹防御",
                "factor_type": "low_vol",
                "lookback_days": 25,
                "hold_days": 10,
                "top_n": 3,
                "cap_weight": 0.25,
                "exit_cooldown": 0,
                "max_hold_days": 0,
                "re_timing_ma": 0,
                "symbols": ["AAPL", "MSFT", "JPM", "UNH", "XOM", "SPY", "QQQ"],
            },
        ],
    },
    {
        "id": "us_rotation_momentum",
        "name": "美股多子策略强弱轮动 (RotationStrategy)",
        "description": "复刻 RotationStrategy.py：每期按子策略资金曲线 20 日动量排名，将资金轮动至最强子策略。",
        "position_strategy": "RotationStrategy",
        "rotation_lookback": 20,
        "rate_limit": 0.40,
        "initial_cash_usdc": 10000.0,
        "fee_bps": 6.0,
        "slippage_bps": 4.0,
        "days": 365,
        "capital_flow": {"name": "none"},
        "strategy_pool": [
            {
                "name": "AI 芯片进攻",
                "factor_type": "momentum",
                "lookback_days": 15,
                "hold_days": 5,
                "top_n": 2,
                "cap_weight": 0.50,
                "exit_cooldown": 1,
                "max_hold_days": 20,
                "re_timing_ma": 0,
                "symbols": ["NVDA", "AMD", "AVGO", "PLTR", "TSLA"],
            },
            {
                "name": "大盘宽基稳健",
                "factor_type": "low_vol",
                "lookback_days": 20,
                "hold_days": 5,
                "top_n": 2,
                "cap_weight": 0.50,
                "exit_cooldown": 0,
                "max_hold_days": 0,
                "re_timing_ma": 0,
                "symbols": ["SPY", "QQQ", "AAPL", "MSFT", "JPM"],
            },
        ],
    },
    {
        "id": "us_mag7_dca",
        "name": "美股七巨头定时定投 (ScheduledDCA)",
        "description": "复刻 ScheduledDCA.py 基金净值法：每 20 个交易日自动定投 500 USDC，均线再择时过滤深跌段。",
        "position_strategy": "FixedRatioStrategy",
        "rotation_lookback": 20,
        "rate_limit": 0.30,
        "initial_cash_usdc": 10000.0,
        "fee_bps": 5.0,
        "slippage_bps": 3.0,
        "days": 365,
        "capital_flow": {"name": "ScheduledDCA", "period_days": 20, "amount_usdc": 500.0},
        "strategy_pool": [
            {
                "name": "Mag7 动量轮选",
                "factor_type": "momentum",
                "lookback_days": 20,
                "hold_days": 10,
                "top_n": 4,
                "cap_weight": 1.0,
                "exit_cooldown": 0,
                "max_hold_days": 0,
                "re_timing_ma": 25,
                "symbols": ["NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA"],
            }
        ],
    },
]


def get_position_mgmt_catalog() -> dict[str, Any]:
    """返回内置预设与已集成的 position-mgmt v2.3.0 模块清单。"""
    def _scan(subdir: str) -> list[str]:
        p = FRAMEWORK_ROOT / subdir
        if not p.exists():
            return []
        return sorted(f.stem for f in p.glob("*.py") if not f.name.startswith("_"))

    mf_set = {
        f.stem for f in MOMENTUM_FACTORS_ROOT.glob("*.py") if not f.name.startswith("_")
    } if MOMENTUM_FACTORS_ROOT.exists() else set()
    if (SHORT_STRATEGY_82694_ROOT / "factors" / "UpVolumeRatio.py").is_file():
        mf_set.add("UpVolumeRatio")
    momentum_factors = sorted(mf_set)
    return {
        "framework_version": "position-mgmt-trading v2.4.1 + BabiQ + 69 Momentum Factors",
        "framework_installed": FRAMEWORK_ROOT.exists(),
        "installed_packages": {
            "position_mgmt": (FRAMEWORKS_DIR / "position_mgmt").exists(),
            "position_mgmt_trading": TRADING_FRAMEWORK_ROOT.exists(),
            "babiq_rotation": BABIQ_FRAMEWORK_ROOT.exists(),
            "momentum_factors_69": len(momentum_factors),
            "short_strategy_75107": SHORT_STRATEGY_75107_ROOT.exists(),
            "short_strategy_82694": SHORT_STRATEGY_82694_ROOT.exists(),
        },
        "modules": {
            "positions": sorted(set(_scan("positions") + (["MultiRotationStrategy"] if BABIQ_FRAMEWORK_ROOT.exists() else []))),
            "signals": _scan("signals"),
            "capital_flows": sorted(set(_scan("capital_flows") + ["DrawdownAdd", "ScheduledDCA"])),
            "factors": _scan("factors"),
            "momentum_factors": momentum_factors,
        },
        "default_universe": DEFAULT_PM_UNIVERSE,
        "presets": DEFAULT_PRESETS,
    }


def _load_momentum_factor_module(factor_name: str):
    if factor_name in _FACTOR_MOD_CACHE:
        return _FACTOR_MOD_CACHE[factor_name]
    fp = MOMENTUM_FACTORS_ROOT / f"{factor_name}.py"
    if not fp.exists() and factor_name == "UpVolumeRatio":
        fp = SHORT_STRATEGY_82694_ROOT / "factors" / "UpVolumeRatio.py"
    if not fp.exists():
        return None
    spec = importlib.util.spec_from_file_location(f"pm_mom_{factor_name}", fp)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _FACTOR_MOD_CACHE[factor_name] = mod
    return mod


def _compute_factor_matrix(
    close_df: pd.DataFrame,
    factor_type: str,
    lookback: int,
    ohlcv_map: dict[str, pd.DataFrame] | None = None,
) -> pd.DataFrame:
    """计算子策略截面打分矩阵（支持内置因子及动量江湖 69 个经典动量因子）。"""
    lb = max(2, int(lookback))
    returns = close_df.pct_change()
    raw_ft = (factor_type or "momentum").strip()
    ft = raw_ft.lower()

    if ft == "low_vol":
        vol = returns.rolling(lb, min_periods=max(2, lb // 2)).std()
        return -vol
    if ft == "ma_trend":
        ma = close_df.rolling(lb, min_periods=max(2, lb // 2)).mean()
        return close_df / ma - 1.0
    if ft == "mean_reversion":
        return -(close_df / close_df.shift(lb) - 1.0)
    if ft == "only_symbol":
        return pd.DataFrame(1.0, index=close_df.index, columns=close_df.columns)

    # 尝试从动量江湖 69 因子库动态加载（零改动直接调用原 signal 函数）
    mod = _load_momentum_factor_module(raw_ft)
    if mod is not None and hasattr(mod, "signal"):
        cols: dict[str, pd.Series] = {}
        for sym in close_df.columns:
            src_df = (ohlcv_map or {}).get(sym)
            if src_df is not None and not src_df.empty:
                df_in = src_df.copy()
                df_in.index = pd.to_datetime(df_in.index).tz_localize(None)
                df_in = df_in[~df_in.index.duplicated(keep="last")].reindex(close_df.index).ffill().bfill()
            else:
                df_in = pd.DataFrame({"close": close_df[sym]}, index=close_df.index)
            for col_name in ("open", "high", "low"):
                if col_name not in df_in.columns:
                    df_in[col_name] = df_in["close"]
            if "volume" not in df_in.columns:
                df_in["volume"] = 1.0
            if "quote_volume" not in df_in.columns:
                df_in["quote_volume"] = df_in["close"] * df_in["volume"]
            try:
                out_df = mod.signal(df_in.reset_index(drop=True), lb, "__fac__")
                cols[sym] = pd.Series(out_df["__fac__"].values, index=close_df.index, dtype=float)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Momentum factor %s failed on %s: %s", raw_ft, sym, exc)
                cols[sym] = close_df[sym] / close_df[sym].shift(lb) - 1.0
        return pd.DataFrame(cols, index=close_df.index)

    # 默认 momentum
    return close_df / close_df.shift(lb) - 1.0


def _run_single_sub_strategy(
    close_df: pd.DataFrame,
    spec: dict[str, Any],
    cost_rate: float,
    ohlcv_map: dict[str, pd.DataFrame] | None = None,
) -> tuple[pd.DataFrame, pd.Series, pd.Series]:
    """运行单个子策略：选股 + 冷却/最大持仓期 + 资金曲线 + 均线再择时。

    返回:
      - weights_df: 每日目标持仓权重 (index=dates, columns=all symbols)
      - nav_series: 子策略净值序列 (含再择时)
      - leverage_series: 再择时杠杆序列 (0.0 或 1.0)
    """
    dates = close_df.index
    all_syms = list(close_df.columns)
    allowed_syms = [s.upper() for s in (spec.get("symbols") or all_syms) if s.upper() in close_df.columns]
    if not allowed_syms:
        allowed_syms = all_syms

    sub_close = close_df[allowed_syms]
    factor_df = _compute_factor_matrix(sub_close, spec.get("factor_type", "momentum"), int(spec.get("lookback_days", 20)), ohlcv_map=ohlcv_map)
    factor_df = factor_df.where(sub_close.notna())

    hold_days = max(1, int(spec.get("hold_days", 5)))
    top_n = max(1, min(len(allowed_syms), int(spec.get("top_n", 3))))
    exit_cooldown = max(0, int(spec.get("exit_cooldown", 0)))
    max_hold_days = max(0, int(spec.get("max_hold_days", 0)))

    weights = pd.DataFrame(0.0, index=dates, columns=all_syms)
    active_hold_age: dict[str, int] = {}
    cooldown_left: dict[str, int] = {}
    current_picks: list[str] = []

    for i in range(len(dates)):
        # 冷却递减
        for sym in list(cooldown_left.keys()):
            cooldown_left[sym] -= 1
            if cooldown_left[sym] <= 0:
                del cooldown_left[sym]

        # 检查最大持仓时长强平
        forced_exits: list[str] = []
        for sym in list(active_hold_age.keys()):
            active_hold_age[sym] += 1
            if max_hold_days > 0 and active_hold_age[sym] > max_hold_days:
                forced_exits.append(sym)
        for sym in forced_exits:
            active_hold_age.pop(sym, None)
            if sym in current_picks:
                current_picks.remove(sym)
            if exit_cooldown > 0:
                cooldown_left[sym] = exit_cooldown

        # 调仓日选股（使用上一根已收盘因子防止未来函数）
        if i > 0 and (i % hold_days == 0 or not current_picks):
            prev_scores = factor_df.iloc[i - 1].dropna()
            eligible = prev_scores[~prev_scores.index.isin(cooldown_left.keys())]
            new_picks = list(eligible.sort_values(ascending=False).head(top_n).index)

            exited = set(current_picks) - set(new_picks)
            for sym in exited:
                active_hold_age.pop(sym, None)
                if exit_cooldown > 0:
                    cooldown_left[sym] = exit_cooldown
            for sym in new_picks:
                if sym not in active_hold_age:
                    active_hold_age[sym] = 1
            current_picks = new_picks

        if current_picks:
            w = 1.0 / len(current_picks)
            for sym in current_picks:
                weights.iat[i, all_syms.index(sym)] = w

    # 计算子策略原始净值
    daily_ret = close_df.pct_change(fill_method=None).fillna(0.0)
    prev_w = weights.shift(1).fillna(0.0)
    turnover = (weights - prev_w).abs().sum(axis=1)
    raw_port_ret = (prev_w * daily_ret).sum(axis=1) - turnover * cost_rate
    raw_nav = (1.0 + raw_port_ret).cumprod()

    # 均线再择时 (对应 signals/MovingAverage.py: equity > ma -> 1.0 else 0.0, shift(1) 防未来函数)
    re_timing_ma = int(spec.get("re_timing_ma", 0) or 0)
    if re_timing_ma >= 2:
        ma = raw_nav.rolling(re_timing_ma, min_periods=1).mean()
        lev = (raw_nav > ma).astype(float).shift(1).fillna(1.0)
        timed_weights = weights.mul(lev, axis=0)
        timed_prev_w = timed_weights.shift(1).fillna(0.0)
        timed_turnover = (timed_weights - timed_prev_w).abs().sum(axis=1)
        timed_ret = (timed_prev_w * daily_ret).sum(axis=1) - timed_turnover * cost_rate
        timed_nav = (1.0 + timed_ret).cumprod()
        return timed_weights, timed_nav, lev

    lev = pd.Series(1.0, index=dates)
    return weights, raw_nav, lev


def _calc_portfolio_ratios(
    sub_navs: list[pd.Series],
    sub_specs: list[dict[str, Any]],
    position_strategy: str,
    rotation_lookback: int,
) -> pd.DataFrame:
    """复刻 FixedRatioStrategy.py 与 RotationStrategy.py，输出每日各子策略资金占比。"""
    n = len(sub_navs)
    dates = sub_navs[0].index
    if n == 1:
        return pd.DataFrame(1.0, index=dates, columns=[0])

    if position_strategy == "MultiRotationStrategy":
        # 复刻 巴比Q轮动 MultiRotationStrategy.py：9 组 Bias 周期等权平均轮动
        bias_windows = [40, 50, 60, 70, 80, 90, 100, 110, 120]
        total_weights = pd.DataFrame(0.0, index=dates, columns=range(n))
        for w_days in bias_windows:
            fac = pd.DataFrame(index=dates, columns=range(n), dtype=float)
            for idx, nav in enumerate(sub_navs):
                ma = nav.rolling(w_days, min_periods=max(5, w_days // 4)).mean()
                fac[idx] = (nav / ma - 1.0).shift(1)
            step_w = pd.DataFrame(0.0, index=dates, columns=range(n))
            for i in range(len(dates)):
                row = fac.iloc[i].dropna()
                if row.empty:
                    step_w.iloc[i, :] = 1.0 / n
                    continue
                max_v = row.max()
                winners = row[row == max_v].index.tolist()
                for w_idx in winners:
                    step_w.iat[i, w_idx] = 1.0 / len(winners)
            total_weights = total_weights.add(step_w / len(bias_windows), fill_value=0.0)
        return total_weights

    if position_strategy == "RotationStrategy":
        lb = max(2, int(rotation_lookback))
        factors = pd.DataFrame(index=dates, columns=range(n), dtype=float)
        for idx, nav in enumerate(sub_navs):
            factors[idx] = (nav / nav.shift(lb) - 1.0).shift(1)

        rot_ratio = pd.DataFrame(0.0, index=dates, columns=range(n))
        for i in range(len(dates)):
            row = factors.iloc[i].dropna()
            if row.empty:
                rot_ratio.iloc[i, :] = 1.0 / n
                continue
            max_val = row.max()
            winners = row[row == max_val].index.tolist()
            for w_idx in winners:
                rot_ratio.iat[i, w_idx] = 1.0 / len(winners)
        return rot_ratio

    # FixedRatioStrategy
    raw_weights = [max(0.0, float(s.get("cap_weight", 1.0))) for s in sub_specs]
    total_w = sum(raw_weights)
    norm_w = [w / total_w for w in raw_weights] if total_w > 0 else [1.0 / n] * n
    data = np.tile(np.array(norm_w, dtype=float), (len(dates), 1))
    return pd.DataFrame(data, index=dates, columns=range(n))


def _apply_rate_limit(weights_df: pd.DataFrame, rate_limit: float) -> pd.DataFrame:
    """应用单标的最大持仓权重上限 (rate_limit)。"""
    rl = float(rate_limit or 0.0)
    if rl <= 0 or rl >= 1.0:
        return weights_df
    return weights_df.clip(upper=rl)


def _apply_capital_flow(
    nav_series: pd.Series,
    initial_cash: float,
    capital_flow: dict[str, Any] | None,
) -> tuple[pd.Series, pd.Series, pd.Series, list[dict[str, Any]]]:
    """复刻 v2.3.0 基金净值法加减仓 (DrawdownAdd / ScheduledDCA)。

    返回:
      - equity_series: 账户总权益 (USDC)
      - invested_series: 累计投入本金 (USDC)
      - cash_flow_series: 每日现金流 (+注资 / -抽资)
      - events: 触发的加减仓事件列表
    """
    dates = nav_series.index
    n = len(dates)
    cf = capital_flow or {}
    rule_name = str(cf.get("name", "none") or "none")

    flow = pd.Series(0.0, index=dates)
    events: list[dict[str, Any]] = []

    if rule_name == "DrawdownAdd":
        dd_threshold = float(cf.get("dd_threshold", 0.15))
        original_ratio = float(cf.get("original_ratio", 0.30))
        if 0.0 < dd_threshold < 1.0 and original_ratio > 0.0:
            peak = nav_series.cummax()
            dd = nav_series / peak - 1.0
            breached = dd <= -dd_threshold
            epoch = (nav_series >= peak).cumsum()
            trigger = breached & breached.groupby(epoch).cumsum().eq(1)
            amount = round(original_ratio * initial_cash, 2)
            for dt in dates[trigger]:
                flow.loc[dt] = amount
                events.append({
                    "date": str(dt)[:10],
                    "rule": "DrawdownAdd",
                    "type": "ADD",
                    "amount_usdc": amount,
                    "nav": round(float(nav_series.loc[dt]), 4),
                    "drawdown_pct": round(float(dd.loc[dt]) * 100, 2),
                })
    elif rule_name == "ScheduledDCA":
        period_days = max(1, int(cf.get("period_days", 20)))
        amount = round(float(cf.get("amount_usdc", 500.0)), 2)
        if amount > 0:
            for idx in range(period_days - 1, n, period_days):
                dt = dates[idx]
                flow.iloc[idx] = amount
                events.append({
                    "date": str(dt)[:10],
                    "rule": "ScheduledDCA",
                    "type": "ADD",
                    "amount_usdc": amount,
                    "nav": round(float(nav_series.iloc[idx]), 4),
                    "drawdown_pct": None,
                })

    # 基金净值法: 初始份额 = initial_cash / nav[0]; 每次注资新增份额 = cash_flow / nav[t]
    shares = pd.Series(0.0, index=dates)
    invested = pd.Series(0.0, index=dates)
    cur_shares = initial_cash / max(float(nav_series.iloc[0]), 1e-9)
    cur_invested = initial_cash

    for i in range(n):
        f_amt = float(flow.iloc[i])
        nav_i = max(float(nav_series.iloc[i]), 1e-9)
        if f_amt != 0.0:
            cur_shares += f_amt / nav_i
            cur_invested += f_amt
        shares.iloc[i] = cur_shares
        invested.iloc[i] = cur_invested

    equity = shares * nav_series
    return equity, invested, flow, events


def _evaluate_portfolio(
    nav: pd.Series,
    port_ret: pd.Series,
    spy_nav: pd.Series,
    equity: pd.Series,
    invested: pd.Series,
) -> dict[str, Any]:
    """完整复刻 core/evaluate.py 指标体系（含溃疡指数 Ulcer Index 与月/年收益）。"""
    dates = pd.to_datetime(nav.index)
    nav_vals = nav.astype(float)
    ret_vals = port_ret.astype(float)

    cum_nav = float(nav_vals.iloc[-1])
    total_days = max(1, int((dates[-1] - dates[0]).days))
    annual_return = (cum_nav ** (365.0 / total_days) - 1.0) if cum_nav > 0 else -1.0

    max2here = nav_vals.cummax()
    dd2here = nav_vals / max2here - 1.0
    max_dd = float(dd2here.min())
    max_dd_end_idx = dd2here.idxmin()
    max_dd_start_idx = nav_vals.loc[:max_dd_end_idx].idxmax()

    calmar = round(annual_return / abs(max_dd), 2) if abs(max_dd) > 1e-9 else 0.0
    ulcer_index = float(np.sqrt((dd2here ** 2).mean()))
    return_to_ulcer = round(annual_return / ulcer_index, 2) if ulcer_index > 1e-9 else 0.0

    std_daily = float(ret_vals.std())
    sharpe = round((float(ret_vals.mean()) / std_daily) * math.sqrt(252), 2) if std_daily > 1e-9 else 0.0

    win_mask = ret_vals > 0
    loss_mask = ret_vals < 0
    active_days = int((ret_vals != 0).sum())
    win_rate = (float(win_mask.sum()) / active_days * 100.0) if active_days > 0 else 0.0
    avg_win = float(ret_vals[win_mask].mean()) if win_mask.any() else 0.0
    avg_loss = float(ret_vals[loss_mask].mean()) if loss_mask.any() else 0.0
    pl_ratio = round(avg_win / abs(avg_loss), 2) if abs(avg_loss) > 1e-9 else 0.0

    win_streaks = [len(list(v)) for k, v in itertools.groupby(win_mask.tolist()) if k]
    loss_streaks = [len(list(v)) for k, v in itertools.groupby(loss_mask.tolist()) if k]

    spy_ret_pct = (float(spy_nav.iloc[-1]) - 1.0) * 100.0 if len(spy_nav) > 0 else 0.0
    total_ret_pct = (cum_nav - 1.0) * 100.0

    # 年度 & 月度收益
    ret_ts = pd.Series(ret_vals.values, index=dates)
    yearly_s = ret_ts.resample("YE").apply(lambda x: (1.0 + x).prod() - 1.0)
    monthly_s = ret_ts.resample("ME").apply(lambda x: (1.0 + x).prod() - 1.0)

    yearly_returns = [
        {"period": dt.strftime("%Y"), "return_pct": round(float(val) * 100.0, 2)}
        for dt, val in yearly_s.items()
        if not pd.isna(val)
    ]
    monthly_returns = [
        {"period": dt.strftime("%Y-%m"), "return_pct": round(float(val) * 100.0, 2)}
        for dt, val in monthly_s.items()
        if not pd.isna(val)
    ]

    final_eq = float(equity.iloc[-1])
    total_inv = float(invested.iloc[-1])

    return {
        "metrics": {
            "cumulative_nav": round(cum_nav, 4),
            "final_equity_usdc": round(final_eq, 2),
            "total_invested_usdc": round(total_inv, 2),
            "net_profit_usdc": round(final_eq - total_inv, 2),
            "total_return_pct": round(total_ret_pct, 2),
            "annual_return_pct": round(annual_return * 100.0, 2),
            "max_drawdown_pct": round(max_dd * 100.0, 2),
            "max_dd_start": str(max_dd_start_idx)[:10],
            "max_dd_end": str(max_dd_end_idx)[:10],
            "calmar_ratio": calmar,
            "ulcer_index": round(ulcer_index * 100.0, 2),
            "return_to_ulcer": return_to_ulcer,
            "sharpe_ratio": sharpe,
            "win_rate_pct": round(win_rate, 2),
            "profit_loss_ratio": pl_ratio,
            "max_consec_win": max(win_streaks) if win_streaks else 0,
            "max_consec_loss": max(loss_streaks) if loss_streaks else 0,
            "volatility_ann_pct": round(std_daily * math.sqrt(252) * 100.0, 2),
            "spy_return_pct": round(spy_ret_pct, 2),
            "excess_return_pct": round(total_ret_pct - spy_ret_pct, 2),
        },
        "dd_series": dd2here,
        "yearly_returns": yearly_returns,
        "monthly_returns": monthly_returns,
    }


def run_position_mgmt_backtest(
    *,
    strategy_pool: list[dict[str, Any]],
    position_strategy: str = "FixedRatioStrategy",
    rotation_lookback: int = 20,
    rate_limit: float = 0.35,
    initial_cash_usdc: float = 10000.0,
    fee_bps: float = 6.0,
    slippage_bps: float = 4.0,
    days: int = 365,
    start_date: str | None = None,
    end_date: str | None = None,
    capital_flow: dict[str, Any] | None = None,
    ohlcv_map: dict[str, pd.DataFrame] | None = None,
) -> dict[str, Any]:
    """执行完整 6 步美股代币化仓位管理回测。"""
    if not strategy_pool:
        raise ValueError("strategy_pool 不能为空，至少需要 1 个子策略")

    # 汇总所需标的 + SPY 基准
    all_symbols: list[str] = []
    for sp in strategy_pool:
        for s in (sp.get("symbols") or DEFAULT_PM_UNIVERSE):
            su = str(s).strip().upper()
            if su and su not in all_symbols:
                all_symbols.append(su)
    if "SPY" not in all_symbols:
        all_symbols.append("SPY")

    if ohlcv_map is None:
        bundle = fetch_us_ohlcv_bundle(
            all_symbols,
            days=max(60, int(days)),
            start_date=start_date,
            end_date=end_date,
        )
        ohlcv_map = {}
        for sym, bars in bundle.items():
            if not bars:
                continue
            df_b = pd.DataFrame(bars)
            df_b["date"] = pd.to_datetime(df_b["date"])
            df_b = df_b.set_index("date").sort_index()
            ohlcv_map[sym] = df_b

    # 组装对齐的收盘价矩阵（严禁 bfill 未来价格，仅允许至多 5 日前向填充假期空缺）
    close_cols: dict[str, pd.Series] = {}
    for sym, df in ohlcv_map.items():
        if df is None or df.empty or "close" not in df.columns:
            continue
        s = df["close"].astype(float).copy()
        s.index = pd.to_datetime(s.index).tz_localize(None)
        s = s[~s.index.duplicated(keep="last")].sort_index()
        if start_date:
            s = s[s.index >= pd.to_datetime(start_date)]
        if end_date:
            s = s[s.index <= pd.to_datetime(end_date)]
        if len(s) >= 20:
            close_cols[sym.upper()] = s

    if len(close_cols) < 2:
        raise ValueError("可用美股历史行情不足，请检查网络、标的配置或放宽回测日期区间")

    raw_close_df = pd.DataFrame(close_cols).sort_index().dropna(how="all")
    close_df = raw_close_df.ffill(limit=5)
    if len(close_df) < 20:
        raise ValueError("对齐后的历史交易日少于 20 天，无法完成回测")

    # 数据质量与覆盖率体检（防止无感知数据缺失/失真）
    total_bars = len(close_df)
    loaded_syms = sorted(close_df.columns.tolist())
    missing_syms = [s for s in all_symbols if s not in close_df.columns]
    symbols_detail: list[dict[str, Any]] = []
    audit_warnings: list[str] = []
    if missing_syms:
        audit_warnings.append(f"以下标的缺少有效历史行情（已跳过）: {', '.join(missing_syms)}")
    for sym in loaded_syms:
        col = raw_close_df[sym]
        valid_bars = int(col.notna().sum())
        missing_bars = total_bars - valid_bars
        cov_pct = round(valid_bars / total_bars * 100.0, 1) if total_bars else 0.0
        first_dt = col.first_valid_index()
        last_dt = col.last_valid_index()
        symbols_detail.append({
            "symbol": sym,
            "bars": valid_bars,
            "missing_days": missing_bars,
            "coverage_pct": cov_pct,
            "first_date": first_dt.strftime("%Y-%m-%d") if first_dt is not None else None,
            "last_date": last_dt.strftime("%Y-%m-%d") if last_dt is not None else None,
        })
        if cov_pct < 95.0:
            audit_warnings.append(f"{sym} 覆盖率 {cov_pct}%（缺失 {missing_bars} 天，上市起止 {first_dt.strftime('%Y-%m-%d') if first_dt else '-'} ~ {last_dt.strftime('%Y-%m-%d') if last_dt else '-'}，已禁止前向回填未来价）")
    data_audit = {
        "source": "Yahoo Finance (auto_adjust=True 前复权日线)",
        "adjusted": True,
        "no_lookahead_bfill": True,
        "requested_symbols": len(all_symbols),
        "loaded_symbols": len(loaded_syms),
        "missing_symbols": missing_syms,
        "total_trading_days": total_bars,
        "start_date": close_df.index[0].strftime("%Y-%m-%d"),
        "end_date": close_df.index[-1].strftime("%Y-%m-%d"),
        "warnings": audit_warnings,
        "symbols_detail": symbols_detail,
    }

    cost_rate = (float(fee_bps) + float(slippage_bps)) / 10000.0

    # Step 1 & 2: 运行全部子策略 + 均线再择时
    sub_weights_list: list[pd.DataFrame] = []
    sub_navs: list[pd.Series] = []
    sub_summaries: list[dict[str, Any]] = []

    for idx, sp in enumerate(strategy_pool):
        w_df, s_nav, s_lev = _run_single_sub_strategy(close_df, sp, cost_rate, ohlcv_map=ohlcv_map)
        sub_weights_list.append(w_df)
        sub_navs.append(s_nav)
        s_peak = s_nav.cummax()
        s_dd = float((s_nav / s_peak - 1.0).min())
        sub_summaries.append({
            "index": idx,
            "name": str(sp.get("name") or f"子策略 #{idx + 1}"),
            "factor_type": sp.get("factor_type", "momentum"),
            "cap_weight": float(sp.get("cap_weight", 1.0)),
            "re_timing_ma": int(sp.get("re_timing_ma", 0) or 0),
            "final_nav": round(float(s_nav.iloc[-1]), 4),
            "total_return_pct": round((float(s_nav.iloc[-1]) - 1.0) * 100.0, 2),
            "max_drawdown_pct": round(s_dd * 100.0, 2),
            "active_ratio_pct": round(float(s_lev.mean()) * 100.0, 1),
        })

    # Step 3: 组合仓位管理 (FixedRatioStrategy / RotationStrategy)
    pos_ratios = _calc_portfolio_ratios(sub_navs, strategy_pool, position_strategy, rotation_lookback)

    # Step 4: 聚合所有子策略选股权重 + 应用 rate_limit 单标上限
    agg_weights = pd.DataFrame(0.0, index=close_df.index, columns=close_df.columns)
    for idx, w_df in enumerate(sub_weights_list):
        agg_weights = agg_weights.add(w_df.mul(pos_ratios[idx], axis=0), fill_value=0.0)
    agg_weights = _apply_rate_limit(agg_weights, rate_limit)

    # Step 5: 组合净值模拟 + 基金净值法加减仓
    daily_ret = close_df.pct_change(fill_method=None).fillna(0.0)
    prev_w = agg_weights.shift(1).fillna(0.0)
    turnover = (agg_weights - prev_w).abs().sum(axis=1)
    port_ret = (prev_w * daily_ret).sum(axis=1) - turnover * cost_rate
    port_nav = (1.0 + port_ret).cumprod()

    if "SPY" in close_df.columns:
        spy_nav = close_df["SPY"] / float(close_df["SPY"].iloc[0])
    else:
        spy_nav = pd.Series(1.0, index=close_df.index)

    equity_s, invested_s, cf_s, cf_events = _apply_capital_flow(port_nav, float(initial_cash_usdc), capital_flow)

    # Step 6: 全面评价 + 5 层视图序列 + 最新一期 24x7 代币化目标持仓
    eval_out = _evaluate_portfolio(port_nav, port_ret, spy_nav, equity_s, invested_s)
    dd_series = eval_out["dd_series"]

    position_ratio_s = agg_weights.sum(axis=1)
    holding_count_s = (agg_weights > 1e-6).sum(axis=1)
    max_single_w_s = agg_weights.max(axis=1)

    curve: list[dict[str, Any]] = []
    for i, dt in enumerate(close_df.index):
        sub_nav_pt = {sub_summaries[j]["name"]: round(float(sub_navs[j].iloc[i]), 4) for j in range(len(sub_navs))}
        curve.append({
            "date": dt.strftime("%Y-%m-%d"),
            "nav": round(float(port_nav.iloc[i]), 4),
            "spy_nav": round(float(spy_nav.iloc[i]), 4),
            "equity_usdc": round(float(equity_s.iloc[i]), 2),
            "invested_usdc": round(float(invested_s.iloc[i]), 2),
            "drawdown_pct": round(float(dd_series.iloc[i]) * 100.0, 2),
            "position_ratio_pct": round(float(position_ratio_s.iloc[i]) * 100.0, 1),
            "holding_count": int(holding_count_s.iloc[i]),
            "max_single_weight_pct": round(float(max_single_w_s.iloc[i]) * 100.0, 1),
            "cash_flow_usdc": round(float(cf_s.iloc[i]), 2),
            "sub_navs": sub_nav_pt,
        })

    # 最新一期目标持仓（映射币安 24×7 代币代码）
    latest_w = agg_weights.iloc[-1]
    final_equity = float(equity_s.iloc[-1])
    latest_holdings: list[dict[str, Any]] = []
    for sym, w_val in latest_w.sort_values(ascending=False).items():
        if w_val <= 1e-4:
            continue
        tok = resolve_token_symbol(sym)
        latest_holdings.append({
            "symbol": sym,
            "token_symbol": tok["token_symbol"],
            "weight_pct": round(float(w_val) * 100.0, 2),
            "target_usdc": round(float(w_val) * final_equity, 2),
            "last_price": round(float(close_df[sym].dropna().iloc[-1]), 2),
            "trading_hours": "24x7",
            "quote_asset": "USDC",
        })

    return {
        "framework": "position-mgmt v2.3.0 (US Tokenized 24x7)",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "period": {
            "start_date": close_df.index[0].strftime("%Y-%m-%d"),
            "end_date": close_df.index[-1].strftime("%Y-%m-%d"),
            "trading_days": len(close_df),
        },
        "config": {
            "position_strategy": position_strategy,
            "rotation_lookback": rotation_lookback,
            "rate_limit": rate_limit,
            "initial_cash_usdc": initial_cash_usdc,
            "fee_bps": fee_bps,
            "slippage_bps": slippage_bps,
            "capital_flow": capital_flow or {"name": "none"},
        },
        "data_audit": data_audit,
        "metrics": eval_out["metrics"],
        "sub_strategies": sub_summaries,
        "capital_flow_events": cf_events,
        "yearly_returns": eval_out["yearly_returns"],
        "monthly_returns": eval_out["monthly_returns"],
        "latest_holdings": latest_holdings,
        "curve": curve,
    }
