# -*- coding: utf-8 -*-
"""ClassicKST：确然指标 KST（四档平滑 ROC 按 1:2:3:4 加权，N=30 为原尺度）。

标准单文件框架因子（仅依赖 numpy / pandas，零外部扩展与 TA-Lib 依赖）。
同时提供 `signal(*args)` 与 `signal_multi_params(df, param_list)` 两个标准入口，
可直接放入选币或仓位管理框架的 `factors/` 目录使用。
"""
import numpy as np
import pandas as pd

def _period(n, base, anchor):
    return max(2, int(np.floor(n * base / anchor + 0.5)))


def _calc(df: pd.DataFrame, n: int) -> pd.Series:
    n = int(n)

    c = df['close'].astype(float)
    rocs = [100.0 * c.pct_change(_period(n, k, 30)) for k in (10, 15, 20, 30)]
    spans = (10, 10, 10, 15)
    return sum((i + 1) * r.rolling(_period(n, s, 30)).mean() for i, (r, s) in enumerate(zip(rocs, spans)))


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
