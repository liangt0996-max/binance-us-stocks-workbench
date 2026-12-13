# -*- coding: utf-8 -*-
"""ClassicUpStreak：当前连续收涨小时数（截断至 N；截面排序易出现大量并列）。

标准单文件框架因子（仅依赖 numpy / pandas，零外部扩展与 TA-Lib 依赖）。
同时提供 `signal(*args)` 与 `signal_multi_params(df, param_list)` 两个标准入口，
可直接放入选币或仓位管理框架的 `factors/` 目录使用。
"""
import numpy as np
import pandas as pd


def _calc(df: pd.DataFrame, n: int) -> pd.Series:
    n = int(n)

    c = df['close'].astype(float)
    dl = np.log(c.where(c > 0)).diff()
    up = dl.gt(0.0)
    return up.groupby((~up).cumsum()).cumsum().clip(upper=n).astype(float).where(dl.notna())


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
