"""Provider registry — 默认美股混合源 (us_binance_yf)，兼容 TickFlow。"""
from __future__ import annotations

from app.data_providers.tickflow_provider import TickFlowProvider
from app.data_providers.us_market_provider import USMarketProvider

_PROVIDERS = {
    "us_binance_yf": USMarketProvider,
    "yfinance": USMarketProvider,
    "binance": USMarketProvider,
    "tickflow": TickFlowProvider,
}


def get_provider(name: str = "us_binance_yf"):
    provider_cls = _PROVIDERS.get((name or "us_binance_yf").lower())
    if provider_cls is None:
        raise ValueError(f"Unsupported data provider: {name}")
    return provider_cls()
