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

            # Separate resting orderbook wall within ±0.5% of mid price + P2 Stoikov Microprice
            bid_wall = 0.0
            ask_wall = 0.0
            mid_price = last_price
            spread_bps = 0.0
            microprice = last_price
            microprice_bias_bps = 0.0
            try:
                d_url = f"{base_url}/depth?symbol={urllib.parse.quote(pair)}&limit=20"
                req_d = urllib.request.Request(d_url, headers={"User-Agent": ua})
                with urllib.request.urlopen(req_d, timeout=5) as resp_d:
                    depth = json.loads(resp_d.read().decode("utf-8"))
                bids = depth.get("bids") or []
                asks = depth.get("asks") or []
                if bids and asks:
                    b0_px, b0_sz = float(bids[0][0]), float(bids[0][1])
                    a0_px, a0_sz = float(asks[0][0]), float(asks[0][1])
                    mid_price = (b0_px + a0_px) / 2.0
                    if mid_price > 0:
                        spread_bps = ((a0_px - b0_px) / mid_price) * 1e4
                    sz_sum = b0_sz + a0_sz
                    if sz_sum > 0:
                        microprice = (b0_px * a0_sz + a0_px * b0_sz) / sz_sum
                        if mid_price > 0:
                            microprice_bias_bps = ((microprice - mid_price) / mid_price) * 1e4
                lo_p = mid_price * 0.995
                hi_p = mid_price * 1.005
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
                "mid_price": round(mid_price, 6),
                "spread_bps": round(spread_bps, 2),
                "microprice": round(microprice, 6),
                "microprice_bias_bps": round(microprice_bias_bps, 2),
                "spread_guard_ok": spread_bps <= 25.0,
            }
        except Exception:
            continue

    raise HTTPException(status_code=502, detail=f"无法获取 {pair} 近 60 秒主动成交数据")


# ==============================================================================
# P0: Hard Pre-Trade Risk Gate, 4 Kill Switches & Trade Autopsy (MAE/MFE)
# P1: Append-Only Trial Log, Dynamic Luck Bar & Champion vs Challenger Gate
# ==============================================================================

from pydantic import BaseModel, Field
from app.config import settings as _app_settings
from app.services.risk_gate import (
    evaluate_kill_switches,
    evaluate_pre_trade,
    evaluate_trade_autopsy,
)
from app.services.auto_trader import (
    build_state_summary,
    load_playbook,
    reset_paper_state,
    run_auto_paper_tick,
    save_playbook,
)
from app.services.night_research import (
    get_ai_provider_status,
    load_last_research,
    read_lessons_tail,
    run_night_research_cycle,
)
from app.services.trial_governance import (
    append_trial,
    count_trials,
    effective_luck_bar,
    evaluate_promotion_gate,
    list_trials,
    run_honest_backtest,
    run_honest_backtest_split,
)


class RiskGateCheckRequest(BaseModel):
    equity: float = Field(..., gt=0)
    peak: float = Field(..., gt=0)
    entry: float = Field(..., gt=0)
    stop: float = Field(..., gt=0)
    spread_bps: float = Field(default=2.0, ge=0)
    data_age_ms: float = Field(default=0.0, ge=0)
    risk_per_trade: float = Field(default=0.005, gt=0, le=0.05)
    max_spread_bps: float = Field(default=25.0, gt=0)
    max_data_age_ms: float = Field(default=5000.0, gt=0)
    day_pnl_pct: float = Field(default=0.0)
    silent_minutes: float = Field(default=0.0, ge=0)
    order_size: float = Field(default=0.0, ge=0)
    normal_size: float = Field(default=0.0, ge=0)
    promotions_this_week: int = Field(default=0, ge=0)


class TradeAutopsyRequest(BaseModel):
    side: str = "long"
    expected_fill: float = Field(..., gt=0)
    actual_fill: float = Field(..., gt=0)
    stop_loss: float = Field(..., gt=0)
    exit_price: float = Field(..., gt=0)
    worst_price: float = Field(..., gt=0)
    best_price: float = Field(..., gt=0)
    costs: float = Field(default=0.0, ge=0)


class PromotionGateRequest(BaseModel):
    symbol: str = "NVDA"
    market: str = "us"
    interval: str = "1d"
    champion_rule: str = "trend50"
    challenger_rule: str = "trend50_vol_filter"
    exam_split_ratio: float = Field(default=0.35, ge=0.15, le=0.6)
    fee_bps: float = Field(default=10.0, ge=0.0, le=100.0)
    area: str = "entries"
    notes: str = ""


@router.post("/risk-gate/check")
def equity_audit_risk_gate_check(req: RiskGateCheckRequest) -> dict[str, Any]:
    pre = evaluate_pre_trade(
        equity=req.equity,
        peak=req.peak,
        entry=req.entry,
        stop=req.stop,
        spread_bps=req.spread_bps,
        data_age_ms=req.data_age_ms,
        limits={
            "risk_per_trade": req.risk_per_trade,
            "max_spread_bps": req.max_spread_bps,
            "max_data_age_ms": req.max_data_age_ms,
        },
    )
    switches = evaluate_kill_switches(
        day_pnl_pct=req.day_pnl_pct,
        silent_minutes=req.silent_minutes,
        order_size=req.order_size if req.order_size > 0 else pre.recommended_notional,
        normal_size=req.normal_size,
        promotions_this_week=req.promotions_this_week,
    )
    tripped = [s for s in switches if s["tripped"]]
    overall_allowed = bool(pre.allowed and len(tripped) == 0)
    return {
        "overall_allowed": overall_allowed,
        "pre_trade": pre.to_dict(),
        "kill_switches": switches,
        "tripped_count": len(tripped),
    }


@router.post("/risk-gate/autopsy")
def equity_audit_trade_autopsy(req: TradeAutopsyRequest) -> dict[str, Any]:
    return evaluate_trade_autopsy(
        side=req.side,
        expected_fill=req.expected_fill,
        actual_fill=req.actual_fill,
        stop_loss=req.stop_loss,
        exit_price=req.exit_price,
        worst_price=req.worst_price,
        best_price=req.best_price,
        costs=req.costs,
    )


@router.get("/governance/trials")
def equity_audit_list_trials() -> dict[str, Any]:
    data_dir = Path(_app_settings.data_dir)
    rows = list_trials(data_dir)
    n = len(rows)
    return {
        "total_trials": n,
        "current_luck_bar": effective_luck_bar(max(n, 1), floor=3.0),
        "trials": list(reversed(rows[-50:])),
    }


@router.post("/governance/promote")
def equity_audit_promote_challenger(req: PromotionGateRequest) -> dict[str, Any]:
    """Run Practice/Exam split Champion vs Challenger 3-gate promotion check and append to trials.csv."""
    from datetime import datetime, timezone

    data_dir = Path(_app_settings.data_dir)
    k_res = equity_audit_klines(
        symbol=req.symbol,
        market=req.market,
        interval=req.interval,
        limit=360,
    )
    bars = k_res.get("bars") or []
    if len(bars) < 80:
        raise HTTPException(status_code=400, detail=f"可用 K 线不足（仅 {len(bars)} 根，至少需要 80 根切分训练/考试期）")

    split_idx = max(55, int(len(bars) * (1.0 - req.exam_split_ratio)))
    practice_bars = bars[:split_idx]
    exam_bars = bars[split_idx:]
    exam_cutoff_str = datetime.fromtimestamp(int(exam_bars[0]["time"]), tz=timezone.utc).strftime("%Y-%m-%d")

    try:
        _, _, exam_champ, _ = run_honest_backtest_split(bars, req.champion_rule, split_idx, fee_bps=req.fee_bps)
        prac_chall, prac_trades, exam_chall, exam_trades = run_honest_backtest_split(
            bars, req.challenger_rule, split_idx, fee_bps=req.fee_bps
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Append-only trial count increments BEFORE evaluating luck_bar (honest multiple-testing penalty)
    next_trial_n = count_trials(data_dir) + 1
    gate_res = evaluate_promotion_gate(
        champion_returns=exam_champ,
        challenger_returns=exam_chall,
        total_trials=next_trial_n,
        challenger_trades=exam_trades,
    )

    from app.services.trial_governance import calc_tstat

    practice_t = round(calc_tstat(prac_chall), 2)
    logged_row = append_trial(
        data_dir,
        symbol=req.symbol.upper(),
        interval=req.interval,
        idea=f"{req.challenger_rule} vs {req.champion_rule}",
        area=req.area,
        by="workbench",
        verdict=gate_res["verdict"],
        t_stat=gate_res["t_challenger"],
        bar=gate_res["luck_bar"],
        trades=exam_trades,
        exam_cutoff=exam_cutoff_str,
        notes=req.notes or f"practice_t={practice_t}, gain_t={gate_res['t_gain_vs_champion']}",
    )

    return {
        "symbol": req.symbol.upper(),
        "market": req.market,
        "interval": req.interval,
        "champion_rule": req.champion_rule,
        "challenger_rule": req.challenger_rule,
        "practice_bars": len(practice_bars),
        "exam_bars": len(exam_bars),
        "exam_cutoff": exam_cutoff_str,
        "practice_t_challenger": practice_t,
        "practice_trades": prac_trades,
        "gate": gate_res,
        "logged_trial": logged_row,
    }


# ── Mode A: Pure-Code Auto Paper Loop + Muse AI Night Research ─────────────────

import asyncio

_AUTO_TRADE_TASK: asyncio.Task | None = None


class PlaybookPatchRequest(BaseModel):
    enabled: bool | None = None
    symbol: str | None = None
    market: str | None = None
    interval: str | None = None
    champion_rule: str | None = None
    stop_atr_mult: float | None = Field(default=None, ge=0.8, le=6.0)
    fee_bps: float | None = Field(default=None, ge=0.0, le=100.0)
    poll_interval_sec: int | None = Field(default=None, ge=30, le=3600)


class NightResearchRunRequest(BaseModel):
    exam_split_ratio: float = Field(default=0.35, ge=0.15, le=0.6)


def _execute_one_auto_tick_sync() -> dict[str, Any]:
    data_dir = Path(_app_settings.data_dir)
    pb = load_playbook(data_dir)
    k_res = equity_audit_klines(
        symbol=pb["symbol"],
        market=pb["market"],
        interval=pb["interval"],
        limit=260,
    )
    bars = k_res.get("bars") or []
    spread_bps = 2.0
    if pb["market"] in ("crypto", "equity-perp"):
        try:
            tf = equity_audit_taker_flow(symbol=pb["symbol"], market=pb["market"])
            if isinstance(tf.get("spread_bps"), (int, float)):
                spread_bps = float(tf["spread_bps"])
        except Exception:
            spread_bps = 2.5
    return run_auto_paper_tick(data_dir, bars, spread_bps=spread_bps, data_age_ms=200.0)


async def _auto_trade_bg_loop() -> None:
    while True:
        data_dir = Path(_app_settings.data_dir)
        pb = load_playbook(data_dir)
        if not pb.get("enabled"):
            return
        try:
            await asyncio.to_thread(_execute_one_auto_tick_sync)
        except Exception:
            pass
        await asyncio.sleep(max(30, int(pb.get("poll_interval_sec") or 300)))


def _sync_bg_loop(enabled: bool) -> None:
    global _AUTO_TRADE_TASK
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    if enabled:
        if _AUTO_TRADE_TASK is None or _AUTO_TRADE_TASK.done():
            _AUTO_TRADE_TASK = loop.create_task(_auto_trade_bg_loop())
    else:
        if _AUTO_TRADE_TASK is not None and not _AUTO_TRADE_TASK.done():
            _AUTO_TRADE_TASK.cancel()
        _AUTO_TRADE_TASK = None


@router.get("/auto-trade/status")
def equity_audit_auto_trade_status() -> dict[str, Any]:
    data_dir = Path(_app_settings.data_dir)
    return {
        "playbook": load_playbook(data_dir),
        "state": build_state_summary(data_dir),
        "last_research": load_last_research(data_dir),
        "lessons": read_lessons_tail(data_dir, max_lines=20),
        "ai_provider": get_ai_provider_status(),
    }


@router.post("/auto-trade/playbook")
async def equity_audit_update_playbook(req: PlaybookPatchRequest) -> dict[str, Any]:
    data_dir = Path(_app_settings.data_dir)
    patch = {k: v for k, v in req.model_dump().items() if v is not None}
    try:
        pb = save_playbook(data_dir, patch)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _sync_bg_loop(bool(pb.get("enabled")))
    return {
        "playbook": pb,
        "state": build_state_summary(data_dir),
    }


@router.post("/auto-trade/tick")
def equity_audit_auto_trade_tick() -> dict[str, Any]:
    try:
        return _execute_one_auto_tick_sync()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/auto-trade/reset")
def equity_audit_auto_trade_reset() -> dict[str, Any]:
    data_dir = Path(_app_settings.data_dir)
    reset_paper_state(data_dir)
    return {
        "playbook": load_playbook(data_dir),
        "state": build_state_summary(data_dir),
    }


@router.get("/jobs/{job_id}")
def equity_audit_get_job(job_id: str) -> dict[str, Any]:
    from app.services.job_runner import get_job
    rec = get_job(job_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="任务不存在或已过期")
    return rec


@router.post("/research/night-run")
async def equity_audit_night_research_run(req: NightResearchRunRequest, async_mode: bool = True) -> dict[str, Any]:
    from app.services.job_runner import start_job

    async def _do_night() -> dict[str, Any]:
        data_dir = Path(_app_settings.data_dir)
        pb = load_playbook(data_dir)
        k_res = await asyncio.to_thread(
            equity_audit_klines,
            pb["symbol"],
            pb["market"],
            pb["interval"],
            360,
        )
        bars = k_res.get("bars") or []
        report = await run_night_research_cycle(
            data_dir,
            bars,
            exam_split_ratio=req.exam_split_ratio,
        )
        return {
            "report": report,
            "playbook": load_playbook(data_dir),
            "lessons": read_lessons_tail(data_dir, max_lines=20),
        }

    if async_mode:
        return start_job("night_research", _do_night, stage="Muse AI 夜间研发运行中...")
    try:
        return await _do_night()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ---------------------------------------------------------------------------
# Phase 1: AI Strategy Studio (5-role Idea -> Sandboxed Code -> B/S -> Coach)
# ---------------------------------------------------------------------------
from app.services.strategy_studio import (
    activate_strategy as studio_activate_strategy,
    delete_strategy as studio_delete_strategy,
    evaluate_saved_strategy_markers as studio_eval_markers,
    generate_and_evaluate_strategy as studio_generate_strategy,
    get_studio_state as studio_get_state,
    run_daily_coach_review as studio_daily_review,
)


class StudioGenerateRequest(BaseModel):
    idea: str = Field(..., min_length=4, max_length=4000)
    symbol: str = Field(default="BTCUSDT", min_length=1, max_length=24)
    market: str = Field(default="crypto", min_length=1, max_length=16)
    interval: str = Field(default="1h", min_length=1, max_length=10)
    limit: int = Field(default=320, ge=80, le=800)
    fee_bps: float = Field(default=10.0, ge=0.0, le=100.0)


class StudioActivateRequest(BaseModel):
    strategy_id: str | None = None


class StudioDeleteRequest(BaseModel):
    strategy_id: str


class StudioSignalsRequest(BaseModel):
    strategy_id: str
    symbol: str
    market: str = "crypto"
    interval: str = "1h"
    limit: int = Field(default=320, ge=80, le=800)


@router.get("/studio/state")
def equity_audit_studio_state() -> dict[str, Any]:
    return studio_get_state(Path(_app_settings.data_dir))


@router.get("/studio/lsr-preview")
async def equity_audit_studio_lsr_preview(
    symbol: str = "BTCUSDT",
    market: str = "crypto",
    interval: str = "1h",
    limit: int = 120,
) -> dict[str, Any]:
    from app.services.binance_lsr import fetch_top_lsr_series

    data = await asyncio.to_thread(
        fetch_top_lsr_series,
        Path(_app_settings.data_dir),
        symbol.upper(),
        interval,
        market=market.lower(),
        limit=max(30, min(500, limit)),
    )
    return {k: v for k, v in data.items() if k != "points"}


import uuid as _studio_uuid

_STUDIO_JOBS: dict[str, dict[str, Any]] = {}


async def _run_studio_generate_job(job_id: str, req: StudioGenerateRequest) -> None:
    try:
        _STUDIO_JOBS[job_id]["stage"] = f"正在拉取 {req.symbol.upper()} ({req.interval}) K 线数据..."
        k_res = await asyncio.to_thread(
            equity_audit_klines,
            req.symbol.upper(),
            req.market.lower(),
            req.interval,
            req.limit,
        )
        bars = k_res.get("bars") or []
        _STUDIO_JOBS[job_id]["stage"] = "Scout / Quant / Skeptic 正在协作生成沙箱代码与回测..."
        result = await studio_generate_strategy(
            Path(_app_settings.data_dir),
            idea=req.idea,
            symbol=req.symbol.upper(),
            market=req.market.lower(),
            interval=req.interval,
            bars=bars,
            fee_bps=req.fee_bps,
        )
        _STUDIO_JOBS[job_id] = {
            "job_id": job_id,
            "status": "done",
            "stage": "完成",
            "result": result,
            "error": None,
        }
    except Exception as exc:
        _STUDIO_JOBS[job_id] = {
            "job_id": job_id,
            "status": "error",
            "stage": "失败",
            "result": None,
            "error": str(exc),
        }


@router.post("/studio/generate")
async def equity_audit_studio_generate(req: StudioGenerateRequest) -> dict[str, Any]:
    job_id = _studio_uuid.uuid4().hex[:10]
    _STUDIO_JOBS[job_id] = {
        "job_id": job_id,
        "status": "running",
        "stage": "任务已提交，准备拉取行情...",
        "result": None,
        "error": None,
    }
    # Keep job dict bounded
    if len(_STUDIO_JOBS) > 40:
        for old_key in list(_STUDIO_JOBS.keys())[:-20]:
            _STUDIO_JOBS.pop(old_key, None)
    asyncio.create_task(_run_studio_generate_job(job_id, req))
    return {"job_id": job_id, "status": "running", "stage": _STUDIO_JOBS[job_id]["stage"]}


@router.get("/studio/job/{job_id}")
def equity_audit_studio_job(job_id: str) -> dict[str, Any]:
    job = _STUDIO_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在或已过期")
    return job


@router.post("/studio/activate")
def equity_audit_studio_activate(req: StudioActivateRequest) -> dict[str, Any]:
    try:
        return studio_activate_strategy(Path(_app_settings.data_dir), req.strategy_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/studio/delete")
def equity_audit_studio_delete(req: StudioDeleteRequest) -> dict[str, Any]:
    return studio_delete_strategy(Path(_app_settings.data_dir), req.strategy_id)


@router.post("/studio/signals")
async def equity_audit_studio_signals(req: StudioSignalsRequest) -> dict[str, Any]:
    k_res = await asyncio.to_thread(
        equity_audit_klines,
        req.symbol.upper(),
        req.market.lower(),
        req.interval,
        req.limit,
    )
    bars = k_res.get("bars") or []
    try:
        return studio_eval_markers(
            Path(_app_settings.data_dir),
            req.strategy_id,
            bars,
            symbol=req.symbol.upper(),
            market=req.market.lower(),
            interval=req.interval,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/studio/daily-review")
async def equity_audit_studio_daily_review(async_mode: bool = True) -> dict[str, Any]:
    from app.services.job_runner import start_job

    async def _do_review() -> dict[str, Any]:
        return await studio_daily_review(Path(_app_settings.data_dir))

    if async_mode:
        return start_job("studio_review", _do_review, stage="AI Coach 每日复盘生成中...")
    return await _do_review()


# ==============================================================================
# Event State Machine (Phase 1 + Phase 2): POLICY Envelope, Cross-Market Session,
# Equation News + Official Jin10 MCP, Dual-Layer Token Bucket & Async Job Polling
# ==============================================================================
from app.services.event_engine import (
    compute_bar_structure as event_compute_bar_structure,
    get_public_event_state as event_get_public_state,
    ingest_manual_headline as event_ingest_manual_headline,
    reset_event_state as event_reset_state,
    run_event_cycle as event_run_cycle,
    save_event_config as event_save_config,
)

_EVENT_JOBS: dict[str, dict[str, Any]] = {}


class EventConfigRequest(BaseModel):
    channels: str | None = None
    max_daily_calls: int | None = Field(default=None, ge=1, le=200)
    enabled: bool | None = None
    auto_patrol_enabled: bool | None = None
    patrol_interval_min: int | None = Field(default=None, ge=15, le=720)
    daily_review_enabled: bool | None = None
    daily_review_hour_bjt: int | None = Field(default=None, ge=0, le=23)
    jin10_api_key: str | None = None


class EventRunRequest(BaseModel):
    symbol: str = Field(default="BTCUSDT", min_length=1, max_length=24)
    market: str = Field(default="crypto", min_length=1, max_length=16)
    interval: str = Field(default="1h", min_length=1, max_length=10)
    limit: int = Field(default=120, ge=30, le=300)
    force: bool = True


class EventIngestRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=240)
    symbol: str = Field(default="", max_length=24)
    channel: str = Field(default="manual", max_length=32)


def _safe_fetch_bars_for_event(symbol: str, market: str, interval: str, limit: int = 120) -> list[dict[str, Any]]:
    try:
        k_res = equity_audit_klines(symbol.upper(), market.lower(), interval, limit)
        bars = k_res.get("bars") or []
        return bars if isinstance(bars, list) else []
    except Exception:
        return []


@router.get("/events/state")
async def equity_audit_events_state(
    symbol: str = "BTCUSDT",
    market: str = "crypto",
    interval: str = "1h",
) -> dict[str, Any]:
    sym = symbol.upper().strip()
    mkt = market.lower().strip()
    bars = await asyncio.to_thread(_safe_fetch_bars_for_event, sym, mkt, interval, 120)
    structure = event_compute_bar_structure(bars, symbol=sym, market=mkt) if len(bars) >= 20 else None
    return event_get_public_state(
        Path(_app_settings.data_dir),
        symbol=sym,
        market=mkt,
        structure=structure,
    )


@router.post("/events/config")
def equity_audit_events_config(req: EventConfigRequest) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    if req.channels is not None:
        patch["channels"] = req.channels
    if req.max_daily_calls is not None:
        patch["max_daily_calls"] = req.max_daily_calls
    if req.enabled is not None:
        patch["enabled"] = req.enabled
    if req.auto_patrol_enabled is not None:
        patch["auto_patrol_enabled"] = req.auto_patrol_enabled
    if req.patrol_interval_min is not None:
        patch["patrol_interval_min"] = req.patrol_interval_min
    if req.daily_review_enabled is not None:
        patch["daily_review_enabled"] = req.daily_review_enabled
    if req.daily_review_hour_bjt is not None:
        patch["daily_review_hour_bjt"] = req.daily_review_hour_bjt
    if req.jin10_api_key is not None and req.jin10_api_key != "__KEEP__":
        patch["jin10_api_key"] = req.jin10_api_key
    return event_save_config(Path(_app_settings.data_dir), patch)


async def _execute_event_job(job_id: str, req: EventRunRequest) -> None:
    sym = req.symbol.upper().strip()
    mkt = req.market.lower().strip()
    try:
        _EVENT_JOBS[job_id]["stage"] = f"正在拉取 {sym} ({req.interval}) K 线坐标..."
        bars = await asyncio.to_thread(_safe_fetch_bars_for_event, sym, mkt, req.interval, req.limit)
        _EVENT_JOBS[job_id]["stage"] = "正在抓取方程式新闻 / 金十 MCP 并执行实体过滤与 AI 研判..."
        result = await event_run_cycle(
            Path(_app_settings.data_dir),
            symbol=sym,
            market=mkt,
            interval=req.interval,
            bars=bars,
            force=req.force,
        )
        _EVENT_JOBS[job_id] = {
            "job_id": job_id,
            "status": "done",
            "stage": "完成",
            "result": result,
            "error": None,
        }
    except Exception as exc:
        _EVENT_JOBS[job_id] = {
            "job_id": job_id,
            "status": "error",
            "stage": "失败",
            "result": None,
            "error": str(exc),
        }


@router.post("/events/run")
async def equity_audit_events_run(req: EventRunRequest) -> dict[str, Any]:
    job_id = _studio_uuid.uuid4().hex[:10]
    _EVENT_JOBS[job_id] = {
        "job_id": job_id,
        "status": "running",
        "stage": "任务已提交，准备拉取行情与情报...",
        "result": None,
        "error": None,
    }
    if len(_EVENT_JOBS) > 40:
        for old_key in list(_EVENT_JOBS.keys())[:-20]:
            _EVENT_JOBS.pop(old_key, None)
    asyncio.create_task(_execute_event_job(job_id, req))
    return {"job_id": job_id, "status": "running", "stage": _EVENT_JOBS[job_id]["stage"]}


@router.get("/events/job/{job_id}")
def equity_audit_events_job(job_id: str) -> dict[str, Any]:
    job = _EVENT_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在或已过期")
    return job


@router.post("/events/ingest")
def equity_audit_events_ingest(req: EventIngestRequest) -> dict[str, Any]:
    return event_ingest_manual_headline(
        Path(_app_settings.data_dir),
        title=req.title,
        symbol=req.symbol,
        channel=req.channel,
    )


@router.post("/events/reset")
def equity_audit_events_reset() -> dict[str, Any]:
    event_reset_state(Path(_app_settings.data_dir))
    return {"status": "ok"}


class EventApplyPaperRequest(BaseModel):
    plan_id: str | None = None
    symbol: str | None = None
    equity_usd: float = Field(default=100000.0, gt=0)


class EventTickRequest(BaseModel):
    force_patrol: bool = False
    force_review: bool = False


@router.post("/events/apply-paper")
def equity_audit_events_apply_paper(req: EventApplyPaperRequest) -> dict[str, Any]:
    """Validate an armed wave plan through P0 hard risk gate and log it to paper state."""
    import time as _time
    from app.services.event_engine import load_event_state, save_event_state
    from app.services.auto_trader import load_paper_state, _state_path as _paper_state_path, _atomic_write_json as _paper_write

    data_dir = Path(_app_settings.data_dir)
    ev_state = load_event_state(data_dir)
    plans = ev_state.get("plans", {})
    target = None
    if req.plan_id:
        for p in plans.values():
            if p.get("id") == req.plan_id:
                target = p
                break
    if not target and req.symbol:
        target = plans.get(req.symbol.upper().strip())
    if not target:
        raise HTTPException(status_code=404, detail="未找到对应的已装配波段计划")

    zone = target.get("entry_zone") or [0.0, 0.0]
    mid_entry = (float(zone[0]) + float(zone[1])) / 2.0
    stop_px = float(target.get("stop_price") or 0.0)
    tp_px = float(target.get("take_profit_price") or 0.0)
    sym = str(target.get("symbol") or "").upper()
    side = str(target.get("side") or "long")

    # P0 hard risk gate check + plan_id idempotency guard
    paper = load_paper_state(data_dir)
    plan_id = str(target.get("id") or "")
    existing_orders = list(paper.get("orders") or [])
    if target.get("status") == "paper_submitted" or (
        plan_id and any(str(o.get("plan_id") or "") == plan_id for o in existing_orders)
    ):
        return {"ok": True, "allowed": True, "duplicate": True, "plan": target}

    from app.services.event_engine import POLICY as _EV_POLICY
    from app.services.risk_gate import evaluate_kill_switches

    # Enforce side/stop/tp directional ordering before side-blind pre-trade math
    if side == "long" and not (stop_px > 0 and stop_px < mid_entry and (tp_px <= 0 or tp_px > mid_entry)):
        reason_txt = f"多单价位方向错误: entry={mid_entry:.4f}, stop={stop_px:.4f}, tp={tp_px:.4f}"
        ev_state.setdefault("audit", []).append({
            "ts": _time.time(), "type": "paper_blocked", "action": "P0 风控拦截模拟单", "symbol": sym, "detail": reason_txt,
        })
        save_event_state(data_dir, ev_state)
        return {"ok": False, "allowed": False, "gate": {"allowed": False, "reason": reason_txt}, "plan": target}
    if side == "short" and not (stop_px > mid_entry and (tp_px <= 0 or tp_px < mid_entry)):
        reason_txt = f"空单价位方向错误: entry={mid_entry:.4f}, stop={stop_px:.4f}, tp={tp_px:.4f}"
        ev_state.setdefault("audit", []).append({
            "ts": _time.time(), "type": "paper_blocked", "action": "P0 风控拦截模拟单", "symbol": sym, "detail": reason_txt,
        })
        save_event_state(data_dir, ev_state)
        return {"ok": False, "allowed": False, "gate": {"allowed": False, "reason": reason_txt}, "plan": target}

    cur_positions = list(paper.get("positions") or [])
    max_pos = int(_EV_POLICY.get("max_positions", 5))
    if len(cur_positions) >= max_pos:
        reason_txt = f"MaxPositions: 当前模拟盘持仓 {len(cur_positions)} 已达上限 {max_pos}"
        ev_state.setdefault("audit", []).append({
            "ts": _time.time(), "type": "paper_blocked", "action": "P0 风控拦截模拟单", "symbol": sym, "detail": reason_txt,
        })
        save_event_state(data_dir, ev_state)
        return {"ok": False, "allowed": False, "gate": {"allowed": False, "reason": reason_txt}, "plan": target}

    daily_pnl_pct = float(paper.get("daily_pnl_pct") or 0.0)
    tripped = [sw["label"] for sw in evaluate_kill_switches(day_pnl_pct=daily_pnl_pct) if sw.get("tripped")]
    if tripped:
        reason_txt = f"KillSwitch: {'; '.join(tripped)}"
        ev_state.setdefault("audit", []).append({
            "ts": _time.time(), "type": "paper_blocked", "action": "P0 风控拦截模拟单", "symbol": sym, "detail": reason_txt,
        })
        save_event_state(data_dir, ev_state)
        return {"ok": False, "allowed": False, "gate": {"allowed": False, "reason": reason_txt}, "plan": target}

    cur_equity = float(paper.get("equity") or req.equity_usd)
    peak_eq = float(paper.get("peak_equity") or cur_equity)

    gate = evaluate_pre_trade(
        equity=cur_equity,
        peak=peak_eq,
        entry=mid_entry,
        stop=stop_px,
        spread_bps=0.0,
        data_age_ms=0.0,
    )
    gate_dict = gate.to_dict() if hasattr(gate, "to_dict") else dict(gate)
    if not gate.allowed:
        reason_txt = str(gate.reason or "未通过 P0 风控")
        ev_state.setdefault("audit", []).append({
            "ts": _time.time(),
            "type": "paper_blocked",
            "action": "P0 风控拦截模拟单",
            "symbol": sym,
            "detail": reason_txt,
        })
        save_event_state(data_dir, ev_state)
        return {"ok": False, "allowed": False, "gate": gate_dict, "plan": target}

    # Record paper position atomically into unified auto_trader ledger (monitored & settled by run_auto_paper_tick)
    from app.services.auto_trader import open_event_paper_position
    from app.services.event_engine import append_audit

    now_ts = _time.time()
    qty = float(gate.recommended_units or 0.0)
    paper_entry, is_dup = open_event_paper_position(
        data_dir,
        plan_id=str(target.get("id") or ""),
        symbol=sym,
        side=side,
        entry_price=mid_entry,
        stop_loss=stop_px,
        take_profit=tp_px,
        units=qty,
        note=str(target.get("reason") or ""),
    )
    paper_entry_compat = {**paper_entry, "qty": paper_entry["units"]}

    target["status"] = "paper_submitted"
    append_audit(
        ev_state,
        ts=now_ts,
        category="paper_submitted",
        action="波段计划提交模拟盘",
        symbol=sym,
        detail=f"{side} {sym} @ {mid_entry:.4f} | SL {stop_px:.4f} | TP {tp_px:.4f} | qty {paper_entry['units']:.6f}",
        ok=True,
    )
    save_event_state(data_dir, ev_state)
    return {"ok": True, "allowed": True, "duplicate": is_dup, "order": paper_entry_compat, "gate": gate_dict, "plan": target}


@router.post("/events/tick")
async def equity_audit_events_tick(req: EventTickRequest, async_mode: bool = True) -> dict[str, Any]:
    """Run scheduler check for hourly patrol and 08:00 BJT daily Coach review (async job by default)."""
    from app.services.event_engine import run_scheduler_tick
    from app.services.job_runner import start_job

    async def _do_tick() -> dict[str, Any]:
        return await run_scheduler_tick(
            Path(_app_settings.data_dir),
            fetch_bars_fn=_safe_fetch_bars_for_event,
            force_patrol=req.force_patrol,
            force_review=req.force_review,
        )

    if async_mode:
        stage = "正在执行每日 Coach 复盘..." if req.force_review else "正在执行自动巡检..."
        return start_job("events_tick", _do_tick, stage=stage)
    return await _do_tick()
