"""
BTCBias
"""
extra_data_dict = {
    'coin-btc': ['btc_close']
}

def signal(*args):
    df = args[0]
    n = args[1]
    factor_name = args[2]

    df['btc_bias'] = df['btc_close'] / df['btc_close'].rolling(n, min_periods=1).mean() - 1
    df[factor_name] = df['btc_bias']

    return df

def signal_multi_params(df, param_list) -> dict:
    ret = dict()
    for param in param_list:
        n = int(param)
        ret[str(param)] = df['btc_close'] / df['btc_close'].rolling(n, min_periods=1).mean() - 1
    return ret