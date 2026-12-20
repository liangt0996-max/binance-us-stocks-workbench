"""K-Line Continuity & Gap Audit for Cross-Sectional Crypto Panels.

Detects missing candle gaps and stale/lagging symbols across a loaded OHLCV panel so
signal audits surface data-integrity issues transparently before paper/live execution.
"""
from __future__ import annotations

from typing import Any, Dict, List

import pandas as pd

_INTERVAL_SECONDS = {
    "1h": 3600.0,
    "4h": 4 * 3600.0,
    "1d": 86400.0,
}


def audit_panel_continuity(
    panel: Dict[str, pd.DataFrame],
    interval: str = "1h",
    tail_bars: int = 168,
) -> Dict[str, Any]:
    """Audit recent bar continuity and freshness across all loaded symbols in ``panel``."""
    step_sec = _INTERVAL_SECONDS.get(str(interval or "1h").lower(), 3600.0)
    if not panel:
        return {
            "interval": interval,
            "checked_symbols": 0,
            "clean_symbols": 0,
            "clean_ratio_pct": 100.0,
            "gapped_symbols": [],
            "stale_symbols": [],
            "total_missing_bars": 0,
            "max_gap_bars": 0,
            "status": "ok",
        }

    latest_ts_by_sym: Dict[str, pd.Timestamp] = {}
    gapped_symbols: List[Dict[str, Any]] = []
    total_missing = 0
    max_gap_bars = 0
    checked = 0

    for sym, df in panel.items():
        if df is None or df.empty or "candle_begin_time" not in df.columns:
            continue
        checked += 1
        idx = pd.DatetimeIndex(pd.to_datetime(df["candle_begin_time"], errors="coerce").dropna()).sort_values().unique()
        if len(idx) == 0:
            continue
        latest_ts_by_sym[sym] = idx[-1]
        sub = idx[-int(tail_bars) :] if len(idx) > tail_bars else idx
        if len(sub) < 2:
            continue
        diffs = sub.to_series().diff().dt.total_seconds().dropna()
        gaps = diffs[diffs > step_sec * 1.5]
        if not gaps.empty:
            miss_cnt = int(sum(max(1, int(round(g / step_sec)) - 1) for g in gaps))
            sym_max_gap = int(max(max(1, int(round(g / step_sec)) - 1) for g in gaps))
            total_missing += miss_cnt
            if sym_max_gap > max_gap_bars:
                max_gap_bars = sym_max_gap
            gapped_symbols.append(
                {
                    "symbol": sym,
                    "gap_events": int(len(gaps)),
                    "missing_bars": miss_cnt,
                    "max_gap_bars": sym_max_gap,
                }
            )

    stale_symbols: List[Dict[str, Any]] = []
    if latest_ts_by_sym:
        global_latest = max(latest_ts_by_sym.values())
        for sym, ts in sorted(latest_ts_by_sym.items()):
            lag_sec = (global_latest - ts).total_seconds()
            if lag_sec >= step_sec * 2.0:
                stale_symbols.append(
                    {
                        "symbol": sym,
                        "lag_bars": int(round(lag_sec / step_sec)),
                        "last_bar": ts.strftime("%Y-%m-%d %H:%M"),
                    }
                )

    gapped_set = {g["symbol"] for g in gapped_symbols}
    stale_set = {s["symbol"] for s in stale_symbols}
    issue_set = gapped_set | stale_set
    clean_cnt = max(0, checked - len(issue_set))
    clean_ratio = round((clean_cnt / checked) * 100.0, 1) if checked > 0 else 100.0

    status = "ok" if not issue_set else ("warn" if clean_ratio >= 85.0 else "degraded")
    gapped_symbols.sort(key=lambda x: x["missing_bars"], reverse=True)
    stale_symbols.sort(key=lambda x: x["lag_bars"], reverse=True)

    return {
        "interval": interval,
        "checked_symbols": checked,
        "clean_symbols": clean_cnt,
        "clean_ratio_pct": clean_ratio,
        "gapped_symbols": gapped_symbols[:10],
        "stale_symbols": stale_symbols[:10],
        "gapped_count": len(gapped_symbols),
        "stale_count": len(stale_symbols),
        "total_missing_bars": total_missing,
        "max_gap_bars": max_gap_bars,
        "status": status,
    }
