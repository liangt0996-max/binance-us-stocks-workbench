"""币安美股正股/ETF (/sapi/v1/equity/*) 与美股期权 (/sapi/v1/equity/option/*) SAPI 客户端。

支持:
- HMAC-SHA256 与 Ed25519 (PEM 私钥) 两种官方签名方式
- 按 2026-01-15 规范先 percent-encode query payload 再签名
- 美股正股/ETF: exchangeInfo / tokenized-assets / quote / order place/cancel/cancel-all/open/history/detail / trade history / disclaimer / listenKey / corp-action
- 美股期权: expirations / contracts / exchangeInfo / order place/cancel/cancel-all/open/history/detail / trade history / position / exercisable / exercise / exercise history
- 账户钱包: 资金钱包 (Funding/CARD) 与现货钱包 (Spot/MAIN) USDC 余额查询
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import time
from typing import Any
from urllib.parse import urlencode

import httpx
from tivelo_market_us.rules import (
    normalize_us_symbol,
    validate_binance_equity_order,
    validate_binance_option_order,
)

from app import secrets_store

logger = logging.getLogger(__name__)


class BinanceAPIError(RuntimeError):
    """币安 SAPI 返回的非 2xx 业务或网络错误。"""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: int | None = None,
        payload: Any = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.payload = payload


def _sign_hmac(secret: str, payload: str) -> str:
    return hmac.new(
        secret.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _sign_ed25519(private_key_pem: str, payload: str) -> str:
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    key = load_pem_private_key(private_key_pem.encode("utf-8"), password=None)
    sig = key.sign(payload.encode("utf-8"))
    return base64.b64encode(sig).decode("ascii")


class BinanceEquityClient:
    """币安美股与美股期权同步 HTTP 客户端。"""

    def __init__(
        self,
        *,
        api_key: str = "",
        api_secret: str = "",
        key_type: str = "HMAC",
        base_url: str = "https://api.binance.com",
        timeout: float = 15.0,
        recv_window: int = 5000,
        http_client: httpx.Client | None = None,
    ):
        self.api_key = (api_key or "").strip()
        self.api_secret = (api_secret or "").strip()
        self.key_type = (key_type or "HMAC").strip().upper()
        self.base_url = (base_url or "https://api.binance.com").rstrip("/")
        self.timeout = timeout
        self.recv_window = min(max(int(recv_window), 1000), 60000)
        self._client = http_client

    @property
    def has_api_key(self) -> bool:
        return bool(self.api_key)

    @property
    def has_trade_credentials(self) -> bool:
        return bool(self.api_key and self.api_secret)

    def _sign_payload(self, query_string: str) -> str:
        if not self.api_secret:
            raise BinanceAPIError("未配置币安 API Secret，无法调用签名接口")
        if self.key_type == "ED25519":
            return _sign_ed25519(self.api_secret, query_string)
        return _sign_hmac(self.api_secret, query_string)

    def _build_signed_query(self, params: dict[str, Any]) -> str:
        clean: list[tuple[str, str]] = []
        for k, v in params.items():
            if v is None:
                continue
            if isinstance(v, bool):
                clean.append((k, "true" if v else "false"))
            else:
                clean.append((k, str(v)))
        clean.append(("recvWindow", str(self.recv_window)))
        clean.append(("timestamp", str(int(time.time() * 1000))))
        query_string = urlencode(clean, safe="")
        signature = self._sign_payload(query_string)
        return f"{query_string}&signature={signature}"

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        signed: bool = False,
        require_api_key: bool = True,
    ) -> Any:
        if require_api_key and not self.api_key:
            raise BinanceAPIError("未配置币安 API Key，请先在交易台或设置页配置")

        headers: dict[str, str] = {"Accept": "application/json"}
        if self.api_key:
            headers["X-MBX-APIKEY"] = self.api_key

        url = f"{self.base_url}{path}"
        if signed:
            qs = self._build_signed_query(params or {})
            full_url = f"{url}?{qs}"
        elif params:
            clean = [
                (k, "true" if isinstance(v, bool) and v else "false" if isinstance(v, bool) else str(v))
                for k, v in params.items()
                if v is not None
            ]
            full_url = f"{url}?{urlencode(clean, safe='')}" if clean else url
        else:
            full_url = url

        try:
            if self._client is not None:
                resp = self._client.request(method, full_url, headers=headers, timeout=self.timeout)
            else:
                with httpx.Client(timeout=self.timeout) as client:
                    resp = client.request(method, full_url, headers=headers)
        except httpx.HTTPError as exc:
            raise BinanceAPIError(f"币安 API 请求失败: {exc}") from exc

        text = resp.text.strip()
        if not text:
            if resp.is_success:
                return None
            raise BinanceAPIError(
                f"币安 API HTTP {resp.status_code}",
                status_code=resp.status_code,
            )

        try:
            data = resp.json()
        except ValueError:
            if resp.is_success:
                return text
            raise BinanceAPIError(
                f"币安 API HTTP {resp.status_code}: {text[:200]}",
                status_code=resp.status_code,
            ) from None

        if not resp.is_success:
            err_code = data.get("code") if isinstance(data, dict) else None
            err_msg = data.get("msg") if isinstance(data, dict) else str(data)
            raise BinanceAPIError(
                f"币安 API 错误 ({err_code or resp.status_code}): {err_msg}",
                status_code=resp.status_code,
                code=err_code,
                payload=data,
            )
        return data

    # ================================================================
    # 美股正股 / ETF Market Data (MARKET_DATA, 只需 X-MBX-APIKEY)
    # ================================================================

    def get_exchange_info(self, symbol: str | None = None) -> dict[str, Any]:
        params = {"symbol": normalize_us_symbol(symbol)} if symbol else None
        return self._request("GET", "/sapi/v1/equity/market/exchangeInfo", params=params)

    def get_tokenized_assets(self) -> list[dict[str, Any]]:
        data = self._request("GET", "/sapi/v1/equity/market/tokenized-assets")
        return data if isinstance(data, list) else []

    def get_latest_quote(self, symbol: str) -> dict[str, Any] | None:
        sym = normalize_us_symbol(symbol)
        return self._request("GET", "/sapi/v1/equity/market/quote", params={"symbol": sym})

    # ================================================================
    # 美股正股 / ETF 交易与订单查询 (TRADE / USER_DATA, 需签名)
    # ================================================================

    def place_equity_order(
        self,
        *,
        symbol: str,
        side: str,
        order_type: str,
        price: str | float | None = None,
        quantity: str | float | None = None,
        notional: str | float | None = None,
        quote_asset: str = "USDC",
        time_in_force: str = "DAY",
        trading_session: str | None = None,
        wallet_type: str = "CARD",
        client_order_id: str | None = None,
        tokenize: bool | None = None,
        tokenized_asset_settle_wallet_type: str | None = None,
    ) -> dict[str, Any]:
        params = validate_binance_equity_order(
            symbol=symbol,
            side=side,
            order_type=order_type,
            price=price,
            quantity=quantity,
            notional=notional,
            time_in_force=time_in_force,
            trading_session=trading_session,
        )
        if quote_asset:
            params["quoteAsset"] = quote_asset.strip().upper()
        if wallet_type and params["side"] == "BUY":
            wt = wallet_type.strip().upper()
            if wt in ("CARD", "MAIN"):
                params["walletType"] = wt
        if client_order_id:
            params["clientOrderId"] = client_order_id.strip()
        if tokenize is not None:
            params["tokenize"] = "true" if tokenize else "false"
        if tokenized_asset_settle_wallet_type and params["side"] == "BUY" and tokenize is not False:
            swt = tokenized_asset_settle_wallet_type.strip().upper()
            if swt in ("CARD", "MAIN"):
                params["tokenizedAssetSettleWalletType"] = swt
        return self._request("POST", "/sapi/v1/equity/order/place", params=params, signed=True)

    def cancel_equity_order(self, order_id: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/sapi/v1/equity/order/cancel",
            params={"orderId": order_id.strip()},
            signed=True,
        )

    def cancel_all_equity_orders(self) -> dict[str, Any]:
        return self._request("POST", "/sapi/v1/equity/order/cancel-all", signed=True)

    def get_open_equity_orders(self) -> list[dict[str, Any]]:
        data = self._request("GET", "/sapi/v1/equity/order/open-orders", signed=True)
        return data if isinstance(data, list) else []

    def get_equity_order_history(
        self,
        *,
        start_time: int,
        end_time: int,
        symbol: str | None = None,
        order_type: str | None = None,
        side: str | None = None,
        order_status: str | None = None,
        current: int = 1,
        size: int = 20,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "startTime": int(start_time),
            "endTime": int(end_time),
            "current": max(1, int(current)),
            "size": min(max(1, int(size)), 100),
        }
        if symbol:
            params["symbol"] = normalize_us_symbol(symbol)
        if order_type:
            params["orderType"] = order_type.strip().upper()
        if side:
            params["side"] = side.strip().upper()
        if order_status:
            params["orderStatus"] = order_status.strip().upper()
        return self._request("GET", "/sapi/v1/equity/order/history", params=params, signed=True)

    def get_equity_order_detail(
        self,
        *,
        order_id: str | None = None,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        if not order_id and not client_order_id:
            raise ValueError("order_id 与 client_order_id 至少需要提供一个")
        params: dict[str, Any] = {}
        if order_id:
            params["orderId"] = order_id.strip()
        if client_order_id:
            params["clientOrderId"] = client_order_id.strip()
        return self._request("GET", "/sapi/v1/equity/order/detail", params=params, signed=True)

    def get_equity_trade_history(
        self,
        *,
        start_time: int,
        end_time: int,
        symbol: str | None = None,
        side: str | None = None,
        order_id: str | None = None,
        current: int = 1,
        size: int = 20,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "startTime": int(start_time),
            "endTime": int(end_time),
            "current": max(1, int(current)),
            "size": min(max(1, int(size)), 100),
        }
        if symbol:
            params["symbol"] = normalize_us_symbol(symbol)
        if side:
            params["side"] = side.strip().upper()
        if order_id:
            params["orderId"] = order_id.strip()
        return self._request("GET", "/sapi/v1/equity/trade/history", params=params, signed=True)

    def sign_us_equity_disclaimer(self) -> Any:
        return self._request("POST", "/sapi/v1/equity/account/disclaimer", signed=True)

    def create_listen_key(self) -> dict[str, Any]:
        """创建或续期美股/期权共用用户数据流 listenKey (TTL 1 小时)。"""
        return self._request("POST", "/sapi/v1/equity/listenKey", signed=False)

    def get_corp_action_history(
        self,
        *,
        limit: int = 50,
        last_time: int | None = None,
        last_id: str | None = None,
    ) -> Any:
        params: dict[str, Any] = {"limit": min(max(1, int(limit)), 100)}
        if last_time is not None:
            params["lastTime"] = int(last_time)
        if last_id is not None:
            params["lastId"] = str(last_id)
        return self._request("GET", "/sapi/v1/equity/corp-action/history", params=params, signed=True)

    # ================================================================
    # 美股期权 Market Data & Trading (/sapi/v1/equity/option/*)
    # ================================================================

    def get_option_expirations(self, underlying_symbol: str) -> list[dict[str, Any]]:
        data = self._request(
            "GET",
            "/sapi/v1/equity/option/market/expirations",
            params={"underlyingSymbol": normalize_us_symbol(underlying_symbol)},
        )
        return data if isinstance(data, list) else []

    def get_option_contracts(
        self,
        underlying_symbol: str,
        expiration_date: str,
        *,
        root_symbol: str | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "underlyingSymbol": normalize_us_symbol(underlying_symbol),
            "expirationDate": expiration_date.strip(),
        }
        if root_symbol:
            params["rootSymbol"] = normalize_us_symbol(root_symbol)
        data = self._request("GET", "/sapi/v1/equity/option/market/contracts", params=params)
        return data if isinstance(data, list) else []

    def get_option_exchange_info(self, symbol: str) -> dict[str, Any]:
        return self._request(
            "GET",
            "/sapi/v1/equity/option/market/exchangeInfo",
            params={"symbol": normalize_us_symbol(symbol)},
        )

    def place_option_order(
        self,
        *,
        symbol: str,
        side: str,
        quantity: int | str,
        price: str | float,
        position_intent: str | None = None,
        wallet_type: str = "CARD",
        client_order_id: str | None = None,
        strike_price: str | float | None = None,
        contract_type: str | None = None,
    ) -> dict[str, Any]:
        params = validate_binance_option_order(
            symbol=symbol,
            side=side,
            quantity=quantity,
            price=price,
            position_intent=position_intent,
            strike_price=strike_price,
            contract_type=contract_type,
        )
        if wallet_type:
            wt = wallet_type.strip().upper()
            if wt in ("CARD", "MAIN"):
                params["walletType"] = wt
        if client_order_id:
            params["clientOrderId"] = client_order_id.strip()
        return self._request("POST", "/sapi/v1/equity/option/order/place", params=params, signed=True)

    def cancel_option_order(self, order_id: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/sapi/v1/equity/option/order/cancel",
            params={"orderId": order_id.strip()},
            signed=True,
        )

    def cancel_all_option_orders(self) -> dict[str, Any]:
        return self._request("POST", "/sapi/v1/equity/option/order/cancel-all", signed=True)

    def submit_option_exercise(
        self,
        *,
        symbol: str,
        quantity: int,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        if int(quantity) < 1:
            raise ValueError("行权数量必须大于等于 1")
        params: dict[str, Any] = {
            "symbol": normalize_us_symbol(symbol),
            "quantity": str(int(quantity)),
            "quoteAsset": "USDC",
        }
        if client_order_id:
            params["clientOrderId"] = client_order_id.strip()
        return self._request("POST", "/sapi/v1/equity/option/exercise", params=params, signed=True)

    def get_open_option_orders(self) -> list[dict[str, Any]]:
        data = self._request("GET", "/sapi/v1/equity/option/order/open-orders", signed=True)
        return data if isinstance(data, list) else []

    def get_option_order_history(
        self,
        *,
        start_time: int,
        end_time: int,
        underlying_symbol: str | None = None,
        side: str | None = None,
        order_status: str | None = None,
        current: int = 1,
        size: int = 20,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "startTime": int(start_time),
            "endTime": int(end_time),
            "current": max(1, int(current)),
            "size": min(max(1, int(size)), 100),
        }
        if underlying_symbol:
            params["underlyingSymbol"] = normalize_us_symbol(underlying_symbol)
        if side:
            params["side"] = side.strip().upper()
        if order_status:
            params["orderStatus"] = order_status.strip().upper()
        return self._request("GET", "/sapi/v1/equity/option/order/history", params=params, signed=True)

    def get_option_positions(self) -> list[dict[str, Any]]:
        data = self._request("GET", "/sapi/v1/equity/option/position", signed=True)
        return data if isinstance(data, list) else []

    def get_exercisable_options(self) -> list[dict[str, Any]]:
        data = self._request("GET", "/sapi/v1/equity/option/exercisable", signed=True)
        return data if isinstance(data, list) else []

    # ================================================================
    # 账户钱包余额辅助 (Spot MAIN + Funding CARD 的 USDC/USDT)
    # ================================================================

    def get_wallet_balances(self, assets: tuple[str, ...] = ("USDC", "USDT", "BNB")) -> dict[str, Any]:
        """汇总资金钱包 (CARD) 与现货钱包 (MAIN) 的可用余额，单侧失败不阻断。"""
        result: dict[str, Any] = {"funding": {}, "spot": {}, "errors": []}
        try:
            funding_rows = self._request(
                "POST", "/sapi/v1/asset/get-funding-asset", params={}, signed=True
            )
            if isinstance(funding_rows, list):
                for row in funding_rows:
                    asset = str(row.get("asset", "")).upper()
                    if asset in assets:
                        result["funding"][asset] = {
                            "free": str(row.get("free", "0")),
                            "locked": str(row.get("locked", "0")),
                            "freeze": str(row.get("freeze", "0")),
                        }
        except BinanceAPIError as exc:
            result["errors"].append(f"funding: {exc}")

        try:
            spot_rows = self._request(
                "POST", "/sapi/v3/asset/getUserAsset", params={}, signed=True
            )
            if isinstance(spot_rows, list):
                for row in spot_rows:
                    asset = str(row.get("asset", "")).upper()
                    if asset in assets:
                        result["spot"][asset] = {
                            "free": str(row.get("free", "0")),
                            "locked": str(row.get("locked", "0")),
                        }
        except BinanceAPIError as exc:
            result["errors"].append(f"spot: {exc}")

        return result

    def get_equity_positions(self, lookback_days: int = 90) -> list[dict[str, Any]]:
        """聚合美股正股持仓:
        1) 优先读取资金/现货钱包中的代币化美股资产 (通过 /market/tokenized-assets 映射 underlyingEquitySymbol);
        2) 结合近 N 天成交记录估算净持仓股数与加权持仓均价。
        """
        if not self.has_trade_credentials:
            return []

        tokenized_map: dict[str, str] = {}
        try:
            for item in self.get_tokenized_assets():
                code = str(item.get("assetCode", "")).upper()
                underlying = str(item.get("underlyingEquitySymbol", "")).upper()
                if code and underlying:
                    tokenized_map[code] = underlying
        except BinanceAPIError:
            pass

        holdings: dict[str, dict[str, float]] = {}

        # 1. 从资金钱包和现货钱包提取代币化股票持仓
        for endpoint in ("/sapi/v1/asset/get-funding-asset", "/sapi/v3/asset/getUserAsset"):
            try:
                rows = self._request("POST", endpoint, params={}, signed=True)
                if isinstance(rows, list):
                    for r in rows:
                        code = str(r.get("asset", "")).upper()
                        underlying = tokenized_map.get(code)
                        if not underlying:
                            continue
                        free_q = float(r.get("free", 0) or 0)
                        locked_q = float(r.get("locked", 0) or 0)
                        total_q = free_q + locked_q
                        if total_q > 0:
                            entry = holdings.setdefault(underlying, {"qty": 0.0, "cost_total": 0.0, "buy_qty": 0.0})
                            entry["qty"] += total_q
            except BinanceAPIError:
                pass

        # 2. 用近期成交记录估算持仓均价 (若钱包无代币化映射，也从净成交推导持仓)
        end_ms = int(time.time() * 1000)
        start_ms = end_ms - lookback_days * 86400 * 1000
        trade_net: dict[str, dict[str, float]] = {}
        try:
            res = self.get_equity_trade_history(start_time=start_ms, end_time=end_ms, current=1, size=100)
            for t in (res or {}).get("rows") or []:
                sym = normalize_us_symbol(str(t.get("symbol", "")))
                if not sym:
                    continue
                qty = float(t.get("qty", 0) or 0)
                price = float(t.get("price", 0) or 0)
                side = str(t.get("side", "")).upper()
                rec = trade_net.setdefault(sym, {"qty": 0.0, "cost_total": 0.0, "buy_qty": 0.0})
                if side == "BUY":
                    rec["qty"] += qty
                    rec["cost_total"] += qty * price
                    rec["buy_qty"] += qty
                elif side == "SELL":
                    rec["qty"] -= qty
        except BinanceAPIError:
            pass

        for sym, rec in trade_net.items():
            if sym in holdings:
                holdings[sym]["cost_total"] = rec["cost_total"]
                holdings[sym]["buy_qty"] = rec["buy_qty"]
            elif rec["qty"] > 1e-8:
                holdings[sym] = rec

        out: list[dict[str, Any]] = []
        for sym, rec in sorted(holdings.items()):
            qty = round(rec["qty"], 6)
            if qty <= 0:
                continue
            avg_cost = round(rec["cost_total"] / rec["buy_qty"], 4) if rec["buy_qty"] > 0 else None
            out.append({
                "symbol": sym,
                "quantity": qty,
                "avg_cost": avg_cost,
            })
        return out


def get_binance_client() -> BinanceEquityClient:
    """按当前 secrets_store 配置构造币安美股/期权客户端。"""
    return BinanceEquityClient(
        api_key=secrets_store.get_binance_api_key(),
        api_secret=secrets_store.get_binance_api_secret(),
        key_type=secrets_store.get_binance_key_type(),
        base_url=secrets_store.get_binance_base_url(),
    )
