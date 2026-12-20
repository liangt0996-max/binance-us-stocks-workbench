"""Unit and API tests for the zero-intrusion Equity Audit bypass service."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import equity_audit as equity_audit_api
from app.services.equity_audit import (
    AdjCloseGuard,
    EvidenceReceipt,
    EvidenceReceiptStore,
    OndoLiquidityChecker,
    QuoteExpiredError,
    ReceiptConflictError,
    ReceiptValidationError,
    SECMonitor,
    VetoDecision,
    VetoGate,
)
from app.services.equity_audit.evidence_receipt import sha256_file


def _mock_sec_payload(cik: int, filings: list[tuple[str, str, str, str, list[str]]]) -> dict:
    return {
        "cik": str(cik),
        "filings": {
            "recent": {
                "form": [f[0] for f in filings],
                "accessionNumber": [f[1] for f in filings],
                "acceptanceDateTime": [f[2] for f in filings],
                "primaryDocument": [f[3] for f in filings],
                "items": [f[4] for f in filings],
            }
        },
    }


def test_sec_monitor_classifies_red_yellow_green_and_enforces_replay_cutoff(tmp_path: Path):
    cik = 320193  # AAPL
    payload = _mock_sec_payload(
        cik,
        [
            # Future filing after cutoff -> MUST NOT leak in replay
            ("NT 10-K", "0000320193-26-000999", "2026-12-20T21:00:00Z", "nt10k.htm", []),
            # High-risk 8-K Item 4.02 before cutoff -> RED
            ("8-K", "0000320193-26-000102", "2026-12-10T21:00:00Z", "d8k.htm", ["4.02"]),
            # Routine 10-Q before cutoff -> GREEN
            ("10-Q", "0000320193-26-000101", "2026-12-05T21:00:00Z", "d10q.htm", []),
        ],
    )
    calls: list[str] = []

    def fake_fetch(url: str, ua: str) -> dict:
        calls.append(url)
        return payload

    mon = SECMonitor(tmp_path / "audit.sqlite3", fetcher=fake_fetch, min_interval_sec=0.0)
    res = mon.scan_ticker("AAPL", cik=cik, as_of="2026-12-15T00:00:00Z", lookback_days=14)
    assert res["status"] == "OK"
    assert res["severity"] == "RED"
    assert len(calls) == 1
    accs = {a["accession_number"] for a in res["alerts"]}
    assert "0000320193-26-000999" not in accs  # No lookahead leak!
    assert "0000320193-26-000102" in accs

    # Watermark prevents duplicate network call at same cutoff
    res2 = mon.scan_ticker("AAPL", cik=cik, as_of="2026-12-15T00:00:00Z", lookback_days=14)
    assert len(calls) == 1
    assert res2["severity"] == "RED"


def test_adjclose_guard_detects_split_drift_and_passes_clean_overlap():
    guard = AdjCloseGuard(rel_tol=1e-6)
    cached = {"2026-12-01": 100.0, "2026-12-02": 102.0, "2026-12-03": 101.5}
    clean = {"2026-12-02": 102.00000001, "2026-12-03": 101.5, "2026-12-04": 103.0}
    rep_ok = guard.check_overlap("NVDA", cached, clean)
    assert not rep_ok.drifted
    assert rep_ok.action == "KEEP"
    assert rep_ok.overlap_days == 2

    split_bars = {"2026-12-02": 51.0, "2026-12-03": 50.75, "2026-12-04": 52.0}
    rep_drift = guard.check_overlap("NVDA", cached, split_bars)
    assert rep_drift.drifted
    assert rep_drift.action == "REBUILD_FULL_HISTORY"
    assert rep_drift.drifted_dates == ("2026-12-02", "2026-12-03")


def test_evidence_receipt_store_sha256_idempotency_conflict_and_lookahead(tmp_path: Path):
    artifact = tmp_path / "sec_10q.txt"
    artifact.write_text("Revenue: $94.9B", encoding="utf-8")
    digest = sha256_file(artifact)
    store = EvidenceReceiptStore(tmp_path / "audit.sqlite3")

    rec = EvidenceReceipt(
        task_id="T-AAPL-2026Q3-REV",
        ticker="AAPL",
        period="2026Q3",
        field_or_event="Revenue",
        source_url="https://www.sec.gov/Archives/edgar/data/320193/sample.htm",
        published_at="2026-11-02T21:00:00Z",
        locator="Item 1, p.4, Consolidated Statements of Operations",
        result="94.9B USD",
        artifact_path=str(artifact),
        artifact_sha256=digest,
    )
    saved = store.register(rec, as_of="2026-12-01T00:00:00Z")
    assert saved.task_id == rec.task_id
    # Idempotent re-submission succeeds
    saved2 = store.register(rec, as_of="2026-12-01T00:00:00Z")
    assert saved2.artifact_sha256 == digest

    # Conflicting result for same task_id raises ReceiptConflictError
    bad_conflict = EvidenceReceipt(**{**rec.to_dict(), "result": "99.9B USD"})
    with pytest.raises(ReceiptConflictError):
        store.register(bad_conflict)

    # Lookahead publication after as_of raises ReceiptValidationError
    future_rec = EvidenceReceipt(
        **{**rec.to_dict(), "task_id": "T-FUTURE", "published_at": "2026-12-10T00:00:00Z"}
    )
    with pytest.raises(ReceiptValidationError):
        store.register(future_rec, as_of="2026-12-01T00:00:00Z")

    # Wrong SHA256 raises ReceiptValidationError
    bad_hash = EvidenceReceipt(**{**rec.to_dict(), "task_id": "T-BADHASH", "artifact_sha256": "0" * 64})
    with pytest.raises(ReceiptValidationError):
        store.register(bad_hash)


def test_ondo_liquidity_checker_roundtrip_slippage_ttl_and_venue_guard():
    # 1000 USDT -> 997.5 USDT back = 25 bps (PASS)
    call_idx = {"n": 0}

    def fake_fetch(url: str, headers: dict[str, str]) -> dict:
        call_idx["n"] += 1
        assert headers["X-Client-Id"] == "binance-us-stocks-workbench"
        if call_idx["n"] == 1:
            return {
                "data": {
                    "routeSummary": {
                        "amountOut": str(5 * 10**18),
                        "route": [[{"exchange": "pancake-v3"}]],
                    }
                }
            }
        return {
            "data": {
                "routeSummary": {
                    "amountOut": str(int(997.5 * 10**18)),
                    "route": [[{"exchange": "pancake-v3"}]],
                }
            }
        }

    checker = OndoLiquidityChecker(fetcher=fake_fetch)
    v = checker.check_roundtrip(
        ticker="NVDA",
        contract_address="0x" + "a" * 40,
        notional_usdt=1000.0,
    )
    assert v.status == "PASS"
    assert v.roundtrip_cost_bps == 25.0
    assert v.venues == ("pancake-v3",)

    # Expired TTL raises QuoteExpiredError
    now = datetime.now(timezone.utc)
    with pytest.raises(QuoteExpiredError):
        checker.check_roundtrip(
            ticker="NVDA",
            contract_address="0x" + "a" * 40,
            notional_usdt=1000.0,
            now_utc=now,
            quoted_at_utc=now - timedelta(seconds=61),
        )


def test_veto_gate_end_to_end_and_fastapi_routes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "audit.sqlite3"
    payload = _mock_sec_payload(
        1045810,
        [("NT 10-Q", "0001045810-26-000050", "2026-12-12T20:00:00Z", "nt10q.htm", [])],
    )
    sec = SECMonitor(db_path, fetcher=lambda u, ua: payload, min_interval_sec=0.0)
    sec.scan_ticker("NVDA", cik=1045810, as_of="2026-12-15T00:00:00Z")
    store = EvidenceReceiptStore(db_path)
    gate = VetoGate(sec_monitor=sec, receipt_store=store)

    results = gate.evaluate_batch(
        ["NVDA", "UNKNOWN_XYZ"],
        as_of="2026-12-15T00:00:00Z",
        offline_only=True,
        cik_overrides={"NVDA": 1045810},
    )
    by_t = {r.ticker: r for r in results}
    assert by_t["NVDA"].decision == VetoDecision.PAUSE
    assert by_t["NVDA"].weight_multiplier == 0.0
    assert by_t["UNKNOWN_XYZ"].decision == VetoDecision.DOWNGRADE
    assert by_t["UNKNOWN_XYZ"].weight_multiplier == 0.5

    # Test FastAPI router directly
    monkeypatch.setattr(equity_audit_api, "_default_db_path", lambda: db_path)
    app = FastAPI()
    app.include_router(equity_audit_api.router)
    client = TestClient(app)

    h = client.get("/api/equity-audit/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    vc = client.post(
        "/api/equity-audit/veto-check",
        json={
            "tickers": ["NVDA"],
            "as_of": "2026-12-15T00:00:00Z",
            "offline_only": True,
            "cik_overrides": {"NVDA": 1045810},
        },
    )
    assert vc.status_code == 200
    assert vc.json()["summary"]["PAUSE"] == 1

    ac = client.post(
        "/api/equity-audit/adjclose/check",
        json={
            "ticker": "AAPL",
            "cached_adjclose": {"2026-12-01": 200.0},
            "incoming_adjclose": {"2026-12-01": 100.0},
        },
    )
    assert ac.status_code == 200
    assert ac.json()["action"] == "REBUILD_FULL_HISTORY"
