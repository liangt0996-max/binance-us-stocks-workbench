"""Binance Futures Public Top-Trader Long/Short Ratio (LSTPA) fetcher & aligner.

Implements the exact math from LeoTsai's `LsrTopPosAcct(n)`:
  - tp = topLongShortPositionRatio (margin-weighted top 20% accounts)
  - ta = topLongShortAccountRatio  (account-count top 20% accounts)
  - raw_spread = log(tp) - log(ta) when tp > 0 and ta > 0 else None (never fillna(0))
  - LsrTopPosAcct(n) = rolling n-bar mean requiring >= 70% valid points

Public REST endpoints only (zero API key required), cached locally for 15 minutes
to minimize Binance REST weight consumption. Strictly causal alignment (no lookahead).
"""
from __future__ import annotations

import json
import math
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

UA = "Mozilla/5.0 (compatible; BinanceUSStocksWorkbench/1.0)"
FAPI_BASE = "https://fapi.binance.com"
CACHE_TTL_SEC = 900  # 15 minutes to save REST API weight

SUPPORTED_PERIODS = {
    "5m": "5m",
    "15m": "15m",
    "30m": "30m",
    "1h": "1h",
    "4h": "4h",
    "1d": "1d",
}


def _cache_path(data_dir: Path, symbol: str, period: str) -> Path:
    d = data_dir / "governance"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"lsr_cache_{symbol.upper()}_{period}.json"


def _fetch_json(url: str, timeout: float = 10.0) -> list[dict[str, Any]]:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data if isinstance(data, list) else []


def fetch_top_lsr_series(
    data_dir: Path,
    symbol: str,
    interval: str,
    *,
    market: str = "crypto",
    limit: int = 320,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Fetch and compute raw `log(tp) - log(ta)` snapshots aligned by Unix second."""
    sym = symbol.upper().strip()
    if market.lower() != "crypto":
        return {
            "available": False,
            "symbol": sym,
            "period": interval,
            "reason": "大户持仓多空比仅适用于币安永续合约（crypto）",
            "points": [],
            "latest": None,
        }

    period = SUPPORTED_PERIODS.get(interval.lower(), "1h")
    fetch_limit = max(30, min(500, int(limit)))
    cp = _cache_path(data_dir, sym, period)

    if not force_refresh and cp.exists():
        try:
            cached = json.loads(cp.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and (time.time() - float(cached.get("fetched_at", 0))) < CACHE_TTL_SEC:
                return cached
        except Exception:
            pass

    q_pos = urllib.parse.urlencode({"symbol": sym, "period": period, "limit": fetch_limit})
    q_acc = urllib.parse.urlencode({"symbol": sym, "period": period, "limit": fetch_limit})
    url_pos = f"{FAPI_BASE}/futures/data/topLongShortPositionRatio?{q_pos}"
    url_acc = f"{FAPI_BASE}/futures/data/topLongShortAccountRatio?{q_acc}"

    try:
        pos_rows = _fetch_json(url_pos)
        acc_rows = _fetch_json(url_acc)
    except Exception as exc:
        return {
            "available": False,
            "symbol": sym,
            "period": period,
            "reason": f"币安合约公开接口暂不可达：{type(exc).__name__}",
            "points": [],
            "latest": None,
        }

    pos_map: dict[int, float] = {}
    for row in pos_rows:
        try:
            ts = int(row["timestamp"]) // 1000
            val = float(row["longShortRatio"])
            if val > 0 and math.isfinite(val):
                pos_map[ts] = val
        except Exception:
            continue

    acc_map: dict[int, float] = {}
    for row in acc_rows:
        try:
            ts = int(row["timestamp"]) // 1000
            val = float(row["longShortRatio"])
            if val > 0 and math.isfinite(val):
                acc_map[ts] = val
        except Exception:
            continue

    all_ts = sorted(set(pos_map.keys()) | set(acc_map.keys()))
    points: list[dict[str, Any]] = []
    for ts in all_ts:
        tp = pos_map.get(ts)
        ta = acc_map.get(ts)
        if tp is not None and ta is not None and tp > 0 and ta > 0:
            spread = round(math.log(tp) - math.log(ta), 6)
        else:
            spread = None
        points.append({"time": ts, "tp": tp, "ta": ta, "raw_spread": spread})

    valid_spreads = [p["raw_spread"] for p in points if p["raw_spread"] is not None]
    lstpa24 = None
    if len(points) >= 17:
        tail = [p["raw_spread"] for p in points[-24:] if p["raw_spread"] is not None]
        if len(tail) >= math.ceil(24 * 0.7):
            lstpa24 = round(sum(tail) / len(tail), 6)

    latest = points[-1] if points else None
    result = {
        "available": len(valid_spreads) > 0,
        "symbol": sym,
        "period": period,
        "count": len(points),
        "valid_count": len(valid_spreads),
        "fetched_at": time.time(),
        "reason": "" if valid_spreads else "接口返回空数据（该币种可能无合约大户统计）",
        "latest": {
            **(latest or {}),
            "lstpa_24": lstpa24,
        } if latest else None,
        "points": points,
    }
    try:
        tmp = cp.with_suffix(".tmp")
        tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        tmp.replace(cp)
    except Exception:
        pass
    return result


def align_lsr_raw_to_bars(bars: list[dict[str, Any]], lsr_data: dict[str, Any]) -> list[float | None]:
    """Strictly causal alignment: for bar `t`, use snapshot with `ts <= t` (exact or latest prior within 2h)."""
    points = lsr_data.get("points") or []
    if not points:
        return [None] * len(bars)

    pts_sorted = sorted(points, key=lambda x: int(x["time"]))
    out: list[float | None] = []
    j = 0
    m = len(pts_sorted)
    for b in bars:
        bt = int(b.get("time") or 0)
        if bt <= 0:
            out.append(None)
            continue
        while j + 1 < m and int(pts_sorted[j + 1]["time"]) <= bt:
            j += 1
        cur = pts_sorted[j]
        ct = int(cur["time"])
        if ct <= bt and (bt - ct) <= 7200:
            out.append(cur.get("raw_spread"))
        else:
            out.append(None)
    return out


def rolling_lsr_mean(raw_spread: list[float | None], n: int = 24, min_ratio: float = 0.7) -> list[float | None]:
    """Compute `LsrTopPosAcct(n)`: n-bar rolling mean requiring >= 70% valid points."""
    w = max(1, int(n))
    min_req = max(1, math.ceil(w * min_ratio))
    out: list[float | None] = [None] * len(raw_spread)
    for i in range(len(raw_spread)):
        start = max(0, i - w + 1)
        vals = [v for v in raw_spread[start : i + 1] if v is not None and math.isfinite(v)]
        if len(vals) >= min_req:
            out[i] = sum(vals) / len(vals)
    return out
