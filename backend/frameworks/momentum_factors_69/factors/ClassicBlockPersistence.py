# -*- coding: utf-8 -*-
"""ClassicBlockPersistence：三段持续性（把窗口切为三段，统计收涨段占比）。

标准单文件框架因子（仅依赖 numpy / pandas，零外部扩展与 TA-Lib 依赖）。
同时提供 `signal(*args)` 与 `signal_multi_params(df, param_list)` 两个标准入口，
可直接放入选币或仓位管理框架的 `factors/` 目录使用。
"""
import numpy as np
import pandas as pd


def _calc(df: pd.DataFrame, n: int) -> pd.Series:
    n = int(n)

    c = df['close'].astype(float)
    log_c = np.log(c.where(c > 0))
    bounds = [0, round(n / 3), round(2 * n / 3), n]
    legs = [log_c.shift(i) - log_c.shift(j) for i, j in zip(bounds, bounds[1:])]
    return sum((v > 0.0).astype(float) for v in legs).where(legs[-1].notna()) / 3.0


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
