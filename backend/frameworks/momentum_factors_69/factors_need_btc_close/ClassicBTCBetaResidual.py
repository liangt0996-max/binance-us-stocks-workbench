# -*- coding: utf-8 -*-
"""ClassicBTCBetaResidual：扣除滞后一期 BTC Beta 暴露后的 N 小时累计残差收益（需 df 含 btc_close 列）。

标准单文件框架因子（仅依赖 numpy / pandas，零外部扩展与 TA-Lib 依赖）。
同时提供 `signal(*args)` 与 `signal_multi_params(df, param_list)` 两个标准入口，
可直接放入选币或仓位管理框架的 `factors/` 目录使用。
"""
import numpy as np
import pandas as pd

def _btc_reg(ret, mkt, n):
    cov = ret.rolling(n).cov(mkt)
    var = mkt.rolling(n).var().replace(0, np.nan)
    beta = cov / var
    alpha = ret.rolling(n).mean() - beta * mkt.rolling(n).mean()
    return alpha, beta


def _calc(df: pd.DataFrame, n: int) -> pd.Series:
    n = int(n)

    ret = df['close'].astype(float).pct_change()
    mkt = df['btc_close'].astype(float).pct_change()
    _, beta = _btc_reg(ret, mkt, n)
    return (ret - beta.shift(1) * mkt).rolling(n).sum()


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
