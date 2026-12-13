# -*- coding: utf-8 -*-
"""ClassicBTCRatioBias：相对 BTC 比价乖离（(C / btc_close) 相对其 N 小时均线的偏离；需 df 含 btc_close 列）。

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

    c = df['close'].astype(float)
    btc = df['btc_close'].astype(float).replace(0, np.nan)
    rel = c / btc
    return _ratio(rel, rel.rolling(n).mean()) - 1.0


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
