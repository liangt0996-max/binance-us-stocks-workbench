# -*- coding: utf-8 -*-
"""单根涨跌幅绝对值的历史最大值。

过去 n 根 K 线里 |close.pct_change()| 的最大值。

说明：本项目内按定义自行实现。
"""


def signal(*args):
    df = args[0]
    n = int(args[1])
    factor_name = args[2]

    df[factor_name] = df['close'].pct_change().abs().rolling(n, min_periods=1).max()

    return df


def signal_multi_params(df, param_list) -> dict:
    ret = dict()
    for param in param_list:
        n = int(param)
        ret[str(param)] = df['close'].pct_change().abs().rolling(n, min_periods=1).max()
    return ret
