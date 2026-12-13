# -*- coding: utf-8 -*-
"""DownsideRatioRaw：下行贡献占比（过去 N 小时负收益绝对值之和 / 总绝对变动之和）。

标准单文件框架因子（仅依赖 numpy / pandas，零外部扩展与 TA-Lib 依赖）。
同时提供 `signal(*args)` 与 `signal_multi_params(df, param_list)` 两个标准入口，
可直接放入选币或仓位管理框架的 `factors/` 目录使用。
"""
import numpy as np
import pandas as pd


def _calc(df: pd.DataFrame, n: int) -> pd.Series:
    n = int(n)

    ret = df['close'].astype(float).pct_change()
    neg = (-ret).clip(lower=0.0)
    down_sum = neg.rolling(n, min_periods=1).sum()
    abs_sum = ret.abs().rolling(n, min_periods=1).sum()
    return (down_sum / (abs_sum + 1e-12)).clip(0.0, 1.0)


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
