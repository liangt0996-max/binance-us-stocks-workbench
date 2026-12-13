# -*- coding: utf-8 -*-
"""ClassicKAMABias：考夫曼自适应均线 KAMA 乖离率（路径效率调节均线速度）。

标准单文件框架因子（仅依赖 numpy / pandas，零外部扩展与 TA-Lib 依赖）。
同时提供 `signal(*args)` 与 `signal_multi_params(df, param_list)` 两个标准入口，
可直接放入选币或仓位管理框架的 `factors/` 目录使用。
"""
import numpy as np
import pandas as pd

def _ratio(a, b):
    return a / b.replace(0, np.nan)

def _kama(c, n):
    fast = 2.0 / (2.0 + 1.0)
    slow = 2.0 / (30.0 + 1.0)
    change = c.diff(n).abs()
    vol = c.diff().abs().rolling(n).sum()
    er = (change / vol.replace(0, np.nan)).fillna(0.0)
    sc = ((er * (fast - slow) + slow) ** 2).to_numpy(dtype=float)
    arr = c.to_numpy(dtype=float)
    out = np.full(len(arr), np.nan)
    if len(arr) > n:
        out[n - 1] = arr[n - 1]
        for i in range(n, len(arr)):
            prev = out[i - 1] if np.isfinite(out[i - 1]) else arr[i - 1]
            alpha = sc[i] if np.isfinite(sc[i]) else 0.0
            out[i] = prev + alpha * (arr[i] - prev)
    return pd.Series(out, index=c.index)


def _calc(df: pd.DataFrame, n: int) -> pd.Series:
    n = int(n)

    c = df['close'].astype(float)
    return _ratio(c, _kama(c, n)) - 1.0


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
