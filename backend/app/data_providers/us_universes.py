"""美股分层标的池定义 (精选核心 / 纳斯达克 100 / 标普 500 高流动性精选)。

用于选股器、因子挖掘、市场宽度计算与分批同步防限流。
"""
from __future__ import annotations

from typing import Any

from tivelo_market_us.rules import US_CORE_INDEX_SYMBOLS

from app.data_providers.us_market_provider import DEFAULT_US_UNIVERSE, US_SECTOR_ETFS

NASDAQ_100_SYMBOLS: list[str] = [
    "AAPL", "MSFT", "NVDA", "AMZN", "AVGO", "META", "TSLA", "GOOGL", "GOOG", "COST",
    "NFLX", "TMUS", "ASML", "CSCO", "AZN", "AMD", "LIN", "PEP", "ADBE", "TXN",
    "QCOM", "ISRG", "INTU", "AMGN", "BKNG", "HON", "CMCSA", "AMAT", "PANW", "VRTX",
    "ADP", "GILD", "MU", "SBUX", "ADI", "LRCX", "MELI", "KLAC", "INTC", "MDLZ",
    "PYPL", "REGN", "CRWD", "SNPS", "CDNS", "CTAS", "MAR", "ORLY", "CEG", "CSX",
    "MRVL", "PYPL", "WDAY", "FTNT", "ADSK", "ROP", "NXPI", "ABNB", "PCAR", "AEP",
    "DASH", "PAYX", "CPRT", "ROST", "MNST", "FANG", "FAST", "CHTR", "ODFL", "BKR",
    "EA", "KDP", "XEL", "VRSK", "EXC", "GEHC", "DDOG", "CCEP", "TEAM", "IDXX",
    "CTSH", "TTD", "KHC", "CSGP", "LULU", "ON", "ZS", "ANSS", "BIIB", "CDW",
    "GFS", "DXCM", "ILMN", "MDB", "MRNA", "WBD", "ARM", "PLTR", "APP", "MSTR",
]

SP500_EXTRA_LEADERS: list[str] = [
    # 金融 / 支付
    "BRK.B", "JPM", "V", "MA", "BAC", "WFC", "GS", "MS", "SPGI", "BLK",
    "AXP", "C", "SCHW", "CB", "MMC", "PGR", "ICE", "CME", "COIN", "HOOD",
    # 医疗健康
    "LLY", "UNH", "JNJ", "ABBV", "MRK", "TMO", "ABT", "DHR", "PFE", "BMY",
    "ELV", "SYK", "CI", "BSX", "MDT", "CVS", "HCA", "ZTS",
    # 消费 / 零售
    "WMT", "PG", "KO", "HD", "MCD", "PM", "LOW", "NKE", "TJX", "CL",
    "MO", "TGT", "CMG", "EL", "DIS",
    # 工业 / 军工 / 制造
    "GE", "CAT", "RTX", "UNP", "UBER", "BA", "LMT", "DE", "ETN", "UPS",
    "NOC", "GD", "MMM", "EMR", "FDX",
    # 能源 / 材料 / 公用事业 / 通信
    "XOM", "CVX", "COP", "SLB", "EOG", "OXY", "MPC", "PSX",
    "FCX", "NEM", "APD", "SHW", "NEE", "SO", "DUK", "AMT", "PLD",
    "VZ", "T", "CRM", "ORCL", "ACN", "IBM", "NOW", "UBER", "SNOW", "SQ",
]


def _dedup(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for sym in items:
        s = sym.strip().upper()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


US_UNIVERSE_PRESETS: dict[str, dict[str, Any]] = {
    "core": {
        "id": "core",
        "name": "美股精选核心池",
        "description": "热门龙头科技/金融/消费 + 四大宽基 + 11 大 GICS 行业 ETF（同步最快）",
        "symbols": _dedup(
            [r["symbol"] for r in DEFAULT_US_UNIVERSE]
            + list(US_CORE_INDEX_SYMBOLS)
            + [s["symbol"] for s in US_SECTOR_ETFS]
        ),
    },
    "nasdaq100": {
        "id": "nasdaq100",
        "name": "纳斯达克 100 (NDX)",
        "description": "纳斯达克 100 完整成分股 + 四大宽基 + 11 大 GICS 行业 ETF",
        "symbols": _dedup(
            NASDAQ_100_SYMBOLS
            + list(US_CORE_INDEX_SYMBOLS)
            + [s["symbol"] for s in US_SECTOR_ETFS]
        ),
    },
    "sp500_top": {
        "id": "sp500_top",
        "name": "标普 500 头部全行业池",
        "description": "纳指 100 + 标普 500 各行业高流动性龙头 + 行业 ETF（适合选股器与因子挖掘）",
        "symbols": _dedup(
            NASDAQ_100_SYMBOLS
            + SP500_EXTRA_LEADERS
            + list(US_CORE_INDEX_SYMBOLS)
            + [s["symbol"] for s in US_SECTOR_ETFS]
        ),
    },
}


def get_us_preset_symbols(preset: str = "core") -> list[str]:
    key = (preset or "core").strip().lower()
    info = US_UNIVERSE_PRESETS.get(key) or US_UNIVERSE_PRESETS["core"]
    return list(info["symbols"])


def list_us_presets() -> list[dict[str, Any]]:
    return [
        {
            "id": p["id"],
            "name": p["name"],
            "description": p["description"],
            "count": len(p["symbols"]),
        }
        for p in US_UNIVERSE_PRESETS.values()
    ]
