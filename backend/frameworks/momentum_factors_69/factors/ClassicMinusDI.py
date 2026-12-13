# -*- coding: utf-8 -*-
"""ClassicMinusDI：负向方向指标 -DI（负向方向运动 / 真实波幅 × 100；做多常取低值）。

标准单文件框架因子（仅依赖 numpy / pandas，零外部扩展与 TA-Lib 依赖）。
同时提供 `signal(*args)` 与 `signal_multi_params(df, param_list)` 两个标准入口，
可直接放入选币或仓位管理框架的 `factors/` 目录使用。
"""
import numpy as np
import pandas as pd

def _ratio(a, b):
    return a / b.replace(0, np.nan)

def _trange(h, l, c):
    pc = c.shift(1)
    return pd.concat([(h - l), (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)

def _rma(s, n):
    return s.ewm(alpha=1.0 / int(n), adjust=False, min_periods=int(n)).mean()


def _calc(df: pd.DataFrame, n: int) -> pd.Series:
    n = int(n)

    c = df['close'].astype(float)
    h = df['high'].astype(float)
    l = df['low'].astype(float)
    up_m = h.diff()
    dn_m = -l.diff()
    minus_dm = dn_m.where((dn_m > up_m) & (dn_m > 0.0), 0.0)
    tr = _trange(h, l, c)
    return 100.0 * _ratio(_rma(minus_dm, n), _rma(tr, n))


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
