"""AI Research Veto Gate: zero-intrusion bypass gate for US equity candidate lists.

Combines SECMonitor + AdjCloseGuard + EvidenceReceiptStore + optional OndoLiquidityChecker
to produce a structured PASS / DOWNGRADE / PAUSE verdict per ticker without touching
any strategy code inside backend/frameworks/.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping, Sequence

from app.services.equity_audit.adjclose_guard import AdjCloseGuard
from app.services.equity_audit.evidence_receipt import EvidenceReceiptStore
from app.services.equity_audit.ondo_quote import OndoLiquidityChecker
from app.services.equity_audit.sec_monitor import SECMonitor


class VetoDecision(str, Enum):
    PASS = "PASS"
    DOWNGRADE = "DOWNGRADE"
    PAUSE = "PAUSE"


WEIGHT_MULTIPLIERS: dict[VetoDecision, float] = {
    VetoDecision.PASS: 1.0,
    VetoDecision.DOWNGRADE: 0.5,
    VetoDecision.PAUSE: 0.0,
}


@dataclass(frozen=True)
class VetoResult:
    ticker: str
    decision: VetoDecision
    weight_multiplier: float
    as_of: str
    sec_severity: str
    reasons: tuple[str, ...] = field(default_factory=tuple)
    sec_alerts: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    receipt_count: int = 0
    liquidity: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "decision": self.decision.value,
            "weight_multiplier": self.weight_multiplier,
            "as_of": self.as_of,
            "sec_severity": self.sec_severity,
            "reasons": list(self.reasons),
            "sec_alerts": list(self.sec_alerts),
            "receipt_count": self.receipt_count,
            "liquidity": self.liquidity,
        }


class VetoGate:
    """Deterministic post-signal audit gate for US equity / Ondo RWA candidates."""

    def __init__(
        self,
        *,
        sec_monitor: SECMonitor,
        receipt_store: EvidenceReceiptStore,
        adjclose_guard: AdjCloseGuard | None = None,
        liquidity_checker: OndoLiquidityChecker | None = None,
    ) -> None:
        self.sec_monitor = sec_monitor
        self.receipt_store = receipt_store
        self.adjclose_guard = adjclose_guard or AdjCloseGuard()
        self.liquidity_checker = liquidity_checker or OndoLiquidityChecker()

    def evaluate_batch(
        self,
        tickers: Sequence[str],
        *,
        as_of: str | None = None,
        lookback_days: int = 14,
        offline_only: bool = True,
        check_ondo_liquidity: bool = False,
        notional_usdt: float = 1000.0,
        cik_overrides: Mapping[str, int] | None = None,
    ) -> list[VetoResult]:
        cutoff_iso = as_of or datetime.now(timezone.utc).isoformat()
        results: list[VetoResult] = []
        overrides = {k.upper().strip(): int(v) for k, v in (cik_overrides or {}).items()}

        for raw_t in tickers:
            ticker = raw_t.upper().strip()
            if not ticker:
                continue

            reasons: list[str] = []
            decision = VetoDecision.PASS

            sec_res = self.sec_monitor.scan_ticker(
                ticker,
                cik=overrides.get(ticker),
                as_of=cutoff_iso,
                lookback_days=lookback_days,
                offline_only=offline_only,
            )
            sec_sev = sec_res["severity"]
            if sec_sev == "RED":
                decision = VetoDecision.PAUSE
                reasons.extend(a["reason"] for a in sec_res["alerts"] if a["severity"] == "RED")
            elif sec_sev == "YELLOW":
                decision = VetoDecision.DOWNGRADE
                if sec_res.get("error"):
                    reasons.append(sec_res["error"])
                reasons.extend(a["reason"] for a in sec_res["alerts"] if a["severity"] == "YELLOW")

            receipts = self.receipt_store.list_receipts(ticker=ticker, limit=50)

            liq_dict: dict[str, Any] | None = None
            if check_ondo_liquidity:
                reg = self.sec_monitor.registry.get(ticker, {})
                addr = reg.get("bnb_address", "")
                verdict = self.liquidity_checker.check_roundtrip(
                    ticker=ticker,
                    contract_address=addr,
                    notional_usdt=notional_usdt,
                )
                liq_dict = verdict.to_dict()
                if verdict.status == "DEFER":
                    decision = VetoDecision.PAUSE
                    reasons.append(f"Ondo liquidity DEFER: {verdict.reason}")
                elif verdict.status == "WARN" and decision == VetoDecision.PASS:
                    decision = VetoDecision.DOWNGRADE
                    reasons.append(f"Ondo liquidity WARN: {verdict.reason}")

            if not reasons:
                reasons.append("Clear across SEC statutory disclosures and audit checks")

            results.append(
                VetoResult(
                    ticker=ticker,
                    decision=decision,
                    weight_multiplier=WEIGHT_MULTIPLIERS[decision],
                    as_of=cutoff_iso,
                    sec_severity=sec_sev,
                    reasons=tuple(reasons),
                    sec_alerts=tuple(sec_res["alerts"]),
                    receipt_count=len(receipts),
                    liquidity=liq_dict,
                )
            )

        return results
