"""Binance Cryptocurrency Spot & USDT-M Futures client (live public tickers + authenticated orders).

Reuses the user's configured Binance API credentials from ``backend/app/binance_equity/client.py``
(or ``BINANCE_API_KEY`` / ``BINANCE_API_SECRET`` env vars) without duplicating secret storage.
Public market tickers use ``data-api.binance.vision`` (globally reachable, zero geo-block) with
transparent fallback handling.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

from .market_data import (
    DEFAULT_CRYPTO_UNIVERSE,
    SPOT_ENDPOINTS,
    FAPI_ENDPOINTS,
    USER_AGENT,
    normalize_crypto_symbol,
    to_binance_raw_symbol,
)


def _load_binance_credentials() -> Dict[str, str]:
    """Read Binance API credentials from env or existing binance_equity client config."""
    api_key = os.environ.get("BINANCE_API_KEY", "").strip()
    api_secret = os.environ.get("BINANCE_API_SECRET", "").strip()
    if api_key and api_secret:
        return {"api_key": api_key, "api_secret": api_secret, "source": "env"}

    try:
        from app.binance_equity.client import get_binance_client

        client = get_binance_client()
        if getattr(client, "api_key", "") and getattr(client, "api_secret", ""):
            return {
                "api_key": client.api_key,
                "api_secret": client.api_secret,
                "source": "workbench_config",
            }
    except Exception:
        pass
    return {"api_key": "", "api_secret": "", "source": "none"}


def _http_request(
    method: str,
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 10.0,
) -> Any:
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs, method=method.upper())
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_crypto_tickers(
    symbols: Optional[List[str]] = None,
    market_type: str = "swap",
) -> Dict[str, Any]:
    """Fetch live 24h crypto tickers for the requested symbols.

    Returns ``{"tickers": [...], "source": ..., "warnings": [...]}``.
    """
    target_syms = [normalize_crypto_symbol(s) for s in (symbols or DEFAULT_CRYPTO_UNIVERSE)]
    target_syms = [s for s in target_syms if s]
    raw_to_q = {to_binance_raw_symbol(s): s for s in target_syms}

    attempts = []
    if market_type == "swap":
        for ep in FAPI_ENDPOINTS:
            attempts.append((ep, "/fapi/v1/ticker/24hr", "binance_fapi_usdtm"))
        for ep in SPOT_ENDPOINTS:
            attempts.append((ep, "/api/v3/ticker/24hr", "binance_vision_spot_proxy"))
    else:
        for ep in SPOT_ENDPOINTS:
            attempts.append((ep, "/api/v3/ticker/24hr", "binance_spot"))

    warnings: List[str] = []
    for base_url, path, src in attempts:
        try:
            # Batch query using Binance `symbols` JSON array param for Spot, or full list for FAPI
            if path.startswith("/api/v3/"):
                raw_json = json.dumps(list(raw_to_q.keys()), separators=(",", ":"))
                url = f"{base_url.rstrip('/')}{path}?{urllib.parse.urlencode({'symbols': raw_json})}"
            else:
                url = f"{base_url.rstrip('/')}{path}"
            payload = _http_request("GET", url, timeout=8.0)
            if not isinstance(payload, list):
                continue
            by_raw = {str(item.get("symbol", "")).upper(): item for item in payload if isinstance(item, dict)}
            tickers = []
            for raw_sym, q_sym in raw_to_q.items():
                row = by_raw.get(raw_sym)
                if not row:
                    continue
                tickers.append(
                    {
                        "symbol": q_sym,
                        "raw_symbol": raw_sym,
                        "last_price": float(row.get("lastPrice", 0.0)),
                        "price_change_pct": round(float(row.get("priceChangePercent", 0.0)), 2),
                        "high_24h": float(row.get("highPrice", 0.0)),
                        "low_24h": float(row.get("lowPrice", 0.0)),
                        "quote_volume_24h": float(row.get("quoteVolume", 0.0)),
                    }
                )
            if tickers:
                if src == "binance_vision_spot_proxy":
                    warnings.append("当前节点无法直连 fapi.binance.com，实时行情已自动使用官方 data-api.binance.vision 现货报价")
                return {"tickers": tickers, "source": src, "warnings": warnings}
        except urllib.error.HTTPError as e:
            if e.code in (403, 451):
                continue
            warnings.append(f"{base_url} HTTP {e.code}")
        except Exception as exc:
            warnings.append(f"{base_url}: {exc}")

    return {"tickers": [], "source": "unavailable", "warnings": warnings or ["无法连接币安公开行情接口"]}


def fetch_single_live_price(symbol: str, market_type: str = "swap") -> float:
    """Fetch a single symbol's live price from Binance."""
    res = fetch_crypto_tickers([symbol], market_type=market_type)
    tickers = res.get("tickers") or []
    if not tickers:
        raise ValueError(f"无法获取 {normalize_crypto_symbol(symbol)} 的实时价格")
    px = float(tickers[0]["last_price"])
    if px <= 0:
        raise ValueError(f"{normalize_crypto_symbol(symbol)} 返回无效价格 {px}")
    return px


def get_crypto_live_status() -> Dict[str, Any]:
    """Inspect whether Binance API keys are configured for live Spot/Futures trading."""
    creds = _load_binance_credentials()
    configured = bool(creds["api_key"] and creds["api_secret"])
    return {
        "configured": configured,
        "credential_source": creds["source"],
        "api_key_masked": (creds["api_key"][:6] + "…" + creds["api_key"][-4:]) if len(creds["api_key"]) >= 12 else "",
        "spot_base_url": os.environ.get("BINANCE_SPOT_TRADE_URL", "https://api.binance.com"),
        "fapi_base_url": os.environ.get("BINANCE_FAPI_BASE_URL", "https://fapi.binance.com"),
        "supported_markets": ["spot", "swap"],
    }


def _signed_request(
    method: str,
    base_url: str,
    path: str,
    params: Dict[str, Any],
    api_key: str,
    api_secret: str,
) -> Any:
    signed_params = dict(params)
    signed_params["timestamp"] = int(time.time() * 1000)
    signed_params.setdefault("recvWindow", 5000)
    qs = urllib.parse.urlencode(signed_params)
    sig = hmac.new(api_secret.encode("utf-8"), qs.encode("utf-8"), hashlib.sha256).hexdigest()
    url = f"{base_url.rstrip('/')}{path}?{qs}&signature={sig}"
    return _http_request(method, url, headers={"X-MBX-APIKEY": api_key}, timeout=12.0)


def submit_crypto_live_order(
    symbol: str,
    market_type: str,
    side: str,
    order_type: str = "MARKET",
    quantity: Optional[float] = None,
    quote_order_qty: Optional[float] = None,
    price: Optional[float] = None,
    leverage: Optional[int] = None,
    reduce_only: bool = False,
    dry_run: bool = True,
) -> Dict[str, Any]:
    """Preview (``dry_run=True``) or execute a live Binance Spot / USDT-M Futures order."""
    q_sym = normalize_crypto_symbol(symbol)
    raw_sym = to_binance_raw_symbol(q_sym)
    eff_market = market_type.lower().strip()
    eff_side = side.upper().strip()
    eff_type = order_type.upper().strip()

    if eff_market not in ("spot", "swap"):
        raise ValueError("market_type 必须是 'spot' 或 'swap'")
    if eff_side not in ("BUY", "SELL"):
        raise ValueError("side 必须是 'BUY' 或 'SELL'")
    if eff_type not in ("MARKET", "LIMIT"):
        raise ValueError("order_type 必须是 'MARKET' 或 'LIMIT'")

    live_price = fetch_single_live_price(q_sym, market_type=eff_market)
    eff_qty = quantity
    if eff_qty is None and quote_order_qty is not None and quote_order_qty > 0:
        eff_qty = round(float(quote_order_qty) / live_price, 6)
    if eff_qty is None or eff_qty <= 0:
        raise ValueError("请提供大于 0 的下单数量 (quantity) 或下单金额 (quote_order_qty)")

    order_params: Dict[str, Any] = {
        "symbol": raw_sym,
        "side": eff_side,
        "type": eff_type,
        "quantity": f"{eff_qty:.6f}".rstrip("0").rstrip("."),
    }
    if eff_type == "LIMIT":
        if not price or price <= 0:
            raise ValueError("限价单必须指定大于 0 的 price")
        order_params["price"] = str(price)
        order_params["timeInForce"] = "GTC"
    if eff_market == "swap" and reduce_only:
        order_params["reduceOnly"] = "true"

    est_notional = round(eff_qty * (price or live_price), 2)
    endpoint = "/fapi/v1/order" if eff_market == "swap" else "/api/v3/order"

    if dry_run:
        return {
            "status": "DRY_RUN_OK",
            "dry_run": True,
            "market_type": eff_market,
            "symbol": q_sym,
            "raw_symbol": raw_sym,
            "endpoint": endpoint,
            "side": eff_side,
            "order_type": eff_type,
            "quantity": eff_qty,
            "estimated_price": live_price,
            "estimated_notional_usdt": est_notional,
            "leverage": leverage if eff_market == "swap" else 1,
            "reduce_only": reduce_only if eff_market == "swap" else False,
            "params_preview": order_params,
        }

    creds = _load_binance_credentials()
    if not creds["api_key"] or not creds["api_secret"]:
        raise ValueError("未配置币安 API Key / Secret，请先在「币安美股/设置」中配置密钥后再执行实盘下单")

    base_url = (
        os.environ.get("BINANCE_FAPI_BASE_URL", "https://fapi.binance.com")
        if eff_market == "swap"
        else os.environ.get("BINANCE_SPOT_TRADE_URL", "https://api.binance.com")
    )

    if eff_market == "swap" and leverage and leverage >= 1:
        try:
            _signed_request(
                "POST",
                base_url,
                "/fapi/v1/leverage",
                {"symbol": raw_sym, "leverage": int(leverage)},
                creds["api_key"],
                creds["api_secret"],
            )
        except Exception:
            pass

    exchange_resp = _signed_request(
        "POST",
        base_url,
        endpoint,
        order_params,
        creds["api_key"],
        creds["api_secret"],
    )
    return {
        "status": "SUBMITTED",
        "dry_run": False,
        "market_type": eff_market,
        "symbol": q_sym,
        "raw_symbol": raw_sym,
        "endpoint": endpoint,
        "exchange_response": exchange_resp,
    }
