# -*- coding: utf-8 -*-
"""成交额合计。

过去 n 根 K 线的 quote_volume 之和。

说明：本项目内按定义自行实现。
"""


def signal(*args):
    df = args[0]
    n = int(args[1])
    factor_name = args[2]

    df[factor_name] = df['quote_volume'].rolling(n, min_periods=1).sum()

    return df


def signal_multi_params(df, param_list) -> dict:
    ret = dict()
    for param in param_list:
        n = int(param)
        ret[str(param)] = df['quote_volume'].rolling(n, min_periods=1).sum()
    return ret
