# -*- coding: utf-8 -*-
"""ClassicCoppock：估波指标 Coppock（两档 ROC 之和做线性加权移动平均 WMA）。

标准单文件框架因子（仅依赖 numpy / pandas，零外部扩展与 TA-Lib 依赖）。
同时提供 `signal(*args)` 与 `signal_multi_params(df, param_list)` 两个标准入口，
可直接放入选币或仓位管理框架的 `factors/` 目录使用。
"""
import numpy as np
import pandas as pd

def _period(n, base, anchor):
    return max(2, int(np.floor(n * base / anchor + 0.5)))

def _wma(s, n):
    w = np.arange(1, n + 1, dtype=float)
    w /= w.sum()
    return s.rolling(n).apply(lambda x: float(np.dot(x, w)), raw=True)


def _calc(df: pd.DataFrame, n: int) -> pd.Series:
    n = int(n)

    c = df['close'].astype(float)
    roc = 100.0 * (c.pct_change(n) + c.pct_change(_period(n, 11, 14)))
    return _wma(roc, _period(n, 10, 14))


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
