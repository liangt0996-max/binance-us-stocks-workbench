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
