# -*- coding: utf-8 -*-
"""动量均值（MtmMean）。

过去 n 根 K 线里，每根的前 n 期涨跌幅取平均。

说明：此文件为本项目内按定义自行实现，不从其他项目复制。
"""


def signal(*args):
    df = args[0]
    n = int(args[1])
    factor_name = args[2]

    df[factor_name] = df['close'].pct_change(n).rolling(n, min_periods=1).mean()

    return df


def signal_multi_params(df, param_list) -> dict:
    ret = dict()
    for param in param_list:
        n = int(param)
        ret[str(param)] = df['close'].pct_change(n).rolling(n, min_periods=1).mean()
    return ret
