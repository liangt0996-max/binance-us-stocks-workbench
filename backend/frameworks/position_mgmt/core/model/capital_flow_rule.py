"""加减仓规则加载器（仿 core/model/timing_signal.py 的 TimingSignal）。"""
import importlib
from typing import NamedTuple

import pandas as pd

# 加减仓模式的引擎编码（numba start_simulation/compute_capital_flow 的 int 契约，唯一定义点）
MODE_OFF = -1        # 关闭（无出入金）
MODE_ABSOLUTE = 0    # 绝对金额（USDT）
MODE_RATIO = 1       # 当前权益比例（小数，0.1 = 10%）
MODE_AUTO = 2        # 自动：|值|<=100 按百分比，>100 按绝对 USDT


class CapitalFlow(NamedTuple):
    """一次回测的完整出入金载荷：每 bar 金额序列 + 模式编码。"""
    series: pd.Series
    mode: int


class CapitalFlowRule:
    def __init__(self, name: str, params=(), mode: str = 'absolute'):
        self.name = name
        self.params = params
        self.mode = mode

        module = importlib.import_module(f'capital_flows.{name}')
        self.module_name = module.__name__
        self.capital_flow = getattr(module, 'capital_flow')
        # 模块级 MODE 覆盖 config 传入的 mode
        if hasattr(module, 'MODE'):
            self.mode = getattr(module, 'MODE')

    _MODE_INT = {'absolute': MODE_ABSOLUTE, 'ratio': MODE_RATIO, 'auto': MODE_AUTO}

    def get_flow(self, account_df: pd.DataFrame) -> CapitalFlow:
        series = self.capital_flow(account_df, *self.params)
        if self.mode not in self._MODE_INT:
            raise ValueError(f"未知 capital_flow mode: {self.mode!r}，支持 {list(self._MODE_INT)}")
        return CapitalFlow(series, self._MODE_INT[self.mode])

    def __repr__(self) -> str:
        return f'{self.name}({self.params}, mode={self.mode})'
#󠀂󠁥󠀸󠁢󠀵󠁢󠀵󠁥󠀵󠁡󠀰󠀸󠀳󠀲󠀸󠀴󠁢󠀷󠀵󠀶󠁥󠀲󠀹󠁥󠁦󠁢󠁣󠀸󠁡󠁥󠀹󠀹󠀷󠁡󠁥󠁥󠀹󠁡󠀲󠀹󠀸󠁥󠀷󠀹󠁡󠁡󠁥󠁥󠀸󠀸󠀲󠁡󠀴󠁥󠀸󠀸󠀷󠁡󠁡󠁥󠀶󠀸󠀴󠀸󠀸󠁥󠀷󠀹󠀶󠀹󠀷󠁥󠀵󠀸󠀵󠁢󠁢󠁥󠀵󠁢󠀸󠀸󠀸󠀲󠀰󠀳󠀳󠀳󠀰󠀳󠀳󠀳󠀳󠀳󠀲󠁿
