"""Automated US Equity Full-Pool Selection Engine (Aura 479-pool screen + SEC Veto Gate + Inverse-Vol Sizing).

Zero modifications to backend/frameworks/. Pure Python standard library.
Produces deterministic ranked candidates, veto log, and target weights ready for
one-click rebalance into the 24x7 US Tokenized Paper Trading Desk.
"""
from __future__ import annotations

import gzip
import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.services.equity_audit.sec_monitor import DEFAULT_REGISTRY_PATH, SECMonitor
from app.services.equity_audit.veto_gate import VetoDecision, VetoGate

DEFAULT_PRICES_PATH = Path(__file__).resolve().parent / "data" / "baseline_prices.json.gz"

_PRICES_CACHE: dict[str, tuple[str, dict[str, list[tuple[str, float, float]]]]] = {}


def load_full_registry_raw(registry_path: Path | None = None) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Return (assets_list, screen_benchmark_map) from bundled ondo_registry.json."""
    path = registry_path or DEFAULT_REGISTRY_PATH
    if not path.is_file():
        return [], {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        return raw.get("assets", []), raw.get("screen", {})
    return raw, {}


def load_baseline_prices(prices_path: Path | None = None) -> dict[str, list[tuple[str, float, float]]]:
    """Load baseline daily bars into {TICKER: [(day, close, adjclose), ...]} sorted by day."""
    path = prices_path or DEFAULT_PRICES_PATH
    key = str(path.resolve())
    if not path.is_file():
        return {}
    mtime = str(path.stat().st_mtime_ns)
    if key in _PRICES_CACHE and _PRICES_CACHE[key][0] == mtime:
        return _PRICES_CACHE[key][1]

    rows = json.loads(gzip.decompress(path.read_bytes()).decode("utf-8"))
    by_ticker: dict[str, list[tuple[str, float, float]]] = {}
    for row in rows:
        if len(row) < 4:
            continue
        t = str(row[0]).upper().strip()
        day = str(row[1])
        close = float(row[2])
        adj = float(row[3])
        if math.isfinite(close) and math.isfinite(adj) and close > 0 and adj > 0:
            by_ticker.setdefault(t, []).append((day, close, adj))

    for t in by_ticker:
        by_ticker[t].sort(key=lambda x: x[0])

    _PRICES_CACHE[key] = (mtime, by_ticker)
    return by_ticker


@dataclass(frozen=True)
class SelectedStock:
    rank: int
    ticker: str
    name: str
    kind: str
    benchmark: str
    close: float
    as_of_day: str
    excess_20d_pct: float
    excess_60d_pct: float
    ann_vol_pct: float
    score: float
    sec_decision: str
    sec_severity: str
    weight_multiplier: float
    target_weight_pct: float
    reasons: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rank": self.rank,
            "ticker": self.ticker,
            "name": self.name,
            "kind": self.kind,
            "benchmark": self.benchmark,
            "close": self.close,
            "as_of_day": self.as_of_day,
            "excess_20d_pct": self.excess_20d_pct,
            "excess_60d_pct": self.excess_60d_pct,
            "ann_vol_pct": self.ann_vol_pct,
            "score": self.score,
            "sec_decision": self.sec_decision,
            "sec_severity": self.sec_severity,
            "weight_multiplier": self.weight_multiplier,
            "target_weight_pct": self.target_weight_pct,
            "reasons": list(self.reasons),
        }


def _compute_metrics(
    series: list[tuple[str, float, float]],
    bench_map: dict[str, float],
    spy_days: list[str],
    cutoff_day: str,
) -> tuple[float, float, float, float] | None:
    """Return (close, excess_20d_pct, excess_60d_pct, ann_vol_pct) or None if insufficient history."""
    adj_map = {d: a for d, _, a in series if d <= cutoff_day}
    close_map = {d: c for d, c, _ in series if d <= cutoff_day}
    if cutoff_day not in adj_map or len(spy_days) < 61:
        return None
    d20 = spy_days[-21]
    d60 = spy_days[-61]
    if d20 not in adj_map or d60 not in adj_map:
        return None
    if cutoff_day not in bench_map or d20 not in bench_map or d60 not in bench_map:
        return None

    r20 = adj_map[cutoff_day] / adj_map[d20] - bench_map[cutoff_day] / bench_map[d20]
    r60 = adj_map[cutoff_day] / adj_map[d60] - bench_map[cutoff_day] / bench_map[d60]

    # 20-day annualized volatility from daily log returns
    recent_days = [d for d in spy_days[-21:] if d in adj_map]
    log_rets: list[float] = []
    for i in range(1, len(recent_days)):
        p0, p1 = adj_map[recent_days[i - 1]], adj_map[recent_days[i]]
        if p0 > 0 and p1 > 0:
            log_rets.append(math.log(p1 / p0))
    if len(log_rets) >= 5:
        mean_r = sum(log_rets) / len(log_rets)
        var_r = sum((r - mean_r) ** 2 for r in log_rets) / max(1, len(log_rets) - 1)
        ann_vol = math.sqrt(var_r * 252.0) * 100.0
    else:
        ann_vol = 25.0

    return (
        round(close_map[cutoff_day], 4),
        round(r20 * 100.0, 2),
        round(r60 * 100.0, 2),
        round(max(ann_vol, 5.0), 2),
    )


class AutoStockSelector:
    """Full-pool US equity selector combining momentum screen, SEC Veto Gate, and inverse-vol sizing."""

    def __init__(
        self,
        *,
        veto_gate: VetoGate,
        registry_path: Path | None = None,
        prices_path: Path | None = None,
    ) -> None:
        self.veto_gate = veto_gate
        self.registry_path = registry_path
        self.prices_path = prices_path

    def select_portfolio(
        self,
        *,
        top_n: int = 8,
        kind_filter: str = "ALL",  # ALL | 股票 | 基金
        cash_reserve_pct: float = 15.0,
        max_single_weight_pct: float = 20.0,
        min_price: float = 5.0,
        run_sec_scan: bool = False,
        check_ondo_liquidity: bool = False,
        notional_usdt: float = 1000.0,
        as_of_day: str | None = None,
    ) -> dict[str, Any]:
        assets, screen_map = load_full_registry_raw(self.registry_path)
        prices = load_baseline_prices(self.prices_path)

        spy_series = prices.get("SPY", [])
        if not spy_series:
            raise ValueError("Missing SPY benchmark history in baseline prices")

        if as_of_day:
            spy_days = [d for d, _, _ in spy_series if d <= as_of_day]
        else:
            spy_days = [d for d, _, _ in spy_series]
        if len(spy_days) < 61:
            raise ValueError(f"Insufficient SPY history up to {as_of_day or 'latest'} ({len(spy_days)} days)")
        cutoff_day = spy_days[-1]

        # Pre-index benchmark adjclose maps
        bench_cache: dict[str, dict[str, float]] = {}

        def get_bench_map(b_ticker: str) -> dict[str, float]:
            bt = b_ticker.upper()
            if bt not in bench_cache:
                bench_cache[bt] = {d: a for d, _, a in prices.get(bt, []) if d <= cutoff_day}
            return bench_cache[bt]

        raw_candidates: list[dict[str, Any]] = []
        scanned_count = 0
        for asset in assets:
            ticker = str(asset.get("ticker", "")).upper().strip()
            kind = str(asset.get("kind", "")).strip()
            name = str(asset.get("name", ticker)).strip()
            if not ticker or ticker not in prices:
                continue
            if kind_filter != "ALL" and kind != kind_filter:
                continue
            scanned_count += 1
            bench = str(screen_map.get(ticker, {}).get("基准") or "SPY").upper()
            metrics = _compute_metrics(prices[ticker], get_bench_map(bench), spy_days, cutoff_day)
            if metrics is None:
                continue
            close, ex20, ex60, ann_vol = metrics
            if close < min_price:
                continue
            # Risk-adjusted momentum score: emphasize 20d/60d excess return per unit volatility
            raw_excess = 0.55 * ex20 + 0.45 * ex60
            score = round(raw_excess / max(ann_vol, 15.0) * 100.0, 2)
            raw_candidates.append(
                {
                    "ticker": ticker,
                    "name": name,
                    "kind": kind or "股票",
                    "benchmark": bench,
                    "close": close,
                    "excess_20d_pct": ex20,
                    "excess_60d_pct": ex60,
                    "ann_vol_pct": ann_vol,
                    "score": score,
                }
            )

        raw_candidates.sort(key=lambda x: (-x["score"], -x["excess_20d_pct"], x["ticker"]))

        # Audit top shortlist through Veto Gate (top_n * 2 so replacements are ready if any paused)
        shortlist = raw_candidates[: max(top_n * 2, top_n + 4)]
        as_of_iso = f"{cutoff_day}T23:59:59+00:00" if as_of_day else datetime.now(timezone.utc).isoformat()
        veto_results = self.veto_gate.evaluate_batch(
            [c["ticker"] for c in shortlist],
            as_of=as_of_iso,
            offline_only=not run_sec_scan,
            check_ondo_liquidity=check_ondo_liquidity,
            notional_usdt=notional_usdt,
        )
        veto_by_ticker = {r.ticker: r for r in veto_results}

        accepted: list[tuple[dict[str, Any], Any]] = []
        vetoed: list[dict[str, Any]] = []
        for cand in shortlist:
            vr = veto_by_ticker[cand["ticker"]]
            if vr.decision == VetoDecision.PAUSE:
                vetoed.append(
                    {
                        "ticker": cand["ticker"],
                        "name": cand["name"],
                        "score": cand["score"],
                        "decision": vr.decision.value,
                        "reasons": list(vr.reasons),
                    }
                )
                continue
            if len(accepted) < top_n:
                accepted.append((cand, vr))

        # Inverse-volatility weighting with single-stock cap & cash reserve floor
        investable_pct = max(0.0, 100.0 - max(0.0, min(cash_reserve_pct, 95.0)))
        raw_weights: list[float] = []
        for cand, vr in accepted:
            inv_vol = 1.0 / max(cand["ann_vol_pct"], 10.0)
            raw_weights.append(inv_vol * vr.weight_multiplier)

        total_raw = sum(raw_weights)
        allocated: list[float] = []
        if total_raw > 0 and investable_pct > 0:
            for rw in raw_weights:
                w = (rw / total_raw) * investable_pct
                allocated.append(round(min(w, max_single_weight_pct), 2))
        else:
            allocated = [0.0 for _ in accepted]

        selected_items: list[SelectedStock] = []
        for idx, ((cand, vr), w_pct) in enumerate(zip(accepted, allocated), start=1):
            selected_items.append(
                SelectedStock(
                    rank=idx,
                    ticker=cand["ticker"],
                    name=cand["name"],
                    kind=cand["kind"],
                    benchmark=cand["benchmark"],
                    close=cand["close"],
                    as_of_day=cutoff_day,
                    excess_20d_pct=cand["excess_20d_pct"],
                    excess_60d_pct=cand["excess_60d_pct"],
                    ann_vol_pct=cand["ann_vol_pct"],
                    score=cand["score"],
                    sec_decision=vr.decision.value,
                    sec_severity=vr.sec_severity,
                    weight_multiplier=vr.weight_multiplier,
                    target_weight_pct=w_pct,
                    reasons=vr.reasons,
                )
            )

        total_equity_weight = round(sum(s.target_weight_pct for s in selected_items), 2)
        actual_cash_pct = round(max(0.0, 100.0 - total_equity_weight), 2)

        return {
            "as_of_day": cutoff_day,
            "universe_total": len(assets),
            "scanned_count": scanned_count,
            "qualified_count": len(raw_candidates),
            "selected_count": len(selected_items),
            "vetoed_count": len(vetoed),
            "total_equity_weight_pct": total_equity_weight,
            "cash_reserve_pct": actual_cash_pct,
            "selected": [s.to_dict() for s in selected_items],
            "vetoed": vetoed,
            "paper_targets": [
                {"symbol": s.ticker, "weight_pct": s.target_weight_pct}
                for s in selected_items
                if s.target_weight_pct > 0
            ],
        }
