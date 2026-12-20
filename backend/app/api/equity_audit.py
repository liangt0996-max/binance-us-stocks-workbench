"""FastAPI router for the zero-intrusion Equity Audit bypass service (/api/equity-audit)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.config import settings
from app.services.equity_audit import (
    AdjCloseGuard,
    AutoStockSelector,
    EvidenceReceipt,
    EvidenceReceiptStore,
    OndoLiquidityChecker,
    ReceiptConflictError,
    ReceiptValidationError,
    SECMonitor,
    VetoGate,
)

router = APIRouter(prefix="/api/equity-audit", tags=["equity-audit"])


def _default_db_path() -> Path:
    data_dir = getattr(settings, "data_dir", None)
    base = Path(data_dir) if data_dir else Path(__file__).resolve().parents[2] / "data_cache"
    return base / "equity_audit" / "equity_audit.sqlite3"


def get_audit_components(db_path: Path | None = None) -> tuple[SECMonitor, EvidenceReceiptStore, VetoGate]:
    path = db_path or _default_db_path()
    sec = SECMonitor(db_path=path)
    receipts = EvidenceReceiptStore(db_path=path)
    gate = VetoGate(
        sec_monitor=sec,
        receipt_store=receipts,
        adjclose_guard=AdjCloseGuard(),
        liquidity_checker=OndoLiquidityChecker(),
    )
    return sec, receipts, gate


class VetoCheckRequest(BaseModel):
    tickers: list[str] = Field(..., min_length=1, max_length=200)
    as_of: str | None = None
    lookback_days: int = Field(default=14, ge=1, le=365)
    offline_only: bool = True
    check_ondo_liquidity: bool = False
    notional_usdt: float = Field(default=1000.0, gt=0)
    cik_overrides: dict[str, int] | None = None


class SECScanRequest(BaseModel):
    tickers: list[str] = Field(..., min_length=1, max_length=50)
    as_of: str | None = None
    lookback_days: int = Field(default=14, ge=1, le=365)
    offline_only: bool = False
    cik_overrides: dict[str, int] | None = None


class AdjCloseCheckRequest(BaseModel):
    ticker: str = Field(..., min_length=1)
    cached_adjclose: dict[str, float]
    incoming_adjclose: dict[str, float]
    rel_tol: float = Field(default=1e-6, gt=0)


class ReceiptCreateRequest(BaseModel):
    task_id: str
    ticker: str
    period: str
    field_or_event: str
    source_url: str
    published_at: str
    locator: str
    result: str
    artifact_path: str
    artifact_sha256: str
    as_of: str | None = None
    verify_file_hash: bool = True


@router.get("/health")
def equity_audit_health() -> dict[str, Any]:
    sec, receipts, _ = get_audit_components()
    return {
        "status": "ok",
        "sec": sec.stats(),
        "receipts_count": receipts.count(),
    }


@router.post("/veto-check")
def equity_audit_veto_check(req: VetoCheckRequest) -> dict[str, Any]:
    _, _, gate = get_audit_components()
    results = gate.evaluate_batch(
        req.tickers,
        as_of=req.as_of,
        lookback_days=req.lookback_days,
        offline_only=req.offline_only,
        check_ondo_liquidity=req.check_ondo_liquidity,
        notional_usdt=req.notional_usdt,
        cik_overrides=req.cik_overrides,
    )
    summary = {
        "PASS": sum(1 for r in results if r.decision.value == "PASS"),
        "DOWNGRADE": sum(1 for r in results if r.decision.value == "DOWNGRADE"),
        "PAUSE": sum(1 for r in results if r.decision.value == "PAUSE"),
    }
    return {
        "count": len(results),
        "summary": summary,
        "items": [r.to_dict() for r in results],
    }


@router.post("/sec/scan")
def equity_audit_sec_scan(req: SECScanRequest) -> dict[str, Any]:
    sec, _, _ = get_audit_components()
    overrides = {k.upper().strip(): int(v) for k, v in (req.cik_overrides or {}).items()}
    items = []
    for t in req.tickers:
        tu = t.upper().strip()
        try:
            items.append(
                sec.scan_ticker(
                    tu,
                    cik=overrides.get(tu),
                    as_of=req.as_of,
                    lookback_days=req.lookback_days,
                    offline_only=req.offline_only,
                )
            )
        except Exception as exc:
            items.append(
                {
                    "ticker": tu,
                    "cik": overrides.get(tu),
                    "status": "ERROR",
                    "severity": "YELLOW",
                    "alerts": [],
                    "error": str(exc),
                }
            )
    return {"count": len(items), "items": items}


@router.post("/adjclose/check")
def equity_audit_adjclose_check(req: AdjCloseCheckRequest) -> dict[str, Any]:
    guard = AdjCloseGuard(rel_tol=req.rel_tol)
    report = guard.check_overlap(
        ticker=req.ticker,
        cached_adjclose=req.cached_adjclose,
        incoming_adjclose=req.incoming_adjclose,
    )
    return report.to_dict()


@router.post("/receipts")
def equity_audit_register_receipt(req: ReceiptCreateRequest) -> dict[str, Any]:
    _, receipts, _ = get_audit_components()
    rec = EvidenceReceipt(
        task_id=req.task_id,
        ticker=req.ticker,
        period=req.period,
        field_or_event=req.field_or_event,
        source_url=req.source_url,
        published_at=req.published_at,
        locator=req.locator,
        result=req.result,
        artifact_path=req.artifact_path,
        artifact_sha256=req.artifact_sha256,
    )
    try:
        saved = receipts.register(
            rec,
            as_of=req.as_of,
            verify_file_hash=req.verify_file_hash,
        )
    except ReceiptConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ReceiptValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return saved.to_dict()


@router.get("/receipts")
def equity_audit_list_receipts(ticker: str | None = None, limit: int = 100) -> dict[str, Any]:
    _, receipts, _ = get_audit_components()
    rows = receipts.list_receipts(ticker=ticker, limit=min(max(limit, 1), 500))
    return {"count": len(rows), "items": [r.to_dict() for r in rows]}


class AutoSelectRequest(BaseModel):
    top_n: int = Field(default=8, ge=1, le=30)
    kind_filter: str = Field(default="ALL", pattern="^(ALL|股票|基金)$")
    cash_reserve_pct: float = Field(default=15.0, ge=0.0, le=90.0)
    max_single_weight_pct: float = Field(default=20.0, ge=2.0, le=50.0)
    min_price: float = Field(default=5.0, ge=0.0)
    run_sec_scan: bool = False
    check_ondo_liquidity: bool = False
    notional_usdt: float = Field(default=1000.0, gt=0)
    as_of_day: str | None = None


class AutoSelectSyncPaperRequest(AutoSelectRequest):
    reason: str = "aura_auto_select"


@router.post("/auto-select")
def equity_audit_auto_select(req: AutoSelectRequest) -> dict[str, Any]:
    _, _, gate = get_audit_components()
    selector = AutoStockSelector(veto_gate=gate)
    try:
        return selector.select_portfolio(
            top_n=req.top_n,
            kind_filter=req.kind_filter,
            cash_reserve_pct=req.cash_reserve_pct,
            max_single_weight_pct=req.max_single_weight_pct,
            min_price=req.min_price,
            run_sec_scan=req.run_sec_scan,
            check_ondo_liquidity=req.check_ondo_liquidity,
            notional_usdt=req.notional_usdt,
            as_of_day=req.as_of_day,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/auto-select/sync-paper")
def equity_audit_auto_select_sync_paper(req: AutoSelectSyncPaperRequest) -> dict[str, Any]:
    from app.binance_equity.tokenized_paper import rebalance_tokenized_paper

    _, _, gate = get_audit_components()
    selector = AutoStockSelector(veto_gate=gate)
    try:
        selection = selector.select_portfolio(
            top_n=req.top_n,
            kind_filter=req.kind_filter,
            cash_reserve_pct=req.cash_reserve_pct,
            max_single_weight_pct=req.max_single_weight_pct,
            min_price=req.min_price,
            run_sec_scan=req.run_sec_scan,
            check_ondo_liquidity=req.check_ondo_liquidity,
            notional_usdt=req.notional_usdt,
            as_of_day=req.as_of_day,
        )
        rebalance_result = rebalance_tokenized_paper(
            targets=selection["paper_targets"],
            reason=req.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "selection": selection,
        "rebalance": rebalance_result,
    }


@router.get("/klines")
def equity_audit_klines(
    symbol: str,
    market: str = "us",
    interval: str = "1h",
    limit: int = 240,
    before: int | None = None,
) -> dict[str, Any]:
    """Unified multi-timeframe OHLCV endpoint for Trend Workbench (crypto spot/perp, xstocks, US stocks) with `before` pagination."""
    import gzip
    import json
    import time as _time
    import urllib.parse
    import urllib.request

    sym = symbol.upper().strip()
    mkt = market.lower().strip()
    lim = min(max(int(limit), 30), 500)
    ua = "Mozilla/5.0 (compatible; BinanceUSStocksWorkbench/1.0)"
    bn_map = {
        "1m": "1m",
        "5m": "5m",
        "15m": "15m",
        "30m": "30m",
        "1h": "1h",
        "4h": "4h",
        "1d": "1d",
        "1w": "1w",
    }
    iv_sec_map = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800}

    # 1. Bybit xStocks spot tokens (e.g., NVDAXUSDT, TSLAXUSDT)
    if mkt == "xstock":
        bybit_map = {"1m": "1", "5m": "5", "15m": "15", "30m": "30", "1h": "60", "4h": "240", "1d": "D", "1w": "W"}
        bb_iv = bybit_map.get(interval, "60")
        pair = sym if sym.endswith("USDT") else f"{sym}XUSDT"
        qs = f"category=spot&symbol={urllib.parse.quote(pair)}&interval={bb_iv}&limit={lim}"
        if before is not None and before > 0:
            qs += f"&end={(int(before) - 1) * 1000}"
        url = f"https://api.bybit.com/v5/market/kline?{qs}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua})
            with urllib.request.urlopen(req, timeout=8) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            rows = (payload.get("result") or {}).get("list") or []
            if rows:
                now_s = int(_time.time())
                span = iv_sec_map.get(interval, 3600)
                bars = [
                    {
                        "time": int(int(r[0]) // 1000),
                        "open": float(r[1]),
                        "high": float(r[2]),
                        "low": float(r[3]),
                        "close": float(r[4]),
                        "volume": float(r[5]),
                        "closed": (int(int(r[0]) // 1000) + span) <= now_s,
                    }
                    for r in reversed(rows)
                ]
                return {
                    "symbol": pair,
                    "market": "xstock",
                    "interval": interval,
                    "source": "bybit_xstock",
                    "has_more": len(bars) >= min(lim, 30),
                    "bars": bars,
                }
        except Exception:
            pass
        # Fallback to underlying US equity ticker if Bybit xStock is unreachable in current region
        base_ticker = pair.replace("XUSDT", "").replace("USDT", "")
        mkt = "us"
        sym = base_ticker

    # 2. Binance USDⓈ-M Perpetuals (including equity perpetuals like NVDAUSDT, TSLAUSDT, BTCUSDT)
    if mkt == "perp":
        bn_iv = bn_map.get(interval, "1h")
        pair = sym if sym.endswith("USDT") else f"{sym}USDT"
        end_qs = f"&endTime={(int(before) - 1) * 1000}" if (before is not None and before > 0) else ""
        for url, src_name in (
            (f"https://fapi.binance.com/fapi/v1/klines?symbol={urllib.parse.quote(pair)}&interval={bn_iv}&limit={lim}{end_qs}", "binance_fapi"),
            (f"https://data-api.binance.vision/api/v3/klines?symbol={urllib.parse.quote(pair)}&interval={bn_iv}&limit={lim}{end_qs}", "binance_spot_fallback"),
        ):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": ua})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    raw = json.loads(resp.read().decode("utf-8"))
                if isinstance(raw, list) and raw:
                    now_ms = int(_time.time() * 1000)
                    bars = [
                        {
                            "time": int(row[0] // 1000),
                            "open": float(row[1]),
                            "high": float(row[2]),
                            "low": float(row[3]),
                            "close": float(row[4]),
                            "volume": float(row[5]),
                            "closed": int(row[6]) <= now_ms if len(row) > 6 else True,
                        }
                        for row in raw
                    ]
                    return {
                        "symbol": pair,
                        "market": "perp",
                        "interval": bn_iv,
                        "source": src_name,
                        "has_more": len(bars) >= min(lim, 30),
                        "bars": bars,
                    }
            except Exception:
                continue
        # Fallback for equity perp tickers when fapi is geo-blocked: map to underlying US stock
        base_ticker = pair[:-4] if pair.endswith("USDT") else pair
        mkt = "us"
        sym = base_ticker

    # 3. Crypto Spot
    if mkt == "crypto":
        bn_iv = bn_map.get(interval, "1h")
        pair = sym if sym.endswith("USDT") else f"{sym}USDT"
        end_qs = f"&endTime={(int(before) - 1) * 1000}" if (before is not None and before > 0) else ""
        for host in ("https://data-api.binance.vision", "https://api.binance.com"):
            url = f"{host}/api/v3/klines?symbol={urllib.parse.quote(pair)}&interval={bn_iv}&limit={lim}{end_qs}"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": ua})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    raw = json.loads(resp.read().decode("utf-8"))
                now_ms = int(_time.time() * 1000)
                bars = [
                    {
                        "time": int(row[0] // 1000),
                        "open": float(row[1]),
                        "high": float(row[2]),
                        "low": float(row[3]),
                        "close": float(row[4]),
                        "volume": float(row[5]),
                        "closed": int(row[6]) <= now_ms if len(row) > 6 else True,
                    }
                    for row in raw
                ]
                return {
                    "symbol": pair,
                    "market": "crypto",
                    "interval": bn_iv,
                    "source": "binance",
                    "has_more": len(bars) >= min(lim, 30),
                    "bars": bars,
                }
            except Exception:
                continue
        raise HTTPException(status_code=502, detail=f"无法获取加密货币 {pair} 的 K 线行情")

    # 4. US Equities / ETFs: Yahoo Finance Chart API (with period1/period2 pagination) -> baseline_prices.json.gz fallback
    yf_cfg = {
        "1m": ("1m", "2d", 2 * 86400),
        "5m": ("5m", "5d", 7 * 86400),
        "15m": ("15m", "1mo", 30 * 86400),
        "30m": ("30m", "1mo", 30 * 86400),
        "1h": ("60m", "3mo", 90 * 86400),
        "4h": ("60m", "6mo", 180 * 86400),
        "1d": ("1d", "1y", 365 * 86400),
        "1w": ("1wk", "5y", 5 * 365 * 86400),
    }
    yf_iv, yf_range, span_window = yf_cfg.get(interval, ("1d", "1y", 365 * 86400))
    yf_sym = sym.replace(".", "-")
    if before is not None and before > 0:
        p2 = int(before) - 1
        p1 = max(0, p2 - span_window)
        yf_url = (
            f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(yf_sym)}"
            f"?interval={yf_iv}&period1={p1}&period2={p2}&includePrePost=false"
        )
    else:
        yf_url = (
            f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(yf_sym)}"
            f"?interval={yf_iv}&range={yf_range}&includePrePost=false"
        )
    try:
        req = urllib.request.Request(yf_url, headers={"User-Agent": ua})
        with urllib.request.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        res = payload["chart"]["result"][0]
        ts_list = res.get("timestamp") or []
        q = res["indicators"]["quote"][0]
        opens = q.get("open") or []
        highs = q.get("high") or []
        lows = q.get("low") or []
        closes = q.get("close") or []
        vols = q.get("volume") or []
        now_s = int(_time.time())
        span = iv_sec_map.get(interval, 86400)
        bars = []
        for i, ts in enumerate(ts_list):
            o, h, l, c = opens[i], highs[i], lows[i], closes[i]
            if o is None or h is None or l is None or c is None:
                continue
            if before is not None and int(ts) >= int(before):
                continue
            bars.append(
                {
                    "time": int(ts),
                    "open": round(float(o), 4),
                    "high": round(float(h), 4),
                    "low": round(float(l), 4),
                    "close": round(float(c), 4),
                    "volume": float(vols[i] or 0.0),
                    "closed": (int(ts) + span) <= now_s,
                }
            )
        if interval == "4h" and bars:
            agg: list[dict[str, Any]] = []
            for idx_b in range(0, len(bars), 4):
                chunk = bars[idx_b : idx_b + 4]
                agg.append(
                    {
                        "time": chunk[0]["time"],
                        "open": chunk[0]["open"],
                        "high": max(x["high"] for x in chunk),
                        "low": min(x["low"] for x in chunk),
                        "close": chunk[-1]["close"],
                        "volume": sum(x["volume"] for x in chunk),
                        "closed": chunk[-1]["closed"],
                    }
                )
            bars = agg
        if bars:
            sliced = bars[-lim:]
            return {
                "symbol": sym,
                "market": "us",
                "interval": interval,
                "source": "yahoo",
                "has_more": len(bars) >= 20,
                "bars": sliced,
            }
    except Exception:
        pass

    # Fallback: local baseline_prices.json.gz (479 US equities daily close series)
    baseline_path = Path(__file__).resolve().parents[1] / "services" / "equity_audit" / "data" / "baseline_prices.json.gz"
    if baseline_path.exists():
        try:
            with gzip.open(baseline_path, "rt", encoding="utf-8") as fh:
                bdata = json.load(fh)
            dates = bdata.get("dates") or []
            closes_map = bdata.get("closes") or {}
            series = closes_map.get(sym)
            if series and dates:
                from datetime import datetime, timezone

                bars = []
                prev = None
                for d_str, val in zip(dates, series):
                    if val is None:
                        continue
                    ts = int(datetime.strptime(d_str, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
                    if before is not None and ts >= int(before):
                        prev = float(val)
                        continue
                    c = float(val)
                    o = prev if prev is not None else c
                    h = max(o, c) * 1.006
                    l = min(o, c) * 0.994
                    bars.append(
                        {
                            "time": ts,
                            "open": round(o, 4),
                            "high": round(h, 4),
                            "low": round(l, 4),
                            "close": round(c, 4),
                            "volume": 1_000_000.0,
                            "closed": True,
                        }
                    )
                    prev = c
                if bars:
                    return {
                        "symbol": sym,
                        "market": "us",
                        "interval": "1d",
                        "source": "baseline_cache",
                        "has_more": len(bars) > lim,
                        "bars": bars[-lim:],
                    }
        except Exception:
            pass

    raise HTTPException(status_code=502, detail=f"无法获取美股 {sym} 的 K 线数据")


@router.get("/live-price")
def equity_audit_live_price(symbol: str, market: str = "us") -> dict[str, Any]:
    """Lightweight live-price ticker decoupled from full K-line fetches."""
    import json
    import time as _time
    import urllib.parse
    import urllib.request

    sym = symbol.upper().strip()
    mkt = market.lower().strip()
    ua = "Mozilla/5.0 (compatible; BinanceUSStocksWorkbench/1.0)"
    now_s = int(_time.time())

    if mkt in ("crypto", "perp"):
        pair = sym if sym.endswith("USDT") else f"{sym}USDT"
        urls = (
            [
                (f"https://fapi.binance.com/fapi/v1/ticker/24hr?symbol={urllib.parse.quote(pair)}", "binance_fapi"),
                (f"https://data-api.binance.vision/api/v3/ticker/24hr?symbol={urllib.parse.quote(pair)}", "binance"),
            ]
            if mkt == "perp"
            else [
                (f"https://data-api.binance.vision/api/v3/ticker/24hr?symbol={urllib.parse.quote(pair)}", "binance"),
                (f"https://api.binance.com/api/v3/ticker/24hr?symbol={urllib.parse.quote(pair)}", "binance"),
            ]
        )
        for url, src_name in urls:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": ua})
                with urllib.request.urlopen(req, timeout=5) as resp:
                    d = json.loads(resp.read().decode("utf-8"))
                price = float(d.get("lastPrice") or d.get("price") or 0)
                if price > 0:
                    return {
                        "symbol": pair,
                        "market": mkt,
                        "price": price,
                        "change_pct": float(d.get("priceChangePercent") or 0.0),
                        "as_of": now_s,
                        "source": src_name,
                    }
            except Exception:
                continue

    if mkt == "xstock":
        pair = sym if sym.endswith("USDT") else f"{sym}XUSDT"
        try:
            url = f"https://api.bybit.com/v5/market/tickers?category=spot&symbol={urllib.parse.quote(pair)}"
            req = urllib.request.Request(url, headers={"User-Agent": ua})
            with urllib.request.urlopen(req, timeout=5) as resp:
                d = json.loads(resp.read().decode("utf-8"))
            rows = (d.get("result") or {}).get("list") or []
            if rows:
                r = rows[0]
                return {
                    "symbol": pair,
                    "market": "xstock",
                    "price": float(r["lastPrice"]),
                    "change_pct": float(r.get("price24hPcnt") or 0.0) * 100.0,
                    "as_of": now_s,
                    "source": "bybit_xstock",
                }
        except Exception:
            sym = pair.replace("XUSDT", "").replace("USDT", "")

    # US stock via Yahoo fast chart meta
    yf_sym = sym.replace(".", "-")
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(yf_sym)}?interval=1m&range=1d"
        req = urllib.request.Request(url, headers={"User-Agent": ua})
        with urllib.request.urlopen(req, timeout=5) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        meta = payload["chart"]["result"][0].get("meta") or {}
        price = float(meta.get("regularMarketPrice") or 0)
        prev = float(meta.get("chartPreviousClose") or meta.get("previousClose") or price or 1)
        if price > 0:
            return {
                "symbol": sym,
                "market": "us",
                "price": price,
                "change_pct": ((price - prev) / prev * 100.0) if prev else 0.0,
                "as_of": now_s,
                "source": "yahoo",
            }
    except Exception:
        pass

    raise HTTPException(status_code=502, detail=f"无法获取 {sym} 实时报价")


@router.get("/taker-flow")
def equity_audit_taker_flow(symbol: str, market: str = "crypto") -> dict[str, Any]:
    """
    60-second active taker buy/sell flow + 4-tier whale trade counts (10k/50k/250k/1M USDT)
    + separate near-price resting orderbook wall (±0.5%) for crypto spot/perp.
    """
    import json
    import time as _time
    import urllib.parse
    import urllib.request

    sym = symbol.upper().strip()
    mkt = market.lower().strip()
    pair = sym if sym.endswith("USDT") else f"{sym}USDT"
    ua = "Mozilla/5.0 (compatible; BinanceUSStocksWorkbench/1.0)"
    now_ms = int(_time.time() * 1000)
    cutoff_ms = now_ms - 60_000

    hosts = (
        [("https://fapi.binance.com/fapi/v1", "binance_fapi"), ("https://data-api.binance.vision/api/v3", "binance")]
        if mkt == "perp"
        else [("https://data-api.binance.vision/api/v3", "binance"), ("https://api.binance.com/api/v3", "binance")]
    )

    for base_url, src_name in hosts:
        try:
            t_url = f"{base_url}/aggTrades?symbol={urllib.parse.quote(pair)}&startTime={cutoff_ms}&limit=1000"
            req_t = urllib.request.Request(t_url, headers={"User-Agent": ua})
            with urllib.request.urlopen(req_t, timeout=6) as resp:
                trades = json.loads(resp.read().decode("utf-8"))
            if not isinstance(trades, list):
                continue

            buy_usdt = 0.0
            sell_usdt = 0.0
            buy_count = 0
            sell_count = 0
            tiers = {"t10k": 0, "t50k": 0, "t250k": 0, "t1m": 0}
            whales: list[dict[str, Any]] = []
            last_price = 0.0

            for tr in trades:
                ts_ms = int(tr.get("T") or 0)
                if ts_ms < cutoff_ms:
                    continue
                price = float(tr["p"])
                qty = float(tr["q"])
                notional = price * qty
                last_price = price
                # Binance aggTrades: m == True means buyer is maker -> taker is SELL
                is_sell = bool(tr.get("m"))
                if is_sell:
                    sell_usdt += notional
                    sell_count += 1
                else:
                    buy_usdt += notional
                    buy_count += 1
                if notional >= 1_000_000:
                    tiers["t1m"] += 1
                elif notional >= 250_000:
                    tiers["t250k"] += 1
                elif notional >= 50_000:
                    tiers["t50k"] += 1
                elif notional >= 10_000:
                    tiers["t10k"] += 1
                if notional >= 10_000:
                    whales.append(
                        {
                            "time": int(ts_ms // 1000),
                            "side": "sell" if is_sell else "buy",
                            "price": price,
                            "notional": round(notional, 2),
                        }
                    )

            # Separate resting orderbook wall within ±0.5% of mid price
            bid_wall = 0.0
            ask_wall = 0.0
            try:
                d_url = f"{base_url}/depth?symbol={urllib.parse.quote(pair)}&limit=20"
                req_d = urllib.request.Request(d_url, headers={"User-Agent": ua})
                with urllib.request.urlopen(req_d, timeout=5) as resp_d:
                    depth = json.loads(resp_d.read().decode("utf-8"))
                bids = depth.get("bids") or []
                asks = depth.get("asks") or []
                mid = (float(bids[0][0]) + float(asks[0][0])) / 2.0 if bids and asks else last_price
                lo_p = mid * 0.995
                hi_p = mid * 1.005
                for p_s, q_s in bids:
                    pf, qf = float(p_s), float(q_s)
                    if pf >= lo_p:
                        bid_wall += pf * qf
                for p_s, q_s in asks:
                    pf, qf = float(p_s), float(q_s)
                    if pf <= hi_p:
                        ask_wall += pf * qf
            except Exception:
                pass

            total = buy_usdt + sell_usdt
            buy_pct = (buy_usdt / total * 100.0) if total > 0 else 50.0
            whales.sort(key=lambda x: x["notional"], reverse=True)
            return {
                "symbol": pair,
                "market": mkt,
                "source": src_name,
                "window_sec": 60,
                "as_of": int(now_ms // 1000),
                "buy_usdt": round(buy_usdt, 2),
                "sell_usdt": round(sell_usdt, 2),
                "buy_pct": round(buy_pct, 1),
                "sell_pct": round(100.0 - buy_pct, 1),
                "trade_count": buy_count + sell_count,
                "tiers": tiers,
                "top_whales": whales[:5],
                "book_bid_wall_usdt": round(bid_wall, 2),
                "book_ask_wall_usdt": round(ask_wall, 2),
            }
        except Exception:
            continue

    raise HTTPException(status_code=502, detail=f"无法获取 {pair} 近 60 秒主动成交数据")
