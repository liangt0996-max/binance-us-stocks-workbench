"""加减仓规则：定投（固定周期注入固定 USDT）。"""
import pandas as pd

MODE = 'absolute'


def capital_flow(account_df: pd.DataFrame, *args) -> pd.Series:
    """
    每隔 period 根 bar 注资 amount USDT。
    :param args: (period, amount)
    """
    period = int(args[0])
    amount = float(args[1])
    n = len(account_df)
    flow = pd.Series(0.0, index=account_df.index)
    if period > 0:
        flow.iloc[list(range(period - 1, n, period))] = amount
    return flow
#󠀂󠁥󠀸󠁢󠀵󠁢󠀵󠁥󠀵󠁡󠀰󠀸󠀳󠀲󠀸󠀴󠁢󠀷󠀵󠀶󠁥󠀲󠀹󠁥󠁦󠁢󠁣󠀸󠁡󠁥󠀹󠀹󠀷󠁡󠁥󠁥󠀹󠁡󠀲󠀹󠀸󠁥󠀷󠀹󠁡󠁡󠁥󠁥󠀸󠀸󠀲󠁡󠀴󠁥󠀸󠀸󠀷󠁡󠁡󠁥󠀶󠀸󠀴󠀸󠀸󠁥󠀷󠀹󠀶󠀹󠀷󠁥󠀵󠀸󠀵󠁢󠁢󠁥󠀵󠁢󠀸󠀸󠀸󠀲󠀰󠀳󠀳󠀳󠀰󠀳󠀳󠀳󠀳󠀳󠀲󠁿
