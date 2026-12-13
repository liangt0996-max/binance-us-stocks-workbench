"""Binance Cryptocurrency Spot & USDT-M Futures client (config, connectivity, live account, tickers & orders).

Credentials are stored locally in ``backend/data_cache/binance_api_config.json`` (never committed)
with fallback to environment variables (``BINANCE_API_KEY`` / ``BINANCE_API_SECRET``) or the
existing ``binance_equity`` client configuration. Supports optional HTTP/HTTPS proxy and custom
Spot/Futures base URLs for regions where ``api.binance.com`` / ``fapi.binance.com`` require a proxy.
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
from pathlib import Path
from typing import Any, Dict, List, Optional

from .market_data import (
    DEFAULT_CRYPTO_UNIVERSE,
    FAPI_ENDPOINTS,
    SPOT_ENDPOINTS,
    USER_AGENT,
    normalize_crypto_symbol,
    to_binance_raw_symbol,
)

CONFIG_PATH = Path(__file__).resolve().parents[2] / "data_cache" / "binance_api_config.json"


def _read_local_config() -> Dict[str, Any]:
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_binance_api_config(
    api_key: Optional[str] = None,
    api_secret: Optional[str] = None,
    spot_base_url: Optional[str] = None,
    fapi_base_url: Optional[str] = None,
    http_proxy: Optional[str] = None,
    clear_keys: bool = False,
) -> Dict[str, Any]:
    """Persist Binance API settings locally (outside git-tracked source files)."""
    cfg = _read_local_config()
    if clear_keys:
        cfg["api_key"] = ""
        cfg["api_secret"] = ""
    else:
        if api_key is not None and api_key.strip():
            cfg["api_key"] = api_key.strip()
        if api_secret is not None and api_secret.strip():
            cfg["api_secret"] = api_secret.strip()
    if spot_base_url is not None:
        cfg["spot_base_url"] = spot_base_url.strip() or "https://api.binance.com"
    if fapi_base_url is not None:
        cfg["fapi_base_url"] = fapi_base_url.strip() or "https://fapi.binance.com"
    if http_proxy is not None:
        cfg["http_proxy"] = http_proxy.strip()

    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return get_crypto_live_status()


def _load_binance_credentials() -> Dict[str, str]:
    """Read Binance API credentials and endpoints with precedence: local config -> env -> equity client."""
    local = _read_local_config()
    spot_url = local.get("spot_base_url") or os.environ.get("BINANCE_SPOT_TRADE_URL", "").strip() or "https://api.binance.com"
    fapi_url = local.get("fapi_base_url") or os.environ.get("BINANCE_FAPI_BASE_URL", "").strip() or "https://fapi.binance.com"
    proxy = local.get("http_proxy") or os.environ.get("BINANCE_HTTP_PROXY", "").strip() or ""

    if local.get("api_key") and local.get("api_secret"):
        return {
            "api_key": str(local["api_key"]),
            "api_secret": str(local["api_secret"]),
            "spot_base_url": spot_url,
            "fapi_base_url": fapi_url,
            "http_proxy": proxy,
            "source": "local_api_config",
        }

    api_key = os.environ.get("BINANCE_API_KEY", "").strip()
    api_secret = os.environ.get("BINANCE_API_SECRET", "").strip()
    if api_key and api_secret:
        return {
            "api_key": api_key,
            "api_secret": api_secret,
            "spot_base_url": spot_url,
            "fapi_base_url": fapi_url,
            "http_proxy": proxy,
            "source": "env",
        }

    try:
        from app.binance_equity.client import get_binance_client

        client = get_binance_client()
        if getattr(client, "api_key", "") and getattr(client, "api_secret", ""):
            return {
                "api_key": client.api_key,
                "api_secret": client.api_secret,
                "spot_base_url": spot_url,
                "fapi_base_url": fapi_url,
                "http_proxy": proxy,
                "source": "workbench_config",
            }
    except Exception:
        pass

    return {
        "api_key": "",
        "api_secret": "",
        "spot_base_url": spot_url,
        "fapi_base_url": fapi_url,
        "http_proxy": proxy,
        "source": "none",
    }


def _http_request(
    method: str,
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 10.0,
    http_proxy: str = "",
) -> Any:
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs, method=method.upper())
    if http_proxy:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": http_proxy, "https": http_proxy})
        )
        with opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _signed_request(
    method: str,
    base_url: str,
    path: str,
    params: Dict[str, Any],
    api_key: str,
    api_secret: str,
    http_proxy: str = "",
) -> Any:
    signed_params = dict(params)
    signed_params["timestamp"] = int(time.time() * 1000)
    signed_params.setdefault("recvWindow", 5000)
    qs = urllib.parse.urlencode(signed_params)
    sig = hmac.new(api_secret.encode("utf-8"), qs.encode("utf-8"), hashlib.sha256).hexdigest()
    url = f"{base_url.rstrip('/')}{path}?{qs}&signature={sig}"
    return _http_request(method, url, headers={"X-MBX-APIKEY": api_key}, timeout=12.0, http_proxy=http_proxy)


def fetch_crypto_tickers(
    symbols: Optional[List[str]] = None,
    market_type: str = "swap",
) -> Dict[str, Any]:
    """Fetch live 24h crypto tickers for the requested symbols."""
    creds = _load_binance_credentials()
    proxy = creds.get("http_proxy", "")
    target_syms = [normalize_crypto_symbol(s) for s in (symbols or DEFAULT_CRYPTO_UNIVERSE)]
    target_syms = [s for s in target_syms if s]
    raw_to_q = {to_binance_raw_symbol(s): s for s in target_syms}

    attempts = []
    if market_type == "swap":
        fapi_list = [creds["fapi_base_url"]] + [ep for ep in FAPI_ENDPOINTS if ep != creds["fapi_base_url"]]
        for ep in fapi_list:
            attempts.append((ep, "/fapi/v1/ticker/24hr", "binance_fapi_usdtm"))
        for ep in SPOT_ENDPOINTS:
            attempts.append((ep, "/api/v3/ticker/24hr", "binance_vision_spot_proxy"))
    else:
        for ep in SPOT_ENDPOINTS:
            attempts.append((ep, "/api/v3/ticker/24hr", "binance_spot"))

    warnings: List[str] = []
    for base_url, path, src in attempts:
        try:
            if path.startswith("/api/v3/"):
                raw_json = json.dumps(list(raw_to_q.keys()), separators=(",", ":"))
                url = f"{base_url.rstrip('/')}{path}?{urllib.parse.urlencode({'symbols': raw_json})}"
            else:
                url = f"{base_url.rstrip('/')}{path}"
            payload = _http_request("GET", url, timeout=8.0, http_proxy=proxy)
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
    """Inspect Binance API configuration status (secrets are always masked)."""
    creds = _load_binance_credentials()
    configured = bool(creds["api_key"] and creds["api_secret"])
    ak = creds["api_key"]
    return {
        "configured": configured,
        "credential_source": creds["source"],
        "api_key_masked": (ak[:6] + "…" + ak[-4:]) if len(ak) >= 12 else ("已配置" if ak else ""),
        "spot_base_url": creds["spot_base_url"],
        "fapi_base_url": creds["fapi_base_url"],
        "http_proxy": creds["http_proxy"],
        "supported_markets": ["spot", "swap"],
    }


def test_binance_connectivity() -> Dict[str, Any]:
    """Test public and authenticated connectivity to Binance Spot & USDT-M Futures."""
    creds = _load_binance_credentials()
    proxy = creds.get("http_proxy", "")
    results: Dict[str, Any] = {
        "configured": bool(creds["api_key"] and creds["api_secret"]),
        "public_vision_spot": {"ok": False, "detail": ""},
        "spot_endpoint": {"ok": False, "detail": ""},
        "fapi_endpoint": {"ok": False, "detail": ""},
        "auth_spot": {"ok": False, "detail": "未配置 API Key"},
        "auth_fapi": {"ok": False, "detail": "未配置 API Key"},
    }

    # 1. Public data-api.binance.vision ping
    try:
        _http_request("GET", "https://data-api.binance.vision/api/v3/ping", timeout=6.0, http_proxy=proxy)
        results["public_vision_spot"] = {"ok": True, "detail": "公开行情节点 (data-api.binance.vision) 正常"}
    except Exception as exc:
        results["public_vision_spot"] = {"ok": False, "detail": str(exc)}

    # 2. Spot trading endpoint ping
    try:
        _http_request("GET", f"{creds['spot_base_url'].rstrip('/')}/api/v3/ping", timeout=6.0, http_proxy=proxy)
        results["spot_endpoint"] = {"ok": True, "detail": f"现货交易节点 ({creds['spot_base_url']}) 可达"}
    except urllib.error.HTTPError as e:
        msg = f"HTTP {e.code}（如为 451 请配置代理或使用非受限节点）" if e.code == 451 else f"HTTP {e.code}"
        results["spot_endpoint"] = {"ok": False, "detail": msg}
    except Exception as exc:
        results["spot_endpoint"] = {"ok": False, "detail": str(exc)}

    # 3. USDT-M Futures endpoint ping
    try:
        _http_request("GET", f"{creds['fapi_base_url'].rstrip('/')}/fapi/v1/ping", timeout=6.0, http_proxy=proxy)
        results["fapi_endpoint"] = {"ok": True, "detail": f"U本位合约节点 ({creds['fapi_base_url']}) 可达"}
    except urllib.error.HTTPError as e:
        msg = f"HTTP {e.code}（如为 451 请配置代理或使用非受限节点）" if e.code == 451 else f"HTTP {e.code}"
        results["fapi_endpoint"] = {"ok": False, "detail": msg}
    except Exception as exc:
        results["fapi_endpoint"] = {"ok": False, "detail": str(exc)}

    # 4. Authenticated Spot & Futures checks
    if creds["api_key"] and creds["api_secret"]:
        try:
            acct = _signed_request("GET", creds["spot_base_url"], "/api/v3/account", {}, creds["api_key"], creds["api_secret"], proxy)
            can_trade = acct.get("canTrade", False)
            results["auth_spot"] = {"ok": True, "detail": f"现货账户鉴权成功（允许交易: {can_trade}）"}
        except Exception as exc:
            results["auth_spot"] = {"ok": False, "detail": f"现货鉴权失败: {exc}"}

        try:
            facct = _signed_request("GET", creds["fapi_base_url"], "/fapi/v2/account", {}, creds["api_key"], creds["api_secret"], proxy)
            bal = float(facct.get("totalWalletBalance", 0.0))
            results["auth_fapi"] = {"ok": True, "detail": f"U本位合约鉴权成功（钱包余额: {bal:.2f} USDT）"}
        except Exception as exc:
            results["auth_fapi"] = {"ok": False, "detail": f"合约鉴权失败: {exc}"}

    return results


def fetch_live_binance_account() -> Dict[str, Any]:
    """Fetch the user's real Binance Spot balances and USDT-M Futures equity & open positions."""
    creds = _load_binance_credentials()
    if not creds["api_key"] or not creds["api_secret"]:
        return {
            "configured": False,
            "spot_balances": [],
            "futures_summary": None,
            "futures_positions": [],
            "errors": ["尚未配置币安 API Key / Secret，请在上方填写后点击保存并刷新账户。"],
        }

    proxy = creds.get("http_proxy", "")
    spot_balances: List[Dict[str, Any]] = []
    futures_summary: Optional[Dict[str, Any]] = None
    futures_positions: List[Dict[str, Any]] = []
    errors: List[str] = []

    # 1. Spot account
    try:
        spot_acct = _signed_request("GET", creds["spot_base_url"], "/api/v3/account", {}, creds["api_key"], creds["api_secret"], proxy)
        for b in spot_acct.get("balances", []):
            free = float(b.get("free", 0.0))
            locked = float(b.get("locked", 0.0))
            total = free + locked
            if total > 1e-8:
                spot_balances.append(
                    {
                        "asset": b.get("asset", ""),
                        "free": round(free, 6),
                        "locked": round(locked, 6),
                        "total": round(total, 6),
                    }
                )
        spot_balances.sort(key=lambda x: (0 if x["asset"] in ("USDT", "USDC", "BTC", "ETH", "BNB") else 1, -x["total"]))
    except Exception as exc:
        errors.append(f"现货账户读取失败: {exc}")

    # 2. USDT-M Futures account & open positions
    try:
        f_acct = _signed_request("GET", creds["fapi_base_url"], "/fapi/v2/account", {}, creds["api_key"], creds["api_secret"], proxy)
        futures_summary = {
            "total_wallet_balance": round(float(f_acct.get("totalWalletBalance", 0.0)), 2),
            "total_margin_balance": round(float(f_acct.get("totalMarginBalance", 0.0)), 2),
            "available_balance": round(float(f_acct.get("availableBalance", 0.0)), 2),
            "total_unrealized_profit": round(float(f_acct.get("totalUnrealizedProfit", 0.0)), 2),
            "total_maint_margin": round(float(f_acct.get("totalMaintMargin", 0.0)), 2),
            "can_trade": bool(f_acct.get("canTrade", False)),
        }
    except Exception as exc:
        errors.append(f"U本位合约账户读取失败: {exc}")

    try:
        pos_list = _signed_request("GET", creds["fapi_base_url"], "/fapi/v2/positionRisk", {}, creds["api_key"], creds["api_secret"], proxy)
        if isinstance(pos_list, list):
            for p in pos_list:
                amt = float(p.get("positionAmt", 0.0))
                if abs(amt) < 1e-9:
                    continue
                entry = float(p.get("entryPrice", 0.0))
                mark = float(p.get("markPrice", 0.0))
                upnl = float(p.get("unRealizedProfit", 0.0))
                liq = float(p.get("liquidationPrice", 0.0))
                lev = int(float(p.get("leverage", 1)))
                futures_positions.append(
                    {
                        "symbol": normalize_crypto_symbol(p.get("symbol", "")),
                        "raw_symbol": p.get("symbol", ""),
                        "side": "LONG" if amt > 0 else "SHORT",
                        "qty": abs(amt),
                        "signed_qty": amt,
                        "entry_price": round(entry, 6),
                        "mark_price": round(mark, 6),
                        "notional_usdt": round(abs(amt) * mark, 2),
                        "unrealized_pnl": round(upnl, 2),
                        "liquidation_price": round(liq, 6),
                        "leverage": lev,
                    }
                )
    except Exception as exc:
        errors.append(f"合约持仓明细读取失败: {exc}")

    return {
        "configured": True,
        "spot_balances": spot_balances[:50],
        "futures_summary": futures_summary,
        "futures_positions": futures_positions,
        "errors": errors,
    }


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
        raise ValueError("未配置币安 API Key / Secret，请先在「币安 API 设置」中保存密钥后再执行实盘下单")

    base_url = creds["fapi_base_url"] if eff_market == "swap" else creds["spot_base_url"]
    proxy = creds.get("http_proxy", "")

    if eff_market == "swap" and leverage and leverage >= 1:
        try:
            _signed_request(
                "POST",
                base_url,
                "/fapi/v1/leverage",
                {"symbol": raw_sym, "leverage": int(leverage)},
                creds["api_key"],
                creds["api_secret"],
                proxy,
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
        proxy,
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
