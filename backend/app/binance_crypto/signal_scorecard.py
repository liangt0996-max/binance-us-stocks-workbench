"""Forward Signal Scorecard (逐轮信号事后 1h / 4h / 24h 收益与胜率核验).

Inspired by trend-workbench's direction-scorecard pattern, adapted for cross-sectional
crypto multi-factor portfolios:
- Records every non-empty scheduler rebalance signal (account_id, preset_id, timestamp,
  target_weights, entry prices, and BTC benchmark entry price).
- Settles each observation once 1h / 4h / 24h have elapsed using live mark prices or cached
  candles, computing portfolio return, BTC benchmark return, alpha, and hit rate.
- Lets traders distinguish factor alpha decay from execution/leverage/fee drag.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .crypto_client import fetch_crypto_tickers
from .market_data import normalize_crypto_symbol

SCORECARD_PATH = Path(__file__).resolve().parents[2] / "data_cache" / "crypto_signal_scorecard.json"
_LOCK = threading.Lock()
_MAX_OBS_PER_ACCOUNT = 120
_HORIZONS = (
    ("1h", 3600),
    ("4h", 4 * 3600),
    ("24h", 24 * 3600),
)


def _utc_iso(ts: Optional[float] = None) -> str:
    dt = datetime.fromtimestamp(ts if ts is not None else time.time(), tz=timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


def _load_store_unlocked() -> Dict[str, List[Dict[str, Any]]]:
    if SCORECARD_PATH.exists():
        try:
            raw = json.loads(SCORECARD_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                out: Dict[str, List[Dict[str, Any]]] = {}
                for k, v in raw.items():
                    if isinstance(v, list):
                        out[str(k)] = [x for x in v if isinstance(x, dict)]
                return out
        except Exception:
            pass
    return {}


def _save_store_unlocked(store: Dict[str, List[Dict[str, Any]]]) -> None:
    SCORECARD_PATH.parent.mkdir(parents=True, exist_ok=True)
    trimmed = {k: v[-_MAX_OBS_PER_ACCOUNT:] for k, v in store.items()}
    SCORECARD_PATH.write_text(json.dumps(trimmed, ensure_ascii=False, indent=2), encoding="utf-8")


def record_signal_observation(
    account_id: str,
    preset_id: str,
    interval: str,
    target_weights: Dict[str, float],
    entry_prices: Optional[Dict[str, float]] = None,
    now_ts: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """Record a newly emitted portfolio signal for forward 1h/4h/24h settlement."""
    clean_weights = {
        normalize_crypto_symbol(s): round(float(w), 6)
        for s, w in (target_weights or {}).items()
        if normalize_crypto_symbol(s) and abs(float(w)) > 1e-6
    }
    if not clean_weights:
        return None

    ts = float(now_ts) if now_ts is not None else time.time()
    px_map: Dict[str, float] = {}
    if entry_prices:
        for k, v in entry_prices.items():
            nk = normalize_crypto_symbol(k)
            if nk and float(v or 0.0) > 0:
                px_map[nk] = float(v)

    missing = [s for s in list(clean_weights.keys()) + ["BTC-USDT"] if s not in px_map]
    if missing:
        try:
            for row in fetch_crypto_tickers(missing, market_type="swap"):
                lp = float(row.get("last_price") or 0.0)
                if lp > 0:
                    px_map[normalize_crypto_symbol(row["symbol"])] = lp
        except Exception:
            pass

    obs_prices = {s: round(px_map[s], 8) for s in clean_weights if s in px_map and px_map[s] > 0}
    if not obs_prices:
        return None

    obs = {
        "id": uuid.uuid4().hex[:10],
        "account_id": str(account_id or "default"),
        "preset_id": str(preset_id or ""),
        "interval": str(interval or "1h"),
        "recorded_at_ts": round(ts, 3),
        "recorded_at": _utc_iso(ts),
        "weights": clean_weights,
        "entry_prices": obs_prices,
        "btc_entry_price": round(px_map.get("BTC-USDT", 0.0), 6),
        "settlements": {},  # horizon -> {settled_at, portfolio_return_pct, btc_return_pct, alpha_pct, hit}
    }

    with _LOCK:
        store = _load_store_unlocked()
        arr = store.setdefault(obs["account_id"], [])
        arr.append(obs)
        store[obs["account_id"]] = arr[-_MAX_OBS_PER_ACCOUNT:]
        _save_store_unlocked(store)
    return obs


def evaluate_signal_scorecard(
    account_id: Optional[str] = None,
    price_overrides: Optional[Dict[str, float]] = None,
    now_ts: Optional[float] = None,
) -> Dict[str, Any]:
    """Settle any newly matured 1h/4h/24h observations and return aggregated scorecard KPIs."""
    now = float(now_ts) if now_ts is not None else time.time()
    with _LOCK:
        store = _load_store_unlocked()
        target_ids = [str(account_id)] if account_id else sorted(store.keys())

        # Collect symbols needed for unsettled matured observations
        needed_syms: set[str] = set()
        for aid in target_ids:
            for obs in store.get(aid, []):
                age = now - float(obs.get("recorded_at_ts") or 0.0)
                settlements = obs.get("settlements") or {}
                for h_name, h_sec in _HORIZONS:
                    if h_name not in settlements and age >= h_sec:
                        needed_syms.update((obs.get("entry_prices") or {}).keys())
                        if float(obs.get("btc_entry_price") or 0.0) > 0:
                            needed_syms.add("BTC-USDT")

        live_prices: Dict[str, float] = {}
        if price_overrides:
            for k, v in price_overrides.items():
                nk = normalize_crypto_symbol(k)
                if nk and float(v or 0.0) > 0:
                    live_prices[nk] = float(v)
        missing = sorted(s for s in needed_syms if s not in live_prices)
        if missing:
            try:
                for row in fetch_crypto_tickers(missing, market_type="swap"):
                    lp = float(row.get("last_price") or 0.0)
                    if lp > 0:
                        live_prices[normalize_crypto_symbol(row["symbol"])] = lp
            except Exception:
                pass

        dirty = False
        for aid in target_ids:
            for obs in store.get(aid, []):
                rec_ts = float(obs.get("recorded_at_ts") or 0.0)
                age = now - rec_ts
                settlements = obs.setdefault("settlements", {})
                weights = obs.get("weights") or {}
                entry_px = obs.get("entry_prices") or {}
                btc_entry = float(obs.get("btc_entry_price") or 0.0)

                for h_name, h_sec in _HORIZONS:
                    if h_name in settlements or age < h_sec:
                        continue
                    gross_w = 0.0
                    port_ret = 0.0
                    priced = 0
                    for sym, w in weights.items():
                        e_px = float(entry_px.get(sym) or 0.0)
                        c_px = float(live_prices.get(sym) or 0.0)
                        if e_px > 0 and c_px > 0:
                            sym_ret = (c_px / e_px) - 1.0
                            port_ret += float(w) * sym_ret
                            gross_w += abs(float(w))
                            priced += 1
                    if priced == 0:
                        continue
                    # Normalize to 1x equivalent return if gross weight > 1 so cross-leverage comparison is fair
                    norm_ret = (port_ret / gross_w) if gross_w > 1e-6 else port_ret
                    btc_now = float(live_prices.get("BTC-USDT") or 0.0)
                    btc_ret = ((btc_now / btc_entry) - 1.0) if (btc_entry > 0 and btc_now > 0) else 0.0
                    alpha = norm_ret - btc_ret
                    settlements[h_name] = {
                        "settled_at": _utc_iso(now),
                        "portfolio_return_pct": round(norm_ret * 100.0, 3),
                        "levered_return_pct": round(port_ret * 100.0, 3),
                        "btc_return_pct": round(btc_ret * 100.0, 3),
                        "alpha_pct": round(alpha * 100.0, 3),
                        "hit": bool(norm_ret > 0.0),
                        "priced_symbols": priced,
                    }
                    dirty = True

        if dirty:
            _save_store_unlocked(store)

        obs_list: List[Dict[str, Any]] = []
        for aid in target_ids:
            obs_list.extend(store.get(aid, []))
        obs_list.sort(key=lambda x: float(x.get("recorded_at_ts") or 0.0), reverse=True)

    horizon_stats: Dict[str, Dict[str, Any]] = {}
    for h_name, _ in _HORIZONS:
        settled = [o["settlements"][h_name] for o in obs_list if h_name in (o.get("settlements") or {})]
        n = len(settled)
        if n > 0:
            hits = sum(1 for s in settled if s.get("hit"))
            avg_ret = sum(float(s.get("portfolio_return_pct") or 0.0) for s in settled) / n
            avg_alpha = sum(float(s.get("alpha_pct") or 0.0) for s in settled) / n
            horizon_stats[h_name] = {
                "settled_count": n,
                "win_rate_pct": round(hits / n * 100.0, 1),
                "avg_return_pct": round(avg_ret, 3),
                "avg_alpha_pct": round(avg_alpha, 3),
            }
        else:
            horizon_stats[h_name] = {
                "settled_count": 0,
                "win_rate_pct": None,
                "avg_return_pct": None,
                "avg_alpha_pct": None,
            }

    return {
        "account_id": account_id or "__ALL__",
        "total_observations": len(obs_list),
        "horizons": horizon_stats,
        "observations": obs_list[:40],
        "evaluated_at": _utc_iso(now),
    }


def clear_signal_scorecard(account_id: str) -> None:
    """Clear recorded observations when a sub-account ledger is explicitly reset."""
    aid = str(account_id or "default")
    with _LOCK:
        store = _load_store_unlocked()
        if aid in store:
            store[aid] = []
            _save_store_unlocked(store)
