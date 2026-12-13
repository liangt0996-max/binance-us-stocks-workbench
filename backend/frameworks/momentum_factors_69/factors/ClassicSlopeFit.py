# -*- coding: utf-8 -*-
"""ClassicSlopeFit：拟合优度加权回归斜率（对数价格斜率 × R^2）。

标准单文件框架因子（仅依赖 numpy / pandas，零外部扩展与 TA-Lib 依赖）。
同时提供 `signal(*args)` 与 `signal_multi_params(df, param_list)` 两个标准入口，
可直接放入选币或仓位管理框架的 `factors/` 目录使用。
"""
import numpy as np
import pandas as pd

def _ols_slope(s, n):
    t = np.arange(n, dtype=float)
    t -= t.mean()
    denom = float(np.dot(t, t))
    return s.rolling(n).apply(lambda x: float(np.dot(x, t)) / denom, raw=True)

def _ols_corr(s, n):
    t = pd.Series(np.arange(len(s), dtype=float), index=s.index)
    return s.rolling(n).corr(t).clip(-1.0, 1.0)


def _calc(df: pd.DataFrame, n: int) -> pd.Series:
    n = int(n)

    c = df['close'].astype(float)
    log_c = np.log(c.where(c > 0))
    return _ols_slope(log_c, n) * (_ols_corr(log_c, n) ** 2)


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
