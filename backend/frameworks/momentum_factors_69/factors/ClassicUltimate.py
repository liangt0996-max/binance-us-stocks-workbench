# -*- coding: utf-8 -*-
"""ClassicUltimate：终极振荡器 Ultimate Oscillator（三档买压相对真实波幅加权）。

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

def _trange(h, l, c):
    pc = c.shift(1)
    return pd.concat([(h - l), (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)


def _calc(df: pd.DataFrame, n: int) -> pd.Series:
    n = int(n)

    c = df['close'].astype(float)
    h = df['high'].astype(float)
    l = df['low'].astype(float)
    pc = c.shift(1)
    bp = c - np.minimum(l, pc)
    tr = _trange(h, l, c)
    p1, p2, p3 = _period(n, 1, 4), _period(n, 1, 2), n
    a1 = _ratio(bp.rolling(p1).sum(), tr.rolling(p1).sum())
    a2 = _ratio(bp.rolling(p2).sum(), tr.rolling(p2).sum())
    a3 = _ratio(bp.rolling(p3).sum(), tr.rolling(p3).sum())
    return 100.0 * (4.0 * a1 + 2.0 * a2 + a3) / 7.0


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
