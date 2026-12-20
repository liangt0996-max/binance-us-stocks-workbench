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
) -> dict[str, Any]:
    """Unified multi-timeframe OHLCV endpoint for Trend Workbench (crypto + US stocks)."""
    import gzip
    import json
    import urllib.parse
    import urllib.request

    sym = symbol.upper().strip()
    mkt = market.lower().strip()
    lim = min(max(int(limit), 30), 500)
    ua = "Mozilla/5.0 (compatible; BinanceUSStocksWorkbench/1.0)"

    if mkt == "crypto":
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
        bn_iv = bn_map.get(interval, "1h")
        pair = sym if sym.endswith("USDT") else f"{sym}USDT"
        for host in ("https://data-api.binance.vision", "https://api.binance.com"):
            url = f"{host}/api/v3/klines?symbol={urllib.parse.quote(pair)}&interval={bn_iv}&limit={lim}"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": ua})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    raw = json.loads(resp.read().decode("utf-8"))
                bars = [
                    {
                        "time": int(row[0] // 1000),
                        "open": float(row[1]),
                        "high": float(row[2]),
                        "low": float(row[3]),
                        "close": float(row[4]),
                        "volume": float(row[5]),
                    }
                    for row in raw
                ]
                return {"symbol": pair, "market": "crypto", "interval": bn_iv, "source": "binance", "bars": bars}
            except Exception:
                continue
        raise HTTPException(status_code=502, detail=f"无法获取加密货币 {pair} 的 K 线行情")

    # US Equities / ETFs: Yahoo Finance Chart API -> fallback to local baseline_prices.json.gz
    yf_cfg = {
        "1m": ("1m", "2d"),
        "5m": ("5m", "5d"),
        "15m": ("15m", "1mo"),
        "30m": ("30m", "1mo"),
        "1h": ("60m", "3mo"),
        "4h": ("60m", "6mo"),
        "1d": ("1d", "1y"),
        "1w": ("1wk", "5y"),
    }
    yf_iv, yf_range = yf_cfg.get(interval, ("1d", "1y"))
    yf_sym = sym.replace(".", "-")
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
        bars = []
        for i, ts in enumerate(ts_list):
            o, h, l, c = opens[i], highs[i], lows[i], closes[i]
            if o is None or h is None or l is None or c is None:
                continue
            bars.append(
                {
                    "time": int(ts),
                    "open": round(float(o), 4),
                    "high": round(float(h), 4),
                    "low": round(float(l), 4),
                    "close": round(float(c), 4),
                    "volume": float(vols[i] or 0.0),
                }
            )
        # Aggregate 60m -> 4h if requested
        if interval == "4h" and bars:
            agg: list[dict[str, Any]] = []
            for idx in range(0, len(bars), 4):
                chunk = bars[idx : idx + 4]
                agg.append(
                    {
                        "time": chunk[0]["time"],
                        "open": chunk[0]["open"],
                        "high": max(x["high"] for x in chunk),
                        "low": min(x["low"] for x in chunk),
                        "close": chunk[-1]["close"],
                        "volume": sum(x["volume"] for x in chunk),
                    }
                )
            bars = agg
        if bars:
            return {
                "symbol": sym,
                "market": "us",
                "interval": interval,
                "source": "yahoo",
                "bars": bars[-lim:],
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
                    c = float(val)
                    o = prev if prev is not None else c
                    h = max(o, c) * 1.006
                    l = min(o, c) * 0.994
                    ts = int(datetime.strptime(d_str, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
                    bars.append(
                        {
                            "time": ts,
                            "open": round(o, 4),
                            "high": round(h, 4),
                            "low": round(l, 4),
                            "close": round(c, 4),
                            "volume": 1_000_000.0,
                        }
                    )
                    prev = c
                if bars:
                    return {
                        "symbol": sym,
                        "market": "us",
                        "interval": "1d",
                        "source": "baseline_cache",
                        "bars": bars[-lim:],
                    }
        except Exception:
            pass

    raise HTTPException(status_code=502, detail=f"无法获取美股 {sym} 的 K 线数据")
