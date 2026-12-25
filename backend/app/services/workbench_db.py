"""SQLite WAL Single Source of Truth Ledger (Phase 2 First-Principles Storage).

Replaces fragile concurrent writes to scattered flat JSON files with an atomic
ACID SQLite database (`data/governance/workbench.db`) using WAL mode.

Tables:
  - kv_state: account-level scalars (cash, equity, peak_equity, day_date, tick_count, etc.)
  - signals: unified signal log (event bias, trend rule, LSR, manual)
  - orders: full order history (paper/live)
  - positions: currently open positions with live last_mark_price & accrued funding
  - trades: closed trade ledger with real slippage, fees, funding, MAE/MFE/PnL_R
  - portfolio_snapshots: time-series MTM equity & portfolio risk exposure snapshots
  - audit: structured audit log

Automatically migrates legacy `auto_paper_state.json` on first boot with zero data loss.
"""
from __future__ import annotations

import datetime
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS kv_state (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS signals (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    symbol TEXT NOT NULL,
    market TEXT NOT NULL DEFAULT 'crypto',
    direction INTEGER NOT NULL DEFAULT 0,
    confidence REAL NOT NULL DEFAULT 0.0,
    entry_price REAL NOT NULL DEFAULT 0.0,
    stop_loss REAL NOT NULL DEFAULT 0.0,
    take_profit REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'new',
    meta_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    signal_id TEXT NOT NULL DEFAULT '',
    plan_id TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'paper',
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    order_type TEXT NOT NULL DEFAULT 'market',
    requested_price REAL NOT NULL DEFAULT 0.0,
    fill_price REAL NOT NULL DEFAULT 0.0,
    units REAL NOT NULL DEFAULT 0.0,
    notional REAL NOT NULL DEFAULT 0.0,
    fee_usd REAL NOT NULL DEFAULT 0.0,
    slippage_bps REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'filled',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS positions (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    plan_id TEXT NOT NULL DEFAULT '',
    symbol TEXT NOT NULL,
    market TEXT NOT NULL DEFAULT 'crypto',
    interval TEXT NOT NULL DEFAULT '1h',
    rule TEXT NOT NULL DEFAULT '',
    side TEXT NOT NULL,
    entry_price REAL NOT NULL,
    expected_fill REAL NOT NULL DEFAULT 0.0,
    stop_loss REAL NOT NULL DEFAULT 0.0,
    take_profit REAL NOT NULL DEFAULT 0.0,
    units REAL NOT NULL,
    notional REAL NOT NULL,
    entry_fee REAL NOT NULL DEFAULT 0.0,
    funding_accrued REAL NOT NULL DEFAULT 0.0,
    best_price REAL NOT NULL,
    worst_price REAL NOT NULL,
    last_mark_price REAL NOT NULL DEFAULT 0.0,
    opened_at TEXT NOT NULL,
    meta_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS trades (
    id TEXT PRIMARY KEY,
    position_id TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,
    plan_id TEXT NOT NULL DEFAULT '',
    symbol TEXT NOT NULL,
    market TEXT NOT NULL DEFAULT 'crypto',
    interval TEXT NOT NULL DEFAULT '1h',
    rule TEXT NOT NULL DEFAULT '',
    side TEXT NOT NULL,
    entry_price REAL NOT NULL,
    exit_price REAL NOT NULL,
    stop_loss REAL NOT NULL DEFAULT 0.0,
    take_profit REAL NOT NULL DEFAULT 0.0,
    units REAL NOT NULL,
    gross_pnl REAL NOT NULL DEFAULT 0.0,
    fee_usd REAL NOT NULL DEFAULT 0.0,
    funding_usd REAL NOT NULL DEFAULT 0.0,
    net_pnl REAL NOT NULL,
    slippage_bps REAL NOT NULL DEFAULT 0.0,
    mae_r REAL NOT NULL DEFAULT 0.0,
    mfe_r REAL NOT NULL DEFAULT 0.0,
    pnl_r REAL NOT NULL DEFAULT 0.0,
    exit_reason TEXT NOT NULL DEFAULT '',
    diagnosis TEXT NOT NULL DEFAULT '',
    opened_at TEXT NOT NULL DEFAULT '',
    closed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS portfolio_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    equity REAL NOT NULL,
    cash REAL NOT NULL,
    peak_equity REAL NOT NULL,
    drawdown_pct REAL NOT NULL,
    open_positions INTEGER NOT NULL,
    open_risk_usd REAL NOT NULL DEFAULT 0.0,
    open_risk_pct REAL NOT NULL DEFAULT 0.0,
    day_pnl_pct REAL NOT NULL DEFAULT 0.0,
    source TEXT NOT NULL DEFAULT 'tick'
);

CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    symbol TEXT NOT NULL DEFAULT '',
    ok INTEGER NOT NULL DEFAULT 1,
    summary TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_positions_symbol ON positions(symbol);
CREATE INDEX IF NOT EXISTS idx_trades_closed_at ON trades(closed_at DESC);
CREATE INDEX IF NOT EXISTS idx_orders_plan_id ON orders(plan_id);
CREATE INDEX IF NOT EXISTS idx_snapshots_ts ON portfolio_snapshots(ts DESC);
"""


def _utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def db_path(data_dir: Path) -> Path:
    d = data_dir / "governance"
    d.mkdir(parents=True, exist_ok=True)
    return d / "workbench.db"


@contextmanager
def connect_db(data_dir: Path) -> Iterator[sqlite3.Connection]:
    path = db_path(data_dir)
    conn = sqlite3.connect(str(path), timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA_SQL)
        yield conn
    finally:
        conn.close()


def _get_kv(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value_json FROM kv_state WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default
    try:
        return json.loads(row["value_json"])
    except Exception:
        return default


def _set_kv(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        """
        INSERT INTO kv_state (key, value_json, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
        """,
        (key, json.dumps(value, ensure_ascii=False), _utc_iso()),
    )


def ensure_initialized(data_dir: Path, default_state: dict[str, Any]) -> None:
    """Ensure SQLite ledger has account state; auto-migrate legacy `auto_paper_state.json` once."""
    with connect_db(data_dir) as conn:
        if _get_kv(conn, "account") is not None:
            return
        legacy_path = data_dir / "governance" / "auto_paper_state.json"
        seed = dict(default_state)
        if legacy_path.exists():
            try:
                loaded = json.loads(legacy_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    seed.update(loaded)
            except Exception:
                pass
        save_full_paper_state_db(data_dir, seed, _conn=conn)


def load_paper_state_db(data_dir: Path, default_state: dict[str, Any]) -> dict[str, Any]:
    """Load complete paper account state (positions, orders, closed_trades, scalars) from SQLite."""
    ensure_initialized(data_dir, default_state)
    with connect_db(data_dir) as conn:
        acct = _get_kv(conn, "account", {}) or {}
        st = {**default_state, **acct}

        pos_rows = conn.execute("SELECT * FROM positions ORDER BY opened_at ASC").fetchall()
        positions: list[dict[str, Any]] = []
        for r in pos_rows:
            meta = {}
            try:
                meta = json.loads(r["meta_json"] or "{}")
            except Exception:
                meta = {}
            positions.append({
                "id": r["id"],
                "source": r["source"],
                "plan_id": r["plan_id"],
                "symbol": r["symbol"],
                "market": r["market"],
                "interval": r["interval"],
                "rule": r["rule"],
                "side": r["side"],
                "entry_price": r["entry_price"],
                "expected_fill": r["expected_fill"] or r["entry_price"],
                "stop_loss": r["stop_loss"],
                "take_profit": r["take_profit"],
                "units": r["units"],
                "notional": r["notional"],
                "entry_fee": r["entry_fee"],
                "funding_accrued": r["funding_accrued"],
                "best_price": r["best_price"],
                "worst_price": r["worst_price"],
                "last_mark_price": r["last_mark_price"] or r["entry_price"],
                "opened_at": r["opened_at"],
                "note": meta.get("note", ""),
                "tp1_price": float(meta.get("tp1_price") or 0.0),
                "tp1_hit": bool(meta.get("tp1_hit", False)),
                "margin_used": float(meta.get("margin_used") or r["notional"] or 0.0),
                "leverage": float(meta.get("leverage") or 1.0),
            })

        ord_rows = conn.execute("SELECT * FROM orders ORDER BY created_at DESC LIMIT 200").fetchall()
        orders = [
            {
                "id": r["id"],
                "signal_id": r["signal_id"],
                "plan_id": r["plan_id"],
                "source": r["source"],
                "mode": r["mode"],
                "symbol": r["symbol"],
                "side": r["side"],
                "order_type": r["order_type"],
                "entry_price": r["fill_price"],
                "requested_price": r["requested_price"],
                "units": r["units"],
                "qty": r["units"],
                "notional": r["notional"],
                "fee_usd": r["fee_usd"],
                "slippage_bps": r["slippage_bps"],
                "status": r["status"],
                "note": r["note"],
                "created_at": r["created_at"],
            }
            for r in ord_rows
        ]

        tr_rows = conn.execute("SELECT * FROM trades ORDER BY closed_at DESC LIMIT 200").fetchall()
        closed_trades = [
            {
                "id": r["id"],
                "position_id": r["position_id"],
                "source": r["source"],
                "plan_id": r["plan_id"],
                "symbol": r["symbol"],
                "market": r["market"],
                "interval": r["interval"],
                "rule": r["rule"],
                "side": r["side"],
                "entry_price": r["entry_price"],
                "exit_price": r["exit_price"],
                "stop_loss": r["stop_loss"],
                "take_profit": r["take_profit"],
                "units": r["units"],
                "gross_pnl": r["gross_pnl"],
                "costs": round(float(r["fee_usd"]) + float(r["funding_usd"]), 4),
                "fee_usd": r["fee_usd"],
                "funding_usd": r["funding_usd"],
                "net_pnl": r["net_pnl"],
                "slippage_bps": r["slippage_bps"],
                "mae_r": r["mae_r"],
                "mfe_r": r["mfe_r"],
                "pnl_r": r["pnl_r"],
                "exit_reason": r["exit_reason"],
                "diagnosis": r["diagnosis"],
                "opened_at": r["opened_at"],
                "closed_at": r["closed_at"],
            }
            for r in tr_rows
        ]

        st["positions"] = positions
        st["position"] = positions[0] if positions else None
        st["orders"] = orders
        st["closed_trades"] = closed_trades
        return st


def save_full_paper_state_db(
    data_dir: Path,
    state: dict[str, Any],
    *,
    snapshot_source: str | None = None,
    open_risk_usd: float = 0.0,
    open_risk_pct: float = 0.0,
    _conn: sqlite3.Connection | None = None,
) -> None:
    """Atomically persist paper account state, positions, orders, and trades into SQLite."""
    def _write(conn: sqlite3.Connection) -> None:
        conn.execute("BEGIN IMMEDIATE")
        try:
            acct = {
                k: v
                for k, v in state.items()
                if k not in ("positions", "position", "orders", "closed_trades")
            }
            _set_kv(conn, "account", acct)

            # Replace active positions atomically
            conn.execute("DELETE FROM positions")
            for p in state.get("positions") or []:
                meta = {
                    "note": str(p.get("note") or ""),
                    "tp1_price": float(p.get("tp1_price") or 0.0),
                    "tp1_hit": bool(p.get("tp1_hit", False)),
                    "margin_used": float(p.get("margin_used") or p.get("notional") or 0.0),
                    "leverage": float(p.get("leverage") or 1.0),
                }
                conn.execute(
                    """
                    INSERT OR REPLACE INTO positions (
                        id, source, plan_id, symbol, market, interval, rule, side,
                        entry_price, expected_fill, stop_loss, take_profit, units,
                        notional, entry_fee, funding_accrued, best_price, worst_price,
                        last_mark_price, opened_at, meta_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(p.get("id") or f"POS_{p.get('symbol', 'UNK')}"),
                        str(p.get("source") or "auto_trader"),
                        str(p.get("plan_id") or ""),
                        str(p.get("symbol") or "").upper(),
                        str(p.get("market") or "crypto"),
                        str(p.get("interval") or "1h"),
                        str(p.get("rule") or ""),
                        str(p.get("side") or "long"),
                        float(p.get("entry_price") or 0.0),
                        float(p.get("expected_fill") or p.get("entry_price") or 0.0),
                        float(p.get("stop_loss") or 0.0),
                        float(p.get("take_profit") or 0.0),
                        float(p.get("units") or 0.0),
                        float(p.get("notional") or 0.0),
                        float(p.get("entry_fee") or 0.0),
                        float(p.get("funding_accrued") or 0.0),
                        float(p.get("best_price") or p.get("entry_price") or 0.0),
                        float(p.get("worst_price") or p.get("entry_price") or 0.0),
                        float(p.get("last_mark_price") or p.get("entry_price") or 0.0),
                        str(p.get("opened_at") or _utc_iso()),
                        json.dumps(meta, ensure_ascii=False),
                    ),
                )

            # Upsert orders
            for idx, o in enumerate(state.get("orders") or []):
                oid = str(o.get("id") or f"ORD_{o.get('plan_id') or idx}_{o.get('symbol', 'UNK')}")
                conn.execute(
                    """
                    INSERT OR REPLACE INTO orders (
                        id, signal_id, plan_id, source, mode, symbol, side, order_type,
                        requested_price, fill_price, units, notional, fee_usd,
                        slippage_bps, status, note, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        oid,
                        str(o.get("signal_id") or ""),
                        str(o.get("plan_id") or ""),
                        str(o.get("source") or "event_state_machine"),
                        str(o.get("mode") or "paper"),
                        str(o.get("symbol") or "").upper(),
                        str(o.get("side") or "long"),
                        str(o.get("order_type") or "market"),
                        float(o.get("requested_price") or o.get("entry_price") or 0.0),
                        float(o.get("entry_price") or o.get("fill_price") or 0.0),
                        float(o.get("units") if o.get("units") is not None else (o.get("qty") or 0.0)),
                        float(o.get("notional") or 0.0),
                        float(o.get("fee_usd") or 0.0),
                        float(o.get("slippage_bps") or 0.0),
                        str(o.get("status") or "filled"),
                        str(o.get("note") or ""),
                        str(o.get("created_at") or _utc_iso()),
                    ),
                )

            # Upsert closed trades
            for idx, t in enumerate(state.get("closed_trades") or []):
                tid = str(t.get("id") or f"TR_{idx}_{t.get('symbol', 'UNK')}")
                conn.execute(
                    """
                    INSERT OR REPLACE INTO trades (
                        id, position_id, source, plan_id, symbol, market, interval, rule,
                        side, entry_price, exit_price, stop_loss, take_profit, units,
                        gross_pnl, fee_usd, funding_usd, net_pnl, slippage_bps,
                        mae_r, mfe_r, pnl_r, exit_reason, diagnosis, opened_at, closed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tid,
                        str(t.get("position_id") or ""),
                        str(t.get("source") or "auto_trader"),
                        str(t.get("plan_id") or ""),
                        str(t.get("symbol") or "").upper(),
                        str(t.get("market") or "crypto"),
                        str(t.get("interval") or "1h"),
                        str(t.get("rule") or ""),
                        str(t.get("side") or "long"),
                        float(t.get("entry_price") or 0.0),
                        float(t.get("exit_price") or 0.0),
                        float(t.get("stop_loss") or 0.0),
                        float(t.get("take_profit") or 0.0),
                        float(t.get("units") or 0.0),
                        float(t.get("gross_pnl") or 0.0),
                        float(t.get("fee_usd") if t.get("fee_usd") is not None else (t.get("costs") or 0.0)),
                        float(t.get("funding_usd") or 0.0),
                        float(t.get("net_pnl") or 0.0),
                        float(t.get("slippage_bps") or 0.0),
                        float(t.get("mae_r") or 0.0),
                        float(t.get("mfe_r") or 0.0),
                        float(t.get("pnl_r") or 0.0),
                        str(t.get("exit_reason") or ""),
                        str(t.get("diagnosis") or ""),
                        str(t.get("opened_at") or ""),
                        str(t.get("closed_at") or _utc_iso()),
                    ),
                )

            if snapshot_source:
                eq = float(state.get("equity") or 100000.0)
                pk = max(float(state.get("peak_equity") or eq), eq, 1e-9)
                dd_pct = round(max(0.0, 1.0 - eq / pk) * 100.0, 2)
                day_start = float(state.get("day_start_equity") or eq)
                day_pnl_pct = round(((eq - day_start) / max(day_start, 1e-9)) * 100.0, 2)
                conn.execute(
                    """
                    INSERT INTO portfolio_snapshots (
                        ts, equity, cash, peak_equity, drawdown_pct,
                        open_positions, open_risk_usd, open_risk_pct, day_pnl_pct, source
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        time.time(),
                        eq,
                        float(state.get("cash") or 0.0),
                        pk,
                        dd_pct,
                        len(state.get("positions") or []),
                        round(float(open_risk_usd), 2),
                        round(float(open_risk_pct), 2),
                        day_pnl_pct,
                        snapshot_source,
                    ),
                )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

    if _conn is not None:
        _write(_conn)
    else:
        with connect_db(data_dir) as conn:
            _write(conn)


def reset_paper_state_db(data_dir: Path, fresh_state: dict[str, Any]) -> None:
    """Clear positions, orders, and trades atomically and re-seed fresh account state."""
    with connect_db(data_dir) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("DELETE FROM positions")
            conn.execute("DELETE FROM orders")
            conn.execute("DELETE FROM trades")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        save_full_paper_state_db(data_dir, fresh_state, snapshot_source="reset", _conn=conn)


def record_audit_db(
    data_dir: Path,
    *,
    kind: str,
    summary: str,
    symbol: str = "",
    ok: bool = True,
    detail: dict[str, Any] | None = None,
) -> None:
    with connect_db(data_dir) as conn:
        conn.execute(
            "INSERT INTO audit (ts, kind, symbol, ok, summary, detail_json) VALUES (?, ?, ?, ?, ?, ?)",
            (
                time.time(),
                kind,
                symbol.upper(),
                1 if ok else 0,
                summary,
                json.dumps(detail or {}, ensure_ascii=False),
            ),
        )


def get_ledger_stats(data_dir: Path) -> dict[str, Any]:
    """Return SQLite ledger health, table counts, and recent equity snapshots."""
    path = db_path(data_dir)
    if not path.exists():
        return {
            "backend": "sqlite_wal",
            "exists": False,
            "counts": {"positions": 0, "orders": 0, "trades": 0, "snapshots": 0, "audit": 0},
            "recent_snapshots": [],
        }
    with connect_db(data_dir) as conn:
        counts = {}
        for tbl in ("positions", "orders", "trades", "portfolio_snapshots", "audit"):
            key = "snapshots" if tbl == "portfolio_snapshots" else tbl
            counts[key] = int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
        snaps = [
            dict(r)
            for r in conn.execute(
                "SELECT ts, equity, cash, peak_equity, drawdown_pct, open_positions, open_risk_usd, open_risk_pct, day_pnl_pct, source "
                "FROM portfolio_snapshots ORDER BY ts DESC LIMIT 30"
            ).fetchall()
        ]
        return {
            "backend": "sqlite_wal",
            "exists": True,
            "size_kb": round(path.stat().st_size / 1024.0, 1),
            "counts": counts,
            "recent_snapshots": snaps,
        }
