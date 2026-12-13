# -*- coding: utf-8 -*-
"""ClassicTwoRiskResidual：双大盘（BTC + ETH）剥离残差截面因子。

标准单文件截面因子（仅依赖 numpy / pandas，零外部扩展依赖），
可直接放入框架 `sections/` 目录使用。要求行情面板中包含 BTC-USDT 与 ETH-USDT。
"""
import numpy as np
import pandas as pd


def _residual_two(panel: pd.DataFrame, n: int) -> pd.Series:
    n = int(n)
    t = pd.to_datetime(panel['candle_begin_time'])
    ref = panel.loc[
        panel['symbol'].isin(['BTC-USDT', 'ETH-USDT']),
        ['candle_begin_time', 'symbol', 'close'],
    ]
    prices = ref.pivot(index='candle_begin_time', columns='symbol', values='close')
    if any(s not in prices for s in ('BTC-USDT', 'ETH-USDT')):
        return pd.Series(np.nan, index=panel.index)

    result = pd.Series(np.nan, index=panel.index, dtype=float)
    for _, rows in panel.groupby('symbol', observed=True):
        rows = rows.sort_values('candle_begin_time')
        ts = t.loc[rows.index]
        bars = prices.reindex(pd.DatetimeIndex(ts)).set_axis(rows.index)
        bars['asset'] = rows['close'].astype(float)
        valid = bars.notna().all(axis=1) & bars.gt(0.0).all(axis=1)
        breaks = (
            ts.diff().ne(pd.Timedelta(hours=1))
            | ~valid
            | ~valid.shift(fill_value=False)
        ).cumsum()
        for _, seg in bars[valid].groupby(breaks[valid]):
            if len(seg) < 2 * n + 1:
                continue
            ret = seg.pct_change()
            x, z, y = ret['BTC-USDT'], ret['ETH-USDT'], ret['asset']
            a = x.rolling(n).var()
            d = z.rolling(n).var()
            c = x.rolling(n).cov(z)
            e = y.rolling(n).cov(x)
            f = y.rolling(n).cov(z)
            det = a * d - c * c
            det = det.where(det > 1e-10 * a * d)
            bx = (e * d - f * c) / det
            bz = (f * a - e * c) / det
            alpha = y.rolling(n).mean() - bx * x.rolling(n).mean() - bz * z.rolling(n).mean()
            resid = y - (alpha.shift(1) + bx.shift(1) * x + bz.shift(1) * z)
            result.loc[seg.index] = resid.rolling(n).sum()
    return result.replace([np.inf, -np.inf], np.nan)


def signal(candle_df: pd.DataFrame, param, *args):
    factor_name = args[0]
    candle_df[factor_name] = _residual_two(candle_df, int(param))
    return candle_df


def signal_multi_params(candle_df: pd.DataFrame, param_list) -> dict:
    return {str(p): _residual_two(candle_df, int(p)) for p in param_list}
