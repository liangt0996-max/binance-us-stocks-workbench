"""美股市场时钟入口 — 指向 tivelo_market_us.market_time (America/New_York)。"""

import sys

from tivelo_market_us import market_time as _implementation

sys.modules[__name__] = _implementation
