# -*- coding: utf-8 -*-
"""流通量增加事件（帖 93514 前半部分）：当日流通量较前一日增加超过阈值时，标记事件后 720 小时的窗口。

数据来自 coin-cap 的 `circulating_supply`（日频，经框架 data_bridge 并入小时 K 线）。
- 日环比 = 当前值 / 24 小时前的值 - 1；
- 事件成立（> 阈值）的那一小时作为窗口起点，之后 720 小时内输出 1，其余为 NaN；
- 720 小时是帖子给的固定持仓时长，不做成参数。

用法：
    factor_list = [('流通量增加事件', True, 0.01, 1)]
    filter_list = [('流通量增加事件', 0.01, 'val:==1', True)]
"""

import numpy as np
import pandas as pd

extra_data_dict = {"coin-cap": ["circulating_supply"]}

WINDOW_HOURS = 720


def signal(*args):
    df = args[0]
    threshold = float(args[1])
    factor_name = args[2]

    if 'circulating_supply' not in df.columns:
        df[factor_name] = np.nan
        return df

    supply = pd.to_numeric(df['circulating_supply'], errors='coerce').ffill()
    daily_change = supply / supply.shift(24) - 1

    event_mask = (daily_change > threshold).fillna(False).to_numpy()
    times = pd.to_datetime(df['candle_begin_time']).to_numpy()

    if not event_mask.any():
        df[factor_name] = np.nan
        return df

    event_times = times[event_mask]
    idx = np.searchsorted(event_times, times, side='right') - 1
    valid = idx >= 0
    hours = np.full(len(times), np.nan)
    hours[valid] = (times[valid] - event_times[idx[valid]]) / np.timedelta64(1, 'h')

    df[factor_name] = np.where(valid & (hours <= WINDOW_HOURS), 1.0, np.nan)
    return df
