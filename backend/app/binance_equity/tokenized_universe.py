"""币安 24×7 美股代币（Tokenized US Equities）标的池与映射服务。

负责统一维护：
- 美股正股代码 (如 NVDA, AAPL, SPY) <-> 币安美股代币资产代码 (如 NVDAB, AAPLB) <-> 乘数
- 24×7 全天候交易状态标记（区别于传统美股 RTH/盘前盘后）
- 已配置币安 API Key 时自动融合 /sapi/v1/equity/market/tokenized-assets 与 exchangeInfo；
  未配置时自动降级为内置 45 只核心美股代币清单。
"""
from __future__ import annotations

import logging
import time
from typing import Any

from tivelo_market_us.rules import normalize_us_symbol

from app.data_providers.us_market_provider import DEFAULT_US_UNIVERSE

from .client import BinanceAPIError, get_binance_client

logger = logging.getLogger(__name__)

_CACHE_TTL_SECONDS = 300.0
_cache_payload: list[dict[str, Any]] | None = None
_cache_ts: float = 0.0
_cache_source: str = "default_tokenized_universe"


def _default_tokenized_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in DEFAULT_US_UNIVERSE:
        sym = normalize_us_symbol(item["symbol"])
        token_code = f"{sym.replace('-', '').replace('.', '')}B"
        rows.append(
            {
                "symbol": sym,
                "token_symbol": token_code,
                "name": item.get("name", sym),
                "exchange": item.get("exchange", "US"),
                "asset_type": item.get("asset_type", "stock"),
                "multiplier": 1.0,
                "quote_asset": "USDC",
                "tradability": "BUY_SELL",
                "fractionable": True,
                "trading_hours": "24x7",
                "tokenized": True,
            }
        )
    return rows


def get_tokenized_universe(
    *,
    query: str | None = None,
    only_tradable: bool = True,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """获取币安 24×7 美股代币可交易清单。"""
    global _cache_payload, _cache_ts, _cache_source

    now = time.monotonic()
    if not force_refresh and _cache_payload is not None and (now - _cache_ts) < _CACHE_TTL_SECONDS:
        rows = _cache_payload
        source = _cache_source
    else:
        rows = _default_tokenized_rows()
        source = "default_tokenized_universe"
        client = get_binance_client()
        if client.has_api_key:
            try:
                tok_list = client.get_tokenized_assets()
                ex_info = client.get_exchange_info()
                ex_map: dict[str, dict[str, Any]] = {}
                for s in (ex_info or {}).get("symbols") or []:
                    sym = normalize_us_symbol(str(s.get("symbol", "")))
                    if sym:
                        ex_map[sym] = s

                merged: list[dict[str, Any]] = []
                for t in tok_list:
                    underlying = normalize_us_symbol(str(t.get("underlyingEquitySymbol", "")))
                    code = str(t.get("assetCode", "")).strip().upper()
                    if not underlying or not code:
                        continue
                    ex = ex_map.get(underlying, {})
                    merged.append(
                        {
                            "symbol": underlying,
                            "token_symbol": code,
                            "name": ex.get("name") or underlying,
                            "exchange": ex.get("exchange") or "US",
                            "asset_type": "etf" if str(ex.get("securityType", "")).upper() == "ETF" else "stock",
                            "multiplier": float(t.get("multiplier", 1.0) or 1.0),
                            "quote_asset": "USDC",
                            "tradability": str(ex.get("tradability", "BUY_SELL")),
                            "fractionable": bool(ex.get("fractionable", True)),
                            "trading_hours": "24x7",
                            "tokenized": True,
                        }
                    )
                if merged:
                    rows = merged
                    source = "binance_sapi"
            except BinanceAPIError as exc:
                logger.warning("Failed to fetch Binance tokenized universe, using default: %s", exc)

        _cache_payload = rows
        _cache_ts = now
        _cache_source = source

    filtered = rows
    if only_tradable:
        filtered = [r for r in filtered if str(r.get("tradability", "BUY_SELL")).upper() in ("BUY_SELL", "TRADABLE")]

    q = (query or "").strip().upper()
    if q:
        filtered = [
            r
            for r in filtered
            if q in r["symbol"].upper()
            or q in r["token_symbol"].upper()
            or q in str(r.get("name", "")).upper()
        ]

    return {
        "source": source,
        "trading_hours": "24x7",
        "quote_asset": "USDC",
        "total": len(filtered),
        "items": filtered,
    }


def resolve_token_symbol(symbol: str) -> dict[str, Any]:
    """根据美股代码或代币代码解析标准映射信息。"""
    sym = normalize_us_symbol(symbol)
    uni = get_tokenized_universe(only_tradable=False)["items"]
    for row in uni:
        if row["symbol"] == sym or row["token_symbol"] == sym:
            return row
    token_code = f"{sym.replace('-', '').replace('.', '')}B"
    return {
        "symbol": sym,
        "token_symbol": token_code,
        "name": sym,
        "exchange": "US",
        "asset_type": "stock",
        "multiplier": 1.0,
        "quote_asset": "USDC",
        "tradability": "BUY_SELL",
        "fractionable": True,
        "trading_hours": "24x7",
        "tokenized": True,
    }
