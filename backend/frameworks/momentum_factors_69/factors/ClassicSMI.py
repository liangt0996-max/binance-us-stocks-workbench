# -*- coding: utf-8 -*-
"""ClassicSMI：随机动量指数 SMI（收盘距区间中点与半宽分别双层 EMA(3) 后相除）。

标准单文件框架因子（仅依赖 numpy / pandas，零外部扩展与 TA-Lib 依赖）。
同时提供 `signal(*args)` 与 `signal_multi_params(df, param_list)` 两个标准入口，
可直接放入选币或仓位管理框架的 `factors/` 目录使用。
"""
import numpy as np
import pandas as pd

def _ratio(a, b):
    return a / b.replace(0, np.nan)


def _calc(df: pd.DataFrame, n: int) -> pd.Series:
    n = int(n)

    c = df['close'].astype(float)
    h = df['high'].astype(float).rolling(n).max()
    l = df['low'].astype(float).rolling(n).min()
    d_val = c - (h + l) / 2.0
    hl = (h - l) / 2.0
    s_d = d_val.ewm(span=3, adjust=False, min_periods=3).mean().ewm(span=3, adjust=False, min_periods=3).mean()
    s_hl = hl.ewm(span=3, adjust=False, min_periods=3).mean().ewm(span=3, adjust=False, min_periods=3).mean()
    return 100.0 * _ratio(s_d, s_hl)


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
