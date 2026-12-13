# -*- coding: utf-8 -*-
"""ClassicRSTRPrice：近重远轻加权后滞后 N/24 的价格版相对强弱动量。

标准单文件框架因子（仅依赖 numpy / pandas，零外部扩展与 TA-Lib 依赖）。
同时提供 `signal(*args)` 与 `signal_multi_params(df, param_list)` 两个标准入口，
可直接放入选币或仓位管理框架的 `factors/` 目录使用。
"""
import numpy as np
import pandas as pd

def _decay(c, n):
    dl = np.log(c.where(c > 0)).diff()
    w = 0.5 ** (np.arange(n - 1, -1, -1, dtype=float) / max(1.0, n / 4.0))
    return dl.rolling(n).apply(lambda x: float(np.dot(x, w)), raw=True)


def _calc(df: pd.DataFrame, n: int) -> pd.Series:
    n = int(n)

    c = df['close'].astype(float)
    return _decay(c, n).shift(max(1, round(n / 24)))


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
