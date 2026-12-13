"""加减仓规则：回撤加仓（回撤首次跌破阈值时，注入原始成本的固定比例）。"""
import pandas as pd

MODE = 'absolute'


def capital_flow(account_df: pd.DataFrame, *args) -> pd.Series:
    """
    每个回撤事件（自上一次创新高以来）首次跌破 dd_threshold 时，注资一次 = original_ratio × 原始成本。
    净值围绕阈值震荡不会重复触发；只有先创出新高、再次回撤跌破，才算新事件再触发。
    :param args: (dd_threshold, original_ratio)  例 (0.25, 0.5) = 回撤25%时加原始成本50%
    """
    dd_threshold = float(args[0])
    original_ratio = float(args[1])
    if not 0.0 < dd_threshold < 1.0:
        raise ValueError(f'DrawdownAdd 回撤阈值须在 (0, 1) 之间(小数, 0.25=25%)，收到 {dd_threshold}')
    if original_ratio <= 0.0:
        raise ValueError(f'DrawdownAdd 注资比例须 > 0，收到 {original_ratio}')
    equity = account_df['equity'].astype(float)
    amount = original_ratio * float(equity.iloc[0])             # 原始成本 ≈ 初始本金；绝对 USDT
    nav = account_df['净值'].astype(float)
    peak = nav.cummax()
    dd = nav / peak - 1.0                                       # <= 0
    breached = dd <= -dd_threshold
    epoch = (nav >= peak).cumsum()                              # 每创新高开启一个新事件段
    trigger = breached & breached.groupby(epoch).cumsum().eq(1)  # 每段内仅首个跌破 bar 触发
    flow = pd.Series(0.0, index=account_df.index)
    flow[trigger] = amount
    return flow
#󠀂󠁥󠀸󠁢󠀵󠁢󠀵󠁥󠀵󠁡󠀰󠀸󠀳󠀲󠀸󠀴󠁢󠀷󠀵󠀶󠁥󠀲󠀹󠁥󠁦󠁢󠁣󠀸󠁡󠁥󠀹󠀹󠀷󠁡󠁥󠁥󠀹󠁡󠀲󠀹󠀸󠁥󠀷󠀹󠁡󠁡󠁥󠁥󠀸󠀸󠀲󠁡󠀴󠁥󠀸󠀸󠀷󠁡󠁡󠁥󠀶󠀸󠀴󠀸󠀸󠁥󠀷󠀹󠀶󠀹󠀷󠁥󠀵󠀸󠀵󠁢󠁢󠁥󠀵󠁢󠀸󠀸󠀸󠀲󠀰󠀳󠀳󠀳󠀰󠀳󠀳󠀳󠀳󠀳󠀲󠁿
