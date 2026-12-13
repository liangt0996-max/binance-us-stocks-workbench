"""
邢不行｜策略分享会
仓位管理框架

版权所有 ©️ 邢不行
微信: xbx1717

本代码仅供个人学习使用，未经授权不得复制、修改或用于商业用途。

Author: 邢不行
"""
import json

import ccxt

from pathlib import Path
from core.utils.path_kit import get_folder_path

"""
- 本脚本用于更新传统金融资产合约列表，数据保存在data文件夹下
- 更新传统金融资产合约列表会在模拟交易的时候使用
- 建议不定期运行更新
"""

tradfi_symbol_path = Path(get_folder_path('data', 'tradfi'))


def update(proxies=None):
    # 初始化交易所
    if proxies is None:
        proxies = {}
    exchange = ccxt.binance({'proxies': proxies})

    # 获取交易规则
    data = exchange.fapiPublicGetExchangeInfo()

    # 获取USDT的交易对
    _symbol_list = [x for x in data['symbols'] if x['symbol'].endswith('USDT')]

    # 获取需要的tradfi数据
    tradfi_list = []
    for symbol in _symbol_list:
        if symbol.get('contractType', '') == 'TRADIFI_PERPETUAL':
            tradfi_list.append(symbol['symbol'][:-4] + '-USDT')

    if not tradfi_list:
        return

    with open(tradfi_symbol_path / f'tradfi.json', 'w', encoding='utf-8') as f:
        json.dump(tradfi_list, f, ensure_ascii=False, indent=4)
    print(tradfi_list)
    print(f'传统资产数据更新完成')
    print('-' * 32)
    print('\n')


if __name__ == '__main__':
    update()
#󠀂󠁥󠀸󠁢󠀵󠁢󠀵󠁥󠀵󠁡󠀰󠀸󠀳󠀲󠀸󠀴󠁢󠀷󠀵󠀶󠁥󠀲󠀹󠁥󠁦󠁢󠁣󠀸󠁡󠁥󠀹󠀹󠀷󠁡󠁥󠁥󠀹󠁡󠀲󠀹󠀸󠁥󠀷󠀹󠁡󠁡󠁥󠁥󠀸󠀸󠀲󠁡󠀴󠁥󠀸󠀸󠀷󠁡󠁡󠁥󠀶󠀸󠀴󠀸󠀸󠁥󠀷󠀹󠀶󠀹󠀷󠁥󠀵󠀸󠀵󠁢󠁢󠁥󠀵󠁢󠀸󠀸󠀸󠀲󠀰󠀳󠀳󠀳󠀰󠀳󠀳󠀳󠀳󠀳󠀲󠁿
