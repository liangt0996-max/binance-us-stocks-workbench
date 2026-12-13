"""美股混合数据源 Provider (yfinance 历史/复权/期权链报价 + 币安美股实时盘口与标的列表)。

设计原则:
- 免 API Key 开箱即用: 未配置币安 Key 时自动使用内置精选美股/ETF 清单 + yfinance 行情与 K 线。
- 已配置币安 Key 时: 标的维表自动拉取 `/sapi/v1/equity/market/exchangeInfo` (7,000+ 美股与 ETF)，
  实时报价优先融合 `/sapi/v1/equity/market/quote` 的最优买一/卖一盘口。
- 历史日 K、分钟 K、拆股/分红复权因子与期权链实时报价/IV 统一由 yfinance 提供。
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta
from typing import Any

import polars as pl
from tivelo_market_us.rules import US_CORE_INDEX_NAMES, normalize_us_symbol

from app.binance_equity import BinanceAPIError, get_binance_client
from app.data_providers.base import AssetType, ProviderCapabilities
from app.data_providers.normalizer import normalize_daily, normalize_instruments

logger = logging.getLogger(__name__)

# 免 Key 开箱即用的核心美股 + ETF 清单 (热门科技、金融、消费、医疗、中概、宽基/行业 ETF)
DEFAULT_US_UNIVERSE: list[dict[str, str]] = [
    # 四大宽基指数 ETF
    {"symbol": "SPY", "name": "SPDR S&P 500 ETF", "exchange": "NYSE", "asset_type": "etf"},
    {"symbol": "QQQ", "name": "Invesco QQQ Trust (Nasdaq-100)", "exchange": "NASDAQ", "asset_type": "etf"},
    {"symbol": "DIA", "name": "SPDR Dow Jones Industrial Average ETF", "exchange": "NYSE", "asset_type": "etf"},
    {"symbol": "IWM", "name": "iShares Russell 2000 ETF", "exchange": "NYSE", "asset_type": "etf"},
    # 行业与大宗/美债 ETF
    {"symbol": "SMH", "name": "VanEck Semiconductor ETF", "exchange": "NASDAQ", "asset_type": "etf"},
    {"symbol": "XLK", "name": "Technology Select Sector SPDR", "exchange": "NYSE", "asset_type": "etf"},
    {"symbol": "XLF", "name": "Financial Select Sector SPDR", "exchange": "NYSE", "asset_type": "etf"},
    {"symbol": "XLE", "name": "Energy Select Sector SPDR", "exchange": "NYSE", "asset_type": "etf"},
    {"symbol": "XLV", "name": "Health Care Select Sector SPDR", "exchange": "NYSE", "asset_type": "etf"},
    {"symbol": "GLD", "name": "SPDR Gold Shares", "exchange": "NYSE", "asset_type": "etf"},
    {"symbol": "TLT", "name": "iShares 20+ Year Treasury Bond ETF", "exchange": "NASDAQ", "asset_type": "etf"},
    {"symbol": "IBIT", "name": "iShares Bitcoin Trust ETF", "exchange": "NASDAQ", "asset_type": "etf"},
    {"symbol": "TQQQ", "name": "ProShares UltraPro QQQ (3x)", "exchange": "NASDAQ", "asset_type": "etf"},
    {"symbol": "SQQQ", "name": "ProShares UltraPro Short QQQ (-3x)", "exchange": "NASDAQ", "asset_type": "etf"},
    # 科技巨头 & AI 核心
    {"symbol": "AAPL", "name": "Apple Inc.", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "MSFT", "name": "Microsoft Corporation", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "NVDA", "name": "NVIDIA Corporation", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "AMZN", "name": "Amazon.com Inc.", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "GOOGL", "name": "Alphabet Inc. Class A", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "META", "name": "Meta Platforms Inc.", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "TSLA", "name": "Tesla Inc.", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "AVGO", "name": "Broadcom Inc.", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "TSM", "name": "Taiwan Semiconductor Mfg (ADR)", "exchange": "NYSE", "asset_type": "stock"},
    {"symbol": "AMD", "name": "Advanced Micro Devices", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "ORCL", "name": "Oracle Corporation", "exchange": "NYSE", "asset_type": "stock"},
    {"symbol": "PLTR", "name": "Palantir Technologies", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "NFLX", "name": "Netflix Inc.", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "MU", "name": "Micron Technology", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "ARM", "name": "Arm Holdings plc", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "ASML", "name": "ASML Holding N.V.", "exchange": "NASDAQ", "asset_type": "stock"},
    # 加密概念 / 金融 / 消费 / 医药
    {"symbol": "COIN", "name": "Coinbase Global Inc.", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "MSTR", "name": "Strategy (MicroStrategy)", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "HOOD", "name": "Robinhood Markets Inc.", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "CRCL", "name": "Circle Internet Group", "exchange": "NYSE", "asset_type": "stock"},
    {"symbol": "JPM", "name": "JPMorgan Chase & Co.", "exchange": "NYSE", "asset_type": "stock"},
    {"symbol": "V", "name": "Visa Inc.", "exchange": "NYSE", "asset_type": "stock"},
    {"symbol": "BRK-B", "name": "Berkshire Hathaway Class B", "exchange": "NYSE", "asset_type": "stock"},
    {"symbol": "LLY", "name": "Eli Lilly and Company", "exchange": "NYSE", "asset_type": "stock"},
    {"symbol": "UNH", "name": "UnitedHealth Group", "exchange": "NYSE", "asset_type": "stock"},
    {"symbol": "COST", "name": "Costco Wholesale", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "WMT", "name": "Walmart Inc.", "exchange": "NYSE", "asset_type": "stock"},
    # 热门中概股
    {"symbol": "BABA", "name": "Alibaba Group (ADR)", "exchange": "NYSE", "asset_type": "stock"},
    {"symbol": "PDD", "name": "PDD Holdings (ADR)", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "JD", "name": "JD.com Inc. (ADR)", "exchange": "NASDAQ", "asset_type": "stock"},
    {"symbol": "BIDU", "name": "Baidu Inc. (ADR)", "exchange": "NASDAQ", "asset_type": "stock"},
]


# 美股 11 大 GICS 行业 SPDR ETF (用于看板行业轮动热力图)
US_SECTOR_ETFS: list[dict[str, str]] = [
    {"symbol": "XLK", "name": "科技", "en": "Technology"},
    {"symbol": "XLF", "name": "金融", "en": "Financials"},
    {"symbol": "XLV", "name": "医疗健康", "en": "Health Care"},
    {"symbol": "XLY", "name": "可选消费", "en": "Consumer Disc."},
    {"symbol": "XLC", "name": "通信服务", "en": "Comm. Services"},
    {"symbol": "XLI", "name": "工业", "en": "Industrials"},
    {"symbol": "XLP", "name": "必选消费", "en": "Consumer Staples"},
    {"symbol": "XLE", "name": "能源", "en": "Energy"},
    {"symbol": "XLU", "name": "公用事业", "en": "Utilities"},
    {"symbol": "XLRE", "name": "房地产", "en": "Real Estate"},
    {"symbol": "XLB", "name": "原材料", "en": "Materials"},
]


def _to_yf_symbol(symbol: str) -> str:
    """将币安/美股代码转为 yfinance 兼容格式 (如 BRK.B -> BRK-B)。"""
    s = normalize_us_symbol(symbol)
    if "." in s and not s.endswith((".SH", ".SZ", ".BJ")):
        return s.replace(".", "-")
    return s


class USMarketProvider:
    """美股数据源 Provider (yfinance + 币安美股实时盘口)。"""

    name = "us_binance_yf"
    capabilities = ProviderCapabilities(
        instruments=True,
        daily=True,
        adj_factor=True,
        minute=True,
        realtime=True,
        depth5=False,
        financial=True,
    )

    def get_instruments(self, asset_type: AssetType = "stock") -> pl.DataFrame:
        if asset_type == "index":
            rows = [
                {
                    "symbol": sym,
                    "name": name,
                    "exchange": "US",
                    "asset_type": "index",
                }
                for sym, name in US_CORE_INDEX_NAMES.items()
            ]
            return normalize_instruments(rows, asset_type="index", source=self.name)

        # 优先使用币安 exchangeInfo 获取全量可交易美股/ETF
        client = get_binance_client()
        if client.has_api_key:
            try:
                info = client.get_exchange_info()
                symbols = (info or {}).get("symbols") or []
                if symbols:
                    default_names = {r["symbol"]: r["name"] for r in DEFAULT_US_UNIVERSE}
                    rows = []
                    for item in symbols:
                        sym = normalize_us_symbol(str(item.get("symbol", "")))
                        if not sym:
                            continue
                        rows.append({
                            "symbol": sym,
                            "name": default_names.get(sym, sym),
                            "exchange": "US",
                            "asset_type": asset_type,
                            "tradability": item.get("tradability", "BUY_SELL"),
                            "fractionable": bool(item.get("fractionable", False)),
                            "overnight_supported": bool(item.get("overnightSupported", False)),
                        })
                    return normalize_instruments(rows, asset_type=asset_type, source="binance_equity")
            except BinanceAPIError as exc:
                logger.warning("Binance exchangeInfo unavailable, fallback to default US universe: %s", exc)

        filtered = [
            r for r in DEFAULT_US_UNIVERSE
            if asset_type == "stock" or r["asset_type"] == asset_type
        ]
        return normalize_instruments(filtered, asset_type=asset_type, source=self.name)

    def get_daily(
        self,
        symbols: list[str],
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        asset_type: AssetType = "stock",  # noqa: ARG002
    ) -> pl.DataFrame:
        if not symbols:
            return pl.DataFrame()
        import yfinance as yf

        end_dt = end_time or datetime.now()
        start_dt = start_time or (end_dt - timedelta(days=365))
        yf_map = {_to_yf_symbol(s): normalize_us_symbol(s) for s in symbols}
        tickers = list(yf_map.keys())

        try:
            pdf = yf.download(
                tickers=tickers if len(tickers) > 1 else tickers[0],
                start=start_dt.strftime("%Y-%m-%d"),
                end=(end_dt + timedelta(days=1)).strftime("%Y-%m-%d"),
                interval="1d",
                auto_adjust=False,
                actions=False,
                progress=False,
                group_by="ticker",
                threads=True,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("yfinance daily download failed: %s", exc)
            return pl.DataFrame()

        if pdf is None or pdf.empty:
            return pl.DataFrame()

        rows: list[dict[str, Any]] = []
        if len(tickers) == 1:
            sym = yf_map[tickers[0]]
            sub = pdf[tickers[0]] if isinstance(pdf.columns, type(pdf.columns)) and tickers[0] in pdf.columns else pdf
            rows.extend(self._extract_daily_rows(sym, sub))
        else:
            for yf_sym, orig_sym in yf_map.items():
                if yf_sym in pdf.columns.get_level_values(0):
                    rows.extend(self._extract_daily_rows(orig_sym, pdf[yf_sym]))

        if not rows:
            return pl.DataFrame()
        df = pl.DataFrame(rows)
        return normalize_daily(df, source=self.name)

    @staticmethod
    def _extract_daily_rows(symbol: str, sub_pdf: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if sub_pdf is None or sub_pdf.empty:
            return out
        sub = sub_pdf.dropna(subset=["Close"])
        for idx, row in sub.iterrows():
            d = idx.date() if hasattr(idx, "date") else date.fromisoformat(str(idx)[:10])
            close_val = float(row["Close"])
            vol_val = float(row.get("Volume", 0.0) or 0.0)
            out.append({
                "symbol": symbol,
                "date": d,
                "open": float(row.get("Open", close_val) or close_val),
                "high": float(row.get("High", close_val) or close_val),
                "low": float(row.get("Low", close_val) or close_val),
                "close": close_val,
                "volume": vol_val,
                "amount": close_val * vol_val,
            })
        return out

    def get_adj_factors(
        self,
        symbols: list[str],
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        asset_type: AssetType = "stock",  # noqa: ARG002
    ) -> pl.DataFrame:
        """通过 yfinance 的 Adj Close / Close 比值导出复权因子。"""
        if not symbols:
            return pl.DataFrame()
        import yfinance as yf

        end_dt = end_time or datetime.now()
        start_dt = start_time or (end_dt - timedelta(days=365 * 3))
        rows: list[dict[str, Any]] = []
        for s in symbols:
            orig = normalize_us_symbol(s)
            try:
                hist = yf.Ticker(_to_yf_symbol(orig)).history(
                    start=start_dt.strftime("%Y-%m-%d"),
                    end=(end_dt + timedelta(days=1)).strftime("%Y-%m-%d"),
                    auto_adjust=False,
                    actions=True,
                )
            except Exception as exc:  # noqa: BLE001
                logger.debug("yfinance adj_factors failed for %s: %s", orig, exc)
                continue
            if hist is None or hist.empty:
                continue
            for idx, row in hist.iterrows():
                split = float(row.get("Stock Splits", 0.0) or 0.0)
                div = float(row.get("Dividends", 0.0) or 0.0)
                if split > 0 or div > 0:
                    d = idx.date() if hasattr(idx, "date") else date.fromisoformat(str(idx)[:10])
                    close_val = float(row.get("Close", 0.0) or 0.0)
                    factor = split if split > 0 else 1.0
                    if div > 0 and close_val > div:
                        factor *= close_val / (close_val - div)
                    rows.append({
                        "symbol": orig,
                        "date": d,
                        "adj_factor": float(factor),
                        "source": self.name,
                    })
        return pl.DataFrame(rows) if rows else pl.DataFrame()

    def get_minute(
        self,
        symbols: list[str],
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        asset_type: AssetType = "stock",
        freq: str = "1m",
        on_chunk_done: Callable[[int, int], None] | None = None,
    ) -> pl.DataFrame:
        parts = [
            df for df in self.iter_minute(symbols, start_time, end_time, asset_type, freq, on_chunk_done)
            if not df.is_empty()
        ]
        return pl.concat(parts, how="diagonal_relaxed") if parts else pl.DataFrame()

    def iter_minute(
        self,
        symbols: list[str],
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        asset_type: AssetType = "stock",  # noqa: ARG002
        freq: str = "1m",
        on_chunk_done: Callable[[int, int], None] | None = None,
    ) -> Iterator[pl.DataFrame]:
        import yfinance as yf

        interval = freq if freq in ("1m", "2m", "5m", "15m", "30m", "60m") else "5m"
        total = len(symbols)
        for idx_num, sym in enumerate(symbols, start=1):
            orig = normalize_us_symbol(sym)
            try:
                hist = yf.Ticker(_to_yf_symbol(orig)).history(
                    period="5d" if interval == "1m" else "1mo",
                    interval=interval,
                    prepost=True,
                )
            except Exception as exc:  # noqa: BLE001
                logger.debug("yfinance minute failed for %s: %s", orig, exc)
                hist = None
            if hist is not None and not hist.empty:
                rows = []
                for ts, row in hist.iterrows():
                    close_val = float(row["Close"])
                    vol_val = float(row.get("Volume", 0.0) or 0.0)
                    ts_dt = ts.to_pydatetime() if hasattr(ts, "to_pydatetime") else ts
                    rows.append({
                        "symbol": orig,
                        "timestamp": int(ts_dt.timestamp() * 1000),
                        "datetime": ts_dt.replace(tzinfo=None),
                        "open": float(row.get("Open", close_val) or close_val),
                        "high": float(row.get("High", close_val) or close_val),
                        "low": float(row.get("Low", close_val) or close_val),
                        "close": close_val,
                        "volume": vol_val,
                        "amount": close_val * vol_val,
                    })
                if rows:
                    yield pl.DataFrame(rows)
            if on_chunk_done:
                on_chunk_done(idx_num, total)

    def get_realtime(self, symbols: list[str]) -> list[dict[str, Any]]:
        """融合币安美股盘口报价 (/sapi/v1/equity/market/quote) 与 yfinance 涨跌幅快照。"""
        import yfinance as yf

        client = get_binance_client()
        results: list[dict[str, Any]] = []
        now_ms = int(datetime.now().timestamp() * 1000)

        for raw_sym in symbols:
            sym = normalize_us_symbol(raw_sym)
            bid_price: float | None = None
            ask_price: float | None = None
            bid_size: float | None = None
            ask_size: float | None = None
            source = "yfinance"

            if client.has_api_key:
                try:
                    bq = client.get_latest_quote(sym)
                    if isinstance(bq, dict) and (bq.get("bidPrice") or bq.get("askPrice")):
                        bid_price = float(bq["bidPrice"]) if bq.get("bidPrice") is not None else None
                        ask_price = float(bq["askPrice"]) if bq.get("askPrice") is not None else None
                        bid_size = float(bq["bidSize"]) if bq.get("bidSize") is not None else None
                        ask_size = float(bq["askSize"]) if bq.get("askSize") is not None else None
                        source = "binance+yfinance"
                except BinanceAPIError:
                    pass

            last_price: float | None = None
            prev_close: float | None = None
            open_price: float | None = None
            high_price: float | None = None
            low_price: float | None = None
            volume: float = 0.0
            try:
                fi = yf.Ticker(_to_yf_symbol(sym)).fast_info
                last_price = float(fi.get("lastPrice")) if fi.get("lastPrice") is not None else None
                prev_close = float(fi.get("previousClose")) if fi.get("previousClose") is not None else None
                open_price = float(fi.get("open")) if fi.get("open") is not None else None
                high_price = float(fi.get("dayHigh")) if fi.get("dayHigh") is not None else None
                low_price = float(fi.get("dayLow")) if fi.get("dayLow") is not None else None
                volume = float(fi.get("lastVolume") or 0.0)
            except Exception as exc:  # noqa: BLE001
                logger.debug("yfinance fast_info failed for %s: %s", sym, exc)

            # 若币安有盘口但 yfinance 没取到 last_price，用买卖中价兜底
            if last_price is None and bid_price is not None and ask_price is not None:
                last_price = round((bid_price + ask_price) / 2.0, 4)
            elif last_price is None:
                last_price = bid_price or ask_price

            change_pct: float | None = None
            if last_price is not None and prev_close and prev_close > 0:
                change_pct = round((last_price - prev_close) / prev_close * 100.0, 4)

            results.append({
                "symbol": sym,
                "last_price": last_price,
                "close": last_price,
                "prev_close": prev_close,
                "open": open_price,
                "high": high_price,
                "low": low_price,
                "volume": volume,
                "change_pct": change_pct,
                "bid_price": bid_price,
                "ask_price": ask_price,
                "bid_size": bid_size,
                "ask_size": ask_size,
                "timestamp": now_ms,
                "source": source,
            })

        return results

    def get_option_chain_quotes(
        self,
        underlying_symbol: str,
        expiration_date: str,
    ) -> dict[str, dict[str, Any]]:
        """使用 yfinance 拉取某到期日期权链的实时报价、IV、成交量与未平仓量 (按 OCC symbol 索引)。"""
        import yfinance as yf

        sym = _to_yf_symbol(underlying_symbol)
        quotes: dict[str, dict[str, Any]] = {}
        try:
            chain = yf.Ticker(sym).option_chain(expiration_date)
        except Exception as exc:  # noqa: BLE001
            logger.debug("yfinance option_chain failed for %s %s: %s", sym, expiration_date, exc)
            return quotes

        for side_df, ctype in ((chain.calls, "CALL"), (chain.puts, "PUT")):
            if side_df is None or side_df.empty:
                continue
            for _, row in side_df.iterrows():
                contract_sym = str(row.get("contractSymbol", "")).strip().upper()
                if not contract_sym:
                    continue
                quotes[contract_sym] = {
                    "contractType": ctype,
                    "strike": float(row["strike"]) if row.get("strike") is not None else None,
                    "lastPrice": float(row["lastPrice"]) if row.get("lastPrice") is not None else None,
                    "bid": float(row["bid"]) if row.get("bid") is not None else None,
                    "ask": float(row["ask"]) if row.get("ask") is not None else None,
                    "change": float(row["change"]) if row.get("change") is not None else None,
                    "percentChange": float(row["percentChange"]) if row.get("percentChange") is not None else None,
                    "volume": int(row["volume"]) if row.get("volume") is not None and row["volume"] == row["volume"] else 0,
                    "openInterest": int(row["openInterest"]) if row.get("openInterest") is not None and row["openInterest"] == row["openInterest"] else 0,
                    "impliedVolatility": round(float(row["impliedVolatility"]) * 100.0, 2)
                    if row.get("impliedVolatility") is not None and row["impliedVolatility"] == row["impliedVolatility"]
                    else None,
                    "inTheMoney": bool(row.get("inTheMoney", False)),
                }
        return quotes

    def get_sector_etf_quotes(self) -> list[dict[str, Any]]:
        """批量拉取美股 11 大 GICS 行业 SPDR ETF 实时涨跌幅，按涨跌幅降序排列。"""
        syms = [s["symbol"] for s in US_SECTOR_ETFS]
        meta = {s["symbol"]: s for s in US_SECTOR_ETFS}
        quotes = self.get_realtime(syms)
        rows = []
        for q in quotes:
            m = meta.get(q["symbol"], {})
            rows.append({
                "symbol": q["symbol"],
                "name": m.get("name", q["symbol"]),
                "en": m.get("en", ""),
                "last_price": q.get("last_price"),
                "change_pct": q.get("change_pct"),
                "volume": q.get("volume", 0.0),
            })
        rows.sort(key=lambda r: r["change_pct"] if r["change_pct"] is not None else -999.0, reverse=True)
        return rows

    def get_financials(self, symbol: str) -> dict[str, Any]:
        """通过 yfinance 获取美股核心估值指标与近 4 期利润表/资产负债表/现金流量表摘要。"""
        import yfinance as yf

        orig = normalize_us_symbol(symbol)
        ticker = yf.Ticker(_to_yf_symbol(orig))
        info = {}
        try:
            info = ticker.info or {}
        except Exception as exc:  # noqa: BLE001
            logger.debug("yfinance info failed for %s: %s", orig, exc)

        def _extract_stmt(df: Any, max_cols: int = 4) -> list[dict[str, Any]]:
            if df is None or getattr(df, "empty", True):
                return []
            cols = list(df.columns)[:max_cols]
            out = []
            for col in cols:
                period = col.strftime("%Y-%m-%d") if hasattr(col, "strftime") else str(col)[:10]
                row_data: dict[str, Any] = {"period": period}
                for idx_name, val in df[col].items():
                    if val is not None and val == val:
                        try:
                            row_data[str(idx_name)] = float(val)
                        except (TypeError, ValueError):
                            pass
                out.append(row_data)
            return out

        income = []
        balance = []
        cashflow = []
        try:
            income = _extract_stmt(ticker.quarterly_income_stmt)
        except Exception:  # noqa: BLE001
            pass
        try:
            balance = _extract_stmt(ticker.quarterly_balance_sheet)
        except Exception:  # noqa: BLE001
            pass
        try:
            cashflow = _extract_stmt(ticker.quarterly_cashflow)
        except Exception:  # noqa: BLE001
            pass

        return {
            "symbol": orig,
            "name": info.get("shortName") or info.get("longName") or orig,
            "sector": info.get("sector"),
            "industry": info.get("industry"),
            "currency": info.get("currency", "USD"),
            "metrics": {
                "marketCap": info.get("marketCap"),
                "trailingPE": info.get("trailingPE"),
                "forwardPE": info.get("forwardPE"),
                "priceToBook": info.get("priceToBook"),
                "returnOnEquity": info.get("returnOnEquity"),
                "grossMargins": info.get("grossMargins"),
                "operatingMargins": info.get("operatingMargins"),
                "profitMargins": info.get("profitMargins"),
                "revenueGrowth": info.get("revenueGrowth"),
                "earningsGrowth": info.get("earningsGrowth"),
                "dividendYield": info.get("dividendYield"),
                "fiftyTwoWeekHigh": info.get("fiftyTwoWeekHigh"),
                "fiftyTwoWeekLow": info.get("fiftyTwoWeekLow"),
            },
            "quarterly_income": income,
            "quarterly_balance_sheet": balance,
            "quarterly_cashflow": cashflow,
        }
