"""
过去 n 小时主动买入成交额占比

taker_buy_quote_asset_volume 之和 ÷ quote_volume 之和。
数值越高，主动买入成交额占总成交额越大。

来源：论坛帖 94134（作者 boy）正文给出的因子代码。
"""


def signal(*args):
    df = args[0]
    n = int(args[1])
    factor_name = args[2]

    buy_quote_volume = df['taker_buy_quote_asset_volume'].rolling(n, min_periods=1).sum()
    quote_volume = df['quote_volume'].rolling(n, min_periods=1).sum()
    df[factor_name] = buy_quote_volume / quote_volume

    return df


def signal_multi_params(df, param_list) -> dict:
    ret = dict()
    for param in param_list:
        n = int(param)
        buy_quote_volume = df['taker_buy_quote_asset_volume'].rolling(n, min_periods=1).sum()
        quote_volume = df['quote_volume'].rolling(n, min_periods=1).sum()
        ret[str(param)] = buy_quote_volume / quote_volume
    return ret
