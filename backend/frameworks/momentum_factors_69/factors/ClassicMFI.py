# -*- coding: utf-8 -*-
"""ClassicMFI：资金流量指标 MFI（成交额加权版 RSI，0~100）。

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

    tp = (df['high'].astype(float) + df['low'].astype(float) + df['close'].astype(float)) / 3.0
    mf = tp * df['volume'].astype(float)
    dtp = tp.diff()
    pos = mf.where(dtp > 0.0, 0.0).rolling(n).sum()
    neg = mf.where(dtp < 0.0, 0.0).rolling(n).sum()
    return 100.0 * _ratio(pos, pos + neg)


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
