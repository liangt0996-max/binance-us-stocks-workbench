"""Immutable SHA256 evidence receipt ledger with replay cutoff enforcement.

Absorbed from Aura's `证据回执.py` and `冻结补验.py`: every AI or human fundamental
claim must be backed by a local primary artifact verified by SHA256, an explicit
timezone-aware publication timestamp, and an exact locator (page/section/field path).
"""
from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class ReceiptValidationError(ValueError):
    """Raised when a receipt fails schema, hash, timezone, or anti-lookahead checks."""


class ReceiptConflictError(ValueError):
    """Raised when a different receipt attempts to overwrite an already-verified task_id."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_tz_iso(value: str, field_name: str) -> datetime:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ReceiptValidationError(f"Invalid ISO timestamp for {field_name}: {value}") from exc
    if dt.tzinfo is None:
        raise ReceiptValidationError(f"Missing timezone in {field_name}: {value}")
    return dt.astimezone(timezone.utc)


@dataclass(frozen=True)
class EvidenceReceipt:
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
    verified_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "ticker": self.ticker,
            "period": self.period,
            "field_or_event": self.field_or_event,
            "source_url": self.source_url,
            "published_at": self.published_at,
            "locator": self.locator,
            "result": self.result,
            "artifact_path": self.artifact_path,
            "artifact_sha256": self.artifact_sha256,
            "verified_at": self.verified_at,
        }


class EvidenceReceiptStore:
    """SQLite-backed append-only evidence receipt store."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_receipts (
                    task_id TEXT PRIMARY KEY,
                    ticker TEXT NOT NULL,
                    period TEXT NOT NULL,
                    field_or_event TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    locator TEXT NOT NULL,
                    result TEXT NOT NULL,
                    artifact_path TEXT NOT NULL,
                    artifact_sha256 TEXT NOT NULL,
                    verified_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_audit_receipts_ticker ON audit_receipts (ticker)"
            )

    def register(
        self,
        receipt: EvidenceReceipt,
        *,
        as_of: str | None = None,
        verify_file_hash: bool = True,
    ) -> EvidenceReceipt:
        """Validate and persist an immutable receipt (idempotent on exact re-submission)."""
        required = {
            "task_id": receipt.task_id,
            "ticker": receipt.ticker,
            "period": receipt.period,
            "field_or_event": receipt.field_or_event,
            "source_url": receipt.source_url,
            "published_at": receipt.published_at,
            "locator": receipt.locator,
            "result": receipt.result,
            "artifact_path": receipt.artifact_path,
            "artifact_sha256": receipt.artifact_sha256,
        }
        for k, v in required.items():
            if not isinstance(v, str) or not v.strip():
                raise ReceiptValidationError(f"Receipt missing required field: {k}")

        pub_dt = _parse_tz_iso(receipt.published_at, "published_at")
        if as_of is not None:
            cutoff_dt = _parse_tz_iso(as_of, "as_of")
            if pub_dt > cutoff_dt:
                raise ReceiptValidationError(
                    f"Lookahead violation: published_at ({pub_dt.isoformat()}) > as_of ({cutoff_dt.isoformat()})"
                )

        if verify_file_hash:
            art = Path(receipt.artifact_path)
            if not art.is_file() or art.stat().st_size == 0:
                raise ReceiptValidationError(f"Artifact file missing or empty: {art}")
            actual = sha256_file(art)
            if actual.lower() != receipt.artifact_sha256.lower():
                raise ReceiptValidationError(
                    f"Artifact SHA256 mismatch: expected {receipt.artifact_sha256}, actual {actual}"
                )

        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM audit_receipts WHERE task_id = ?",
                (receipt.task_id,),
            ).fetchone()
            if existing is not None:
                if (
                    existing["artifact_sha256"].lower() == receipt.artifact_sha256.lower()
                    and existing["result"] == receipt.result
                    and existing["locator"] == receipt.locator
                ):
                    return EvidenceReceipt(**dict(existing))
                raise ReceiptConflictError(
                    f"Conflicting receipt for existing task_id={receipt.task_id}"
                )

            conn.execute(
                """
                INSERT INTO audit_receipts
                (task_id, ticker, period, field_or_event, source_url, published_at,
                 locator, result, artifact_path, artifact_sha256, verified_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    receipt.task_id,
                    receipt.ticker.upper().strip(),
                    receipt.period,
                    receipt.field_or_event,
                    receipt.source_url,
                    pub_dt.isoformat(),
                    receipt.locator,
                    receipt.result,
                    receipt.artifact_path,
                    receipt.artifact_sha256.lower(),
                    now_iso,
                ),
            )
        return EvidenceReceipt(
            task_id=receipt.task_id,
            ticker=receipt.ticker.upper().strip(),
            period=receipt.period,
            field_or_event=receipt.field_or_event,
            source_url=receipt.source_url,
            published_at=pub_dt.isoformat(),
            locator=receipt.locator,
            result=receipt.result,
            artifact_path=receipt.artifact_path,
            artifact_sha256=receipt.artifact_sha256.lower(),
            verified_at=now_iso,
        )

    def list_receipts(self, ticker: str | None = None, limit: int = 100) -> list[EvidenceReceipt]:
        with self._connect() as conn:
            if ticker:
                rows = conn.execute(
                    "SELECT * FROM audit_receipts WHERE ticker = ? ORDER BY verified_at DESC LIMIT ?",
                    (ticker.upper().strip(), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM audit_receipts ORDER BY verified_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [EvidenceReceipt(**dict(r)) for r in rows]

    def count(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM audit_receipts").fetchone()[0])
