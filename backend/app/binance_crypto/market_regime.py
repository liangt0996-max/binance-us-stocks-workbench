"""BTC / Crypto Market Regime Classifier (Wilder ADX-14 + ATR% 252-Bar Percentile).

Classifies the market into 4 transparent, non-lookahead regimes using closed candles only:
- ``volatile``: ATR% >= 5.0%, or (ATR% >= 2.0% and >= 95th percentile of prior 252 bars)
- ``trend``: ADX-14 >= 25 (with ``long`` when +DI > -DI, ``short`` when -DI > +DI)
- ``range``: ADX-14 < 20
- ``transition``: 20 <= ADX-14 < 25

Also provides a conservative leverage-scaling hint (e.g. 0.5x in ``volatile`` regime)
without ever overriding user-configured strategy parameters automatically.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd

from .market_data import fetch_crypto_ohlcv_bundle, normalize_crypto_symbol

REGIME_DEFAULTS = {
    "period": 14,
    "range_adx_below": 20.0,
    "trend_adx_at_least": 25.0,
    "absolute_volatile_atr_pct": 5.0,
    "relative_volatile_atr_pct": 2.0,
    "volatile_percentile_at_least": 95.0,
    "volatility_lookback": 252,
    "min_volatility_samples": 60,
}


def classify_regime_from_ohlcv(
    df: pd.DataFrame,
    period: int = 14,
) -> Dict[str, Any]:
    """Compute Wilder ADX-14, +DI/-DI, ATR%, and 252-bar volatility percentile from OHLCV DataFrame."""
    if df is None or df.empty or len(df) < period * 2 + 2:
        return {
            "version": "wilder-adx14-v1",
            "status": "insufficient",
            "state": "transition",
            "direction": "neutral",
            "adx": None,
            "plus_di": None,
            "minus_di": None,
            "atr_pct": None,
            "volatility_percentile": None,
            "suggested_leverage_scale": 1.0,
            "samples": int(len(df)) if df is not None else 0,
            "as_of": "",
            "summary": "有效 K 线样本不足，暂维持默认状态",
        }

    d = df.sort_values("candle_begin_time").reset_index(drop=True)
    high = d["high"].astype(float).to_numpy()
    low = d["low"].astype(float).to_numpy()
    close = d["close"].astype(float).to_numpy()
    n = len(d)

    tr = np.zeros(n, dtype=float)
    plus_dm = np.zeros(n, dtype=float)
    minus_dm = np.zeros(n, dtype=float)
    for i in range(1, n):
        hl = high[i] - low[i]
        hc = abs(high[i] - close[i - 1])
        lc = abs(low[i] - close[i - 1])
        tr[i] = max(hl, hc, lc)
        up_move = high[i] - high[i - 1]
        down_move = low[i - 1] - low[i]
        plus_dm[i] = up_move if (up_move > down_move and up_move > 0) else 0.0
        minus_dm[i] = down_move if (down_move > up_move and down_move > 0) else 0.0

    # Wilder smoothing
    atr = np.full(n, np.nan, dtype=float)
    s_plus = np.full(n, np.nan, dtype=float)
    s_minus = np.full(n, np.nan, dtype=float)
    atr[period] = np.sum(tr[1 : period + 1]) / period
    s_plus[period] = np.sum(plus_dm[1 : period + 1]) / period
    s_minus[period] = np.sum(minus_dm[1 : period + 1]) / period
    for i in range(period + 1, n):
        atr[i] = (atr[i - 1] * (period - 1) + tr[i]) / period
        s_plus[i] = (s_plus[i - 1] * (period - 1) + plus_dm[i]) / period
        s_minus[i] = (s_minus[i - 1] * (period - 1) + minus_dm[i]) / period

    with np.errstate(divide="ignore", invalid="ignore"):
        plus_di_arr = np.where(atr > 0, (s_plus / atr) * 100.0, 0.0)
        minus_di_arr = np.where(atr > 0, (s_minus / atr) * 100.0, 0.0)
        di_sum = plus_di_arr + minus_di_arr
        dx = np.where(di_sum > 0, np.abs(plus_di_arr - minus_di_arr) / di_sum * 100.0, 0.0)
        atr_pct_arr = np.where(close > 0, (atr / close) * 100.0, np.nan)

    adx_arr = np.full(n, np.nan, dtype=float)
    adx_start = period * 2
    if adx_start < n:
        adx_arr[adx_start] = float(np.nanmean(dx[period : adx_start + 1]))
        for i in range(adx_start + 1, n):
            adx_arr[i] = (adx_arr[i - 1] * (period - 1) + dx[i]) / period

    last = n - 1
    adx_val = float(adx_arr[last]) if np.isfinite(adx_arr[last]) else None
    pdi_val = float(plus_di_arr[last]) if np.isfinite(plus_di_arr[last]) else None
    mdi_val = float(minus_di_arr[last]) if np.isfinite(minus_di_arr[last]) else None
    atr_pct_val = float(atr_pct_arr[last]) if np.isfinite(atr_pct_arr[last]) else None

    # Volatility percentile strictly against PRIOR bars (no self-inclusion / lookahead)
    vol_pct: Optional[float] = None
    if atr_pct_val is not None:
        lb = REGIME_DEFAULTS["volatility_lookback"]
        prior_slice = atr_pct_arr[max(0, last - lb) : last]
        prior_valid = prior_slice[np.isfinite(prior_slice)]
        if len(prior_valid) >= REGIME_DEFAULTS["min_volatility_samples"]:
            less = float(np.sum(prior_valid < atr_pct_val))
            equal = float(np.sum(prior_valid == atr_pct_val))
            vol_pct = round(((less + 0.5 * equal) / len(prior_valid)) * 100.0, 1)

    state = "transition"
    direction = "neutral"
    lev_scale = 1.0
    if atr_pct_val is not None and (
        atr_pct_val >= REGIME_DEFAULTS["absolute_volatile_atr_pct"]
        or (
            atr_pct_val >= REGIME_DEFAULTS["relative_volatile_atr_pct"]
            and vol_pct is not None
            and vol_pct >= REGIME_DEFAULTS["volatile_percentile_at_least"]
        )
    ):
        state = "volatile"
        lev_scale = 0.5
    elif adx_val is not None and adx_val >= REGIME_DEFAULTS["trend_adx_at_least"]:
        state = "trend"
        if pdi_val is not None and mdi_val is not None:
            direction = "long" if pdi_val >= mdi_val else "short"
    elif adx_val is not None and adx_val < REGIME_DEFAULTS["range_adx_below"]:
        state = "range"

    ts_last = d["candle_begin_time"].iloc[last]
    as_of = ts_last.strftime("%Y-%m-%d %H:%M UTC") if hasattr(ts_last, "strftime") else str(ts_last)

    if state == "volatile":
        summary = f"极端波动警戒（ATR% {atr_pct_val:.2f}%，历史分位 {vol_pct or '-'}%），建议高倍策略临时减半杠杆"
    elif state == "trend":
        dir_cn = "偏多趋势" if direction == "long" else "偏空趋势"
        summary = f"单边{dir_cn}（ADX14={adx_val:.1f}，+DI={pdi_val:.1f} / -DI={mdi_val:.1f}）"
    elif state == "range":
        summary = f"低趋势震荡区间（ADX14={adx_val:.1f} < 20，均值回归/截面弱势空头环境相对友好）"
    else:
        adx_str = f"{adx_val:.1f}" if adx_val is not None else "0.0"
        summary = f"趋势过渡期（ADX14={adx_str}，20~25 区间）"

    return {
        "version": "wilder-adx14-v1",
        "status": "ready",
        "state": state,
        "direction": direction,
        "adx": round(adx_val, 2) if adx_val is not None else None,
        "plus_di": round(pdi_val, 2) if pdi_val is not None else None,
        "minus_di": round(mdi_val, 2) if mdi_val is not None else None,
        "atr_pct": round(atr_pct_val, 3) if atr_pct_val is not None else None,
        "volatility_percentile": vol_pct,
        "suggested_leverage_scale": lev_scale,
        "samples": int(n),
        "as_of": as_of,
        "summary": summary,
    }


def get_live_market_regime(
    symbol: str = "BTC-USDT",
    interval: str = "1h",
    market_type: str = "swap",
) -> Dict[str, Any]:
    """Fetch recent OHLCV for ``symbol`` and return its live market regime classification."""
    norm_sym = normalize_crypto_symbol(symbol) or "BTC-USDT"
    eff_iv = interval.lower() if interval.lower() in ("1h", "4h", "1d") else "1h"
    lookback_days = 20 if eff_iv == "1h" else (70 if eff_iv == "4h" else 365)
    now_utc = datetime.now(timezone.utc)
    start_str = (now_utc - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    end_str = now_utc.strftime("%Y-%m-%d")

    panel, audit = fetch_crypto_ohlcv_bundle(
        symbols=[norm_sym],
        interval=eff_iv,
        start_date=start_str,
        end_date=end_str,
        market_type=market_type,
        ensure_btc=False,
        ensure_eth=False,
        use_cache=True,
    )
    df = panel.get(norm_sym)
    res = classify_regime_from_ohlcv(df)
    res["symbol"] = norm_sym
    res["interval"] = eff_iv
    res["sources"] = list(audit.get("sources") or [])
    return res
