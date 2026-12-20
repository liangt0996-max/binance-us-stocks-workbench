"""Adjusted-close (adjclose) retroactive drift detector & self-healing guard.

Absorbed from Aura's `增量选股.py` overlap verification: when incremental daily bars
show a relative adjclose drift > rel_tol (default 1e-6) due to splits, dividends, or
spinoffs, triggers a full history rebuild instead of silently stitching corrupted bars.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Mapping


@dataclass(frozen=True)
class DriftReport:
    ticker: str
    overlap_days: int
    drifted: bool
    drifted_dates: tuple[str, ...] = field(default_factory=tuple)
    max_rel_diff: float = 0.0
    action: str = "KEEP"  # KEEP | REBUILD_FULL_HISTORY
    reason: str = ""

    def to_dict(self) -> dict:
        return {
            "ticker": self.ticker,
            "overlap_days": self.overlap_days,
            "drifted": self.drifted,
            "drifted_dates": list(self.drifted_dates),
            "max_rel_diff": self.max_rel_diff,
            "action": self.action,
            "reason": self.reason,
        }


class AdjCloseGuard:
    """Detects retroactive adjusted-close drift across overlapping bar windows."""

    def __init__(self, rel_tol: float = 1e-6) -> None:
        self.rel_tol = rel_tol

    def check_overlap(
        self,
        ticker: str,
        cached_adjclose: Mapping[str, float],
        incoming_adjclose: Mapping[str, float],
    ) -> DriftReport:
        ticker_u = ticker.upper().strip()
        if not cached_adjclose:
            return DriftReport(
                ticker=ticker_u,
                overlap_days=0,
                drifted=False,
                action="KEEP",
                reason="Initial load (no cached history)",
            )

        overlap = sorted(set(cached_adjclose.keys()) & set(incoming_adjclose.keys()))
        if not overlap:
            return DriftReport(
                ticker=ticker_u,
                overlap_days=0,
                drifted=True,
                action="REBUILD_FULL_HISTORY",
                reason="Zero overlapping dates between cached and incoming bars",
            )

        drifted_dates: list[str] = []
        max_rel = 0.0
        for day in overlap:
            old_val = cached_adjclose[day]
            new_val = incoming_adjclose[day]
            if not (math.isfinite(old_val) and math.isfinite(new_val) and old_val > 0 and new_val > 0):
                drifted_dates.append(day)
                max_rel = max(max_rel, 1.0)
                continue
            rel = abs(new_val - old_val) / max(abs(old_val), abs(new_val))
            if rel > max_rel:
                max_rel = rel
            if not math.isclose(new_val, old_val, rel_tol=self.rel_tol):
                drifted_dates.append(day)

        if drifted_dates:
            return DriftReport(
                ticker=ticker_u,
                overlap_days=len(overlap),
                drifted=True,
                drifted_dates=tuple(drifted_dates),
                max_rel_diff=round(max_rel, 10),
                action="REBUILD_FULL_HISTORY",
                reason=(
                    f"AdjClose drift detected on {len(drifted_dates)}/{len(overlap)} overlap day(s) "
                    f"(max_rel_diff={max_rel:.2e} > {self.rel_tol:.0e}); likely split/dividend adjustment"
                ),
            )

        return DriftReport(
            ticker=ticker_u,
            overlap_days=len(overlap),
            drifted=False,
            max_rel_diff=round(max_rel, 10),
            action="KEEP",
            reason=f"Overlap verified cleanly across {len(overlap)} day(s)",
        )
