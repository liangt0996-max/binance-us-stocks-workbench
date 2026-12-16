# -*- coding: utf-8 -*-
"""
本所现货标记：币安是否有现货（本所现货合约域 vs 仅合约域）

- 值 1：该行对应的币在币安同时有现货（symbol_spot 非空）
- 值 0：只有合约，没有现货

用法：
    filter_list = [('本所现货标记', 1, 'val:==0')]   # 只要仅合约域
    filter_list = [('本所现货标记', 1, 'val:==1')]   # 只要本所现货合约域

来源：预处理 K 线自带的 symbol_spot 列，不用外部数据。
"""


def signal(*args):
    df = args[0]
    factor_name = args[2]

    spot = df['symbol_spot'].fillna('').astype(str).str.strip()
    df[factor_name] = (spot != '').astype(int)

    return df
