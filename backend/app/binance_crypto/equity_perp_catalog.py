"""Verified Binance USD-M Equity, ETF, Index & Commodity Perpetuals Catalog (150+ symbols).

Serves two purposes in the workbench:
1. Purges all non-crypto TradFi perpetuals (US/KR/HK/CN equities, ETFs, indices, commodities)
   from crypto-only multi-factor & unlock universes (``quantclass_bridge._is_valid_crypto_base``).
2. Exposes the categorized 150+ equity/ETF perpetual catalog for the 24x7 US/Global equity
   perpetual watchlist and paper trading workflows.
"""
from __future__ import annotations

from typing import Any, Dict, FrozenSet, List

# Categorized active TradFi perpetual base symbols on Binance / Gate / OKX USD-M venues
EQUITY_PERP_CATALOG: Dict[str, List[str]] = {
    "US_EQUITY": [
        "TSLA", "INTC", "HOOD", "MSTR", "AMZN", "CRCL", "COIN", "PLTR", "PAYP", "META",
        "NVDA", "GOOGL", "GOOG", "AAPL", "TSM", "TSMC", "MU", "SNDK", "MSFT", "AVGO",
        "BABA", "AMD", "QCOM", "USAR", "LITE", "ORCL", "DIS", "UBER", "CSCO", "HD",
        "MRVL", "CRWV", "WMT", "JPM", "V", "BRKB", "FLNC", "DRAM", "RKLB", "CBRS",
        "SPCX", "NBIS", "WDC", "ARM", "BE", "COHR", "QNTX", "LLY", "NVO", "BBX",
        "NOK", "ASTS", "DELL", "IBM", "NOW", "CRM", "IREN", "ONDS", "BX", "HPE",
        "AMAT", "CRWD", "CRDO", "AAOI", "AXTI", "NFLX", "COST", "HIMS", "EBAY", "ZM",
        "DKNG", "RIVN", "GME", "BMNR", "ADBE", "GLW", "ASML", "LRCX", "KLAC", "ALAB",
        "SMCI", "CIEN", "SONY", "CAT", "TXN", "FLEX", "TER", "TTWO", "WEN", "GEV",
        "VRT", "SNOW", "APP", "SOFI", "PANW", "PENG", "PYPL", "GS", "KO", "RDDT",
        "NET", "VST", "SHOP", "DJT", "MRNA", "TEM", "MRK", "IONQ", "MARA", "PDD",
        "DDOG", "TEAM", "MDB", "ZS", "GTLB", "GPRO", "PATH", "AMC", "ANET", "HUT",
        "APLD", "OKLO", "TWST", "CVNA", "RUM", "XOM", "CRML", "ACN", "MP", "UNH",
        "NKE", "VKTX", "MCD", "AKAM", "SNPS", "RDW", "CEG", "BAC", "IBKR", "MDT",
        "EQT", "STM", "ABBV", "SMR", "OXY", "AMGN", "PFE", "MELI", "NU", "CCJ",
        "ETN", "JNJ", "NIO", "RBLX", "INTU", "ILMN", "BILI", "OPENAI", "ANTHROPIC",
        "NVD", "DAMD",
    ],
    "US_ETF_INDEX": [
        "QQQ", "SPY", "SOXL", "SOXS", "TQQQ", "SQQQ", "IWM", "DIA", "VOO", "EWY",
        "EWJ", "EWT", "XLE", "EWZ", "UVXY", "KORU", "XBI", "TMF", "TBT", "BITO",
        "SMH", "GDX", "NVDL", "TSLL", "MSTU", "EIDO", "EWZS", "SOXX", "IGV", "ARTY",
        "IBIT", "AMDL", "URNM", "KRE", "MAGS", "FXI", "YINN", "NAS100", "SPX500", "US30",
    ],
    "KR_EQUITY": [
        "SKHYNIX", "SKHY", "SAMSUNG", "HYUNDAI", "SAMSUNGEM", "HANMI", "LGELECTRONICS",
        "NAVER", "KODEX200",
    ],
    "HK_EQUITY": [
        "MINIMAX", "ZHIPU", "HK0700", "HK1810", "TENCENT", "POPMART", "GIGADEV",
        "KUAISHOU", "MEITUAN", "CSOPSKHYNIX2L", "CSOPSAMSUNG2L", "ZHONGJI", "HK0625",
        "BYD", "HK0992", "XIAOMI", "HK1888", "LENOVO", "BIREN", "ILUVATAR", "UBTECH",
        "KBLAMINATES",
    ],
    "CN_EQUITY": [
        "CXMT", "UNITREE",
    ],
    "COMMODITY": [
        "XAU", "XAG", "WTI", "BRENT", "GOLD", "SILVER",
    ],
    "TOKENIZED_STOCK_SUFFIX": [
        "SOXLB", "TSLAB", "NVDAX", "AAPLX", "COINX", "MSTRX", "QQQX", "SPYX",
        "AMZNX", "GOOGLX", "METAX", "MSFTX",
        "XILMN", "XDJT", "XDIS", "XMEITUAN", "XCRML", "XBILI", "XKUAISHOU",
    ],
}

ALL_EQUITY_PERP_BASES: FrozenSet[str] = frozenset(
    sym.strip().upper()
    for group in EQUITY_PERP_CATALOG.values()
    for sym in group
    if sym.strip()
)


def get_equity_perp_catalog_summary() -> Dict[str, Any]:
    """Return categorized TradFi equity/ETF/commodity perpetuals with counts and USDT pair names."""
    categories: Dict[str, Dict[str, Any]] = {}
    for cat, bases in EQUITY_PERP_CATALOG.items():
        if cat == "TOKENIZED_STOCK_SUFFIX":
            continue
        uniq = sorted(set(b.upper() for b in bases))
        categories[cat] = {
            "count": len(uniq),
            "bases": uniq,
            "symbols": [f"{b}-USDT" for b in uniq],
        }
    total_tradfi = sum(c["count"] for c in categories.values())
    return {
        "total_tradfi_perps": total_tradfi,
        "total_excluded_from_crypto": len(ALL_EQUITY_PERP_BASES),
        "categories": categories,
    }
