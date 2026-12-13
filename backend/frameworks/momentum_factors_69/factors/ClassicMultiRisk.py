# -*- coding: utf-8 -*-
"""ClassicMultiRisk：双尺度风险调整动量（N 与 N/2 两档分别波动率调整后等权）。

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


def _calc(df: pd.DataFrame, n: int) -> pd.Series:
    n = int(n)

    c = df['close'].astype(float)
    log_c = np.log(c.where(c > 0))
    dl = log_c.diff()
    k2 = _period(n, 1, 2)
    s1 = _ratio(log_c.diff(n), dl.rolling(n).std(ddof=0) * np.sqrt(n))
    s2 = _ratio(log_c.diff(k2), dl.rolling(k2).std(ddof=0) * np.sqrt(k2))
    return (s1 + s2) / 2.0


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
