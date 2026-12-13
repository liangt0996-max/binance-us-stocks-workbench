# -*- coding: utf-8 -*-
"""ClassicPPOSignal：PPO 信号线（对 PPO 再做 9/26 比例 EMA 平滑）。

标准单文件框架因子（仅依赖 numpy / pandas，零外部扩展与 TA-Lib 依赖）。
同时提供 `signal(*args)` 与 `signal_multi_params(df, param_list)` 两个标准入口，
可直接放入选币或仓位管理框架的 `factors/` 目录使用。
"""
import numpy as np
import pandas as pd

def _ratio(a, b):
    return a / b.replace(0, np.nan)

def _period(n, base, anchor):
    return max(2, int(np.floor(n * base / anchor + 0.5)))

def _ema(s, span):
    return s.ewm(span=int(span), adjust=False, min_periods=int(span)).mean()


def _calc(df: pd.DataFrame, n: int) -> pd.Series:
    n = int(n)

    c = df['close'].astype(float)
    fast = max(2, _period(n, 12, 26))
    sig = _period(n, 9, 26)
    e_fast = _ema(c, fast)
    e_slow = _ema(c, n)
    ppo = 100.0 * _ratio(e_fast - e_slow, e_slow)
    return _ema(ppo, sig)


def signal(*args):
    df = args[0]
    n = int(args[1])
    factor_name = args[2]
    res = _calc(df, n)
    df[factor_name] = res.replace([np.inf, -np.inf], np.nan)
    return df


def signal_multi_params(df, param_list) -> dict:
    ret = dict()
    for param in param_list:
        n = int(param)
        res = _calc(df, n)
        ret[str(param)] = res.replace([np.inf, -np.inf], np.nan)
    return ret
