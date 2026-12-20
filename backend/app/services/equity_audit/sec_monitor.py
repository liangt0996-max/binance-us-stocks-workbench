"""SEC EDGAR watermark-based statutory filing monitor with anti-lookahead replay support."""
from __future__ import annotations

import json
import os
import sqlite3
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

STATUTORY_FORMS: frozenset[str] = frozenset(
    {
        "10-K",
        "10-Q",
        "NT 10-K",
        "NT 10-Q",
        "8-K",
        "6-K",
        "20-F",
        "40-F",
        "DEF 14A",
        "497",
        "497K",
        "N-CSR",
        "NPORT-P",
        "485BPOS",
        "424B3",
        "424B5",
    }
)

# High-severity 8-K items that trigger immediate RED veto
RED_8K_ITEMS: frozenset[str] = frozenset({"1.03", "3.01", "4.02"})
RED_FORMS: frozenset[str] = frozenset({"NT 10-K", "NT 10-Q"})
YELLOW_FORMS: frozenset[str] = frozenset({"8-K", "6-K", "497", "497K", "DEF 14A"})

DEFAULT_REGISTRY_PATH = Path(__file__).resolve().parent / "data" / "ondo_registry.json"


def _parse_iso_utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def load_ondo_registry(registry_path: Path | None = None) -> dict[str, dict[str, Any]]:
    """Load Ticker -> metadata mapping (CIK, BNB contract, kind) from bundled registry."""
    path = registry_path or DEFAULT_REGISTRY_PATH
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else (raw.get("assets") or raw.get("items") or [])
    mapping: dict[str, dict[str, Any]] = {}
    for row in items:
        ticker = str(row.get("ticker", "")).upper().strip()
        if not ticker:
            continue
        cik_val = None
        if row.get("fund") and isinstance(row["fund"], list) and row["fund"][0]:
            cik_val = int(row["fund"][0])
        elif row.get("cik"):
            cik_val = int(row["cik"])
        mapping[ticker] = {
            "ticker": ticker,
            "cik": cik_val,
            "bnb_address": str(row.get("bnb_address", "")).lower(),
            "kind": str(row.get("kind", "")),
            "token": str(row.get("token", "")),
        }
    return mapping


@dataclass(frozen=True)
class FilingAlert:
    ticker: str
    cik: int
    form: str
    accession_number: str
    acceptance_datetime: str
    primary_document: str
    items: tuple[str, ...] = field(default_factory=tuple)
    severity: str = "GREEN"  # GREEN | YELLOW | RED
    reason: str = ""
    source_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "cik": self.cik,
            "form": self.form,
            "accession_number": self.accession_number,
            "acceptance_datetime": self.acceptance_datetime,
            "primary_document": self.primary_document,
            "items": list(self.items),
            "severity": self.severity,
            "reason": self.reason,
            "source_url": self.source_url,
        }


def classify_filing(form: str, items: Iterable[str] = ()) -> tuple[str, str]:
    """Classify a statutory filing into RED / YELLOW / GREEN with reason."""
    form_u = form.upper().strip()
    item_set = {str(i).strip() for i in items if str(i).strip()}
    if form_u in RED_FORMS:
        return "RED", f"Late filing notice ({form_u}): financial report delayed"
    if form_u == "8-K":
        hit = sorted(item_set & RED_8K_ITEMS)
        if hit:
            return "RED", f"High-risk 8-K item(s): {', '.join(hit)}"
        return "YELLOW", "Recent 8-K current report requires review"
    if form_u in YELLOW_FORMS:
        return "YELLOW", f"Material disclosure ({form_u}) within lookback window"
    return "GREEN", f"Routine statutory filing ({form_u})"


class SECMonitor:
    """Incremental SEC EDGAR submissions monitor with SQLite watermarks & replay cutoff."""

    def __init__(
        self,
        db_path: Path,
        *,
        user_agent: str | None = None,
        registry_path: Path | None = None,
        fetcher: Callable[[str, str], dict[str, Any]] | None = None,
        min_interval_sec: float = 0.12,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.user_agent = user_agent or os.environ.get(
            "SEC_USER_AGENT",
            "BinanceUSStocksWorkbench/1.0 (contact@localhost)",
        )
        self.registry = load_ondo_registry(registry_path)
        self._fetcher = fetcher or self._default_fetch
        self._min_interval_sec = min_interval_sec
        self._last_req_ts = 0.0
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sec_watermarks (
                    cik INTEGER PRIMARY KEY,
                    last_acceptance_utc TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sec_filings (
                    cik INTEGER NOT NULL,
                    accession_number TEXT NOT NULL,
                    form TEXT NOT NULL,
                    acceptance_datetime TEXT NOT NULL,
                    primary_document TEXT NOT NULL,
                    items_json TEXT NOT NULL DEFAULT '[]',
                    severity TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    PRIMARY KEY (cik, accession_number)
                );
                CREATE INDEX IF NOT EXISTS idx_sec_filings_cik_dt
                    ON sec_filings (cik, acceptance_datetime DESC);
                """
            )

    def _default_fetch(self, url: str, user_agent: str) -> dict[str, Any]:
        elapsed = time.monotonic() - self._last_req_ts
        if elapsed < self._min_interval_sec:
            time.sleep(self._min_interval_sec - elapsed)
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": user_agent,
                "Accept-Encoding": "identity",
                "Accept": "application/json",
            },
        )
        self._last_req_ts = time.monotonic()
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def resolve_cik(self, ticker: str, explicit_cik: int | None = None) -> int | None:
        if explicit_cik is not None:
            return int(explicit_cik)
        entry = self.registry.get(ticker.upper().strip())
        return entry["cik"] if entry and entry.get("cik") else None

    def scan_ticker(
        self,
        ticker: str,
        *,
        cik: int | None = None,
        as_of: str | None = None,
        lookback_days: int = 14,
        offline_only: bool = False,
    ) -> dict[str, Any]:
        """Scan SEC filings for a ticker up to `as_of` (UTC ISO8601) without lookahead."""
        ticker_u = ticker.upper().strip()
        resolved_cik = self.resolve_cik(ticker_u, explicit_cik=cik)
        if resolved_cik is None:
            return {
                "ticker": ticker_u,
                "cik": None,
                "status": "UNMAPPED_CIK",
                "severity": "YELLOW",
                "alerts": [],
                "error": "Missing SEC CIK mapping",
            }

        cutoff_dt = _parse_iso_utc(as_of) if as_of else datetime.now(timezone.utc)
        cutoff_iso = cutoff_dt.isoformat()
        window_start_iso = (cutoff_dt - timedelta(days=lookback_days)).isoformat()

        if not offline_only:
            self._sync_cik(resolved_cik, cutoff_iso=cutoff_iso, default_since_iso=window_start_iso)

        alerts = self.query_cached_alerts(
            ticker=ticker_u,
            cik=resolved_cik,
            since_iso=window_start_iso,
            until_iso=cutoff_iso,
        )
        worst = "GREEN"
        for a in alerts:
            if a.severity == "RED":
                worst = "RED"
                break
            if a.severity == "YELLOW":
                worst = "YELLOW"

        return {
            "ticker": ticker_u,
            "cik": resolved_cik,
            "status": "OK",
            "severity": worst,
            "as_of": cutoff_iso,
            "alerts": [a.to_dict() for a in alerts],
            "error": None,
        }

    def _sync_cik(self, cik: int, *, cutoff_iso: str, default_since_iso: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT last_acceptance_utc FROM sec_watermarks WHERE cik = ?",
                (cik,),
            ).fetchone()
        watermark = row["last_acceptance_utc"] if row else default_since_iso
        if watermark >= cutoff_iso:
            return 0

        url = f"https://data.sec.gov/submissions/CIK{cik:010d}.json"
        payload = self._fetcher(url, self.user_agent)
        if int(payload.get("cik", -1)) != cik:
            raise ValueError(f"SEC submissions CIK mismatch: expected {cik}, got {payload.get('cik')}")

        recent = payload.get("filings", {}).get("recent", {})
        forms = recent.get("form", [])
        accs = recent.get("accessionNumber", [])
        dts = recent.get("acceptanceDateTime", [])
        docs = recent.get("primaryDocument", [])
        items_col = recent.get("items", [[] for _ in forms])

        if not (len(forms) == len(accs) == len(dts) == len(docs)):
            raise ValueError("SEC submissions recent filings columns misaligned")

        inserted = 0
        newest_seen = watermark
        with self._connect() as conn:
            for form, acc, dt_raw, doc, raw_items in zip(forms, accs, dts, docs, items_col):
                if form not in STATUTORY_FORMS or not dt_raw:
                    continue
                acc_iso = _parse_iso_utc(dt_raw).isoformat()
                if acc_iso > cutoff_iso:
                    continue  # Anti-lookahead hard guard
                if acc_iso <= watermark:
                    continue
                if isinstance(raw_items, str):
                    items_list = [x.strip() for x in raw_items.split(",") if x.strip()]
                elif isinstance(raw_items, list):
                    items_list = [str(x).strip() for x in raw_items if str(x).strip()]
                else:
                    items_list = []

                severity, reason = classify_filing(form, items_list)
                acc_nodash = acc.replace("-", "")
                doc_url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc_nodash}/{doc}"
                conn.execute(
                    """
                    INSERT OR IGNORE INTO sec_filings
                    (cik, accession_number, form, acceptance_datetime, primary_document,
                     items_json, severity, reason, source_url)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cik,
                        acc,
                        form,
                        acc_iso,
                        doc,
                        json.dumps(items_list, ensure_ascii=False),
                        severity,
                        reason,
                        doc_url,
                    ),
                )
                inserted += 1
                if acc_iso > newest_seen:
                    newest_seen = acc_iso

            conn.execute(
                """
                INSERT INTO sec_watermarks (cik, last_acceptance_utc, updated_at_utc)
                VALUES (?, ?, ?)
                ON CONFLICT(cik) DO UPDATE SET
                    last_acceptance_utc = MAX(sec_watermarks.last_acceptance_utc, excluded.last_acceptance_utc),
                    updated_at_utc = excluded.updated_at_utc
                """,
                (cik, max(newest_seen, cutoff_iso), datetime.now(timezone.utc).isoformat()),
            )
        return inserted

    def query_cached_alerts(
        self,
        *,
        ticker: str,
        cik: int,
        since_iso: str,
        until_iso: str,
    ) -> list[FilingAlert]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT accession_number, form, acceptance_datetime, primary_document,
                       items_json, severity, reason, source_url
                FROM sec_filings
                WHERE cik = ? AND acceptance_datetime >= ? AND acceptance_datetime <= ?
                ORDER BY acceptance_datetime DESC
                """,
                (cik, since_iso, until_iso),
            ).fetchall()
        return [
            FilingAlert(
                ticker=ticker,
                cik=cik,
                form=r["form"],
                accession_number=r["accession_number"],
                acceptance_datetime=r["acceptance_datetime"],
                primary_document=r["primary_document"],
                items=tuple(json.loads(r["items_json"])),
                severity=r["severity"],
                reason=r["reason"],
                source_url=r["source_url"],
            )
            for r in rows
        ]

    def stats(self) -> dict[str, int]:
        with self._connect() as conn:
            wm = conn.execute("SELECT COUNT(*) FROM sec_watermarks").fetchone()[0]
            fl = conn.execute("SELECT COUNT(*) FROM sec_filings").fetchone()[0]
        return {"watermarks": int(wm), "filings": int(fl), "registry_tickers": len(self.registry)}
