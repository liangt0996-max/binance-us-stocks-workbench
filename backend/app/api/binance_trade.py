"""币安美股正股/ETF & 美股期权实盘交易 API (/api/binance/*)。

提供:
- 凭据管理与连通性测试 (/config, /config/test)
- 美股市场时钟与 24×5 交易时段 (/market/status)
- 标的搜索、实时融合报价、美股四大核心宽基 ETF 报价 (/market/symbols, /market/quote/{symbol}, /market/indices)
- 正股/ETF 下单、撤单、一键全撤、挂单、历史订单、成交记录 (/equity/*)
- 期权到期日、融合 T 型期权链 (币安合约 + yfinance 实时报价/IV/OI)、期权下单、撤单、持仓、可行权列表与行权 (/options/*)
- 资金/现货钱包 USDC 余额查询 (/account/balances) 与免责声明签署 (/account/disclaimer)
"""
from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from tivelo_market_us.calendar import is_us_trading_day
from tivelo_market_us.market_time import current_us_session, us_now
from tivelo_market_us.rules import US_CORE_INDEX_NAMES, US_CORE_INDEX_SYMBOLS, normalize_us_symbol

from app import secrets_store
from app.binance_equity import BinanceAPIError, get_binance_client
from app.data_providers.us_market_provider import DEFAULT_US_UNIVERSE, USMarketProvider

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/binance", tags=["binance-us-stocks"])

_SESSION_LABELS: dict[str, str] = {
    "PRE_MARKET": "盘前交易 (04:00-09:30 ET)",
    "RTH": "常规交易 (09:30-16:00 ET)",
    "AFTER_HOURS": "盘后交易 (16:00-20:00 ET)",
    "OVERNIGHT": "24×5 夜盘 (20:00-04:00 ET)",
    "CLOSED": "休市",
}


def _raise_binance(exc: Exception) -> None:
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if isinstance(exc, BinanceAPIError):
        status = exc.status_code if exc.status_code and 400 <= exc.status_code < 600 else 502
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    raise HTTPException(status_code=500, detail=str(exc)) from exc


# ================================================================
# 请求模型
# ================================================================

class BinanceConfigRequest(BaseModel):
    api_key: str | None = None
    api_secret: str | None = None
    key_type: str | None = Field(default=None, description="HMAC 或 ED25519")
    base_url: str | None = Field(default=None, description="默认 https://api.binance.com")


class PlaceEquityOrderRequest(BaseModel):
    symbol: str
    side: str = Field(..., description="BUY / SELL")
    order_type: str = Field(..., description="LIMIT / MARKET")
    price: str | float | None = None
    quantity: str | float | None = None
    notional: str | float | None = None
    quote_asset: str = "USDC"
    time_in_force: str = "DAY"
    trading_session: str | None = None
    wallet_type: str = "CARD"
    client_order_id: str | None = None
    tokenize: bool | None = None
    tokenized_asset_settle_wallet_type: str | None = None


class CancelOrderRequest(BaseModel):
    order_id: str


class PlaceOptionOrderRequest(BaseModel):
    symbol: str = Field(..., description="OCC 合约代码，如 NVDA260930C00100000")
    side: str = Field(..., description="BUY / SELL")
    quantity: int = Field(..., ge=1)
    price: str | float
    position_intent: str | None = Field(
        default=None,
        description="BUY_TO_OPEN / SELL_TO_CLOSE / SELL_TO_OPEN / BUY_TO_CLOSE",
    )
    wallet_type: str = "CARD"
    client_order_id: str | None = None
    strike_price: str | float | None = None
    contract_type: str | None = None


class ExerciseOptionRequest(BaseModel):
    symbol: str
    quantity: int = Field(..., ge=1)
    client_order_id: str | None = None


# ================================================================
# 凭据配置与市场状态
# ================================================================

@router.get("/config")
def get_config() -> dict[str, Any]:
    api_key = secrets_store.get_binance_api_key()
    api_secret = secrets_store.get_binance_api_secret()
    return {
        "configured": bool(api_key),
        "trade_ready": bool(api_key and api_secret),
        "api_key_masked": secrets_store.mask(api_key),
        "has_secret": bool(api_secret),
        "key_type": secrets_store.get_binance_key_type(),
        "base_url": secrets_store.get_binance_base_url(),
    }


@router.post("/config")
def save_config(req: BinanceConfigRequest) -> dict[str, Any]:
    secrets_store.set_binance_credentials(
        api_key=req.api_key,
        api_secret=req.api_secret,
        key_type=req.key_type,
        base_url=req.base_url,
    )
    return {"status": "ok", **get_config()}


@router.post("/config/test")
def test_connection() -> dict[str, Any]:
    client = get_binance_client()
    if not client.has_api_key:
        return {"ok": False, "message": "未配置币安 API Key"}
    try:
        info = client.get_exchange_info(symbol="AAPL")
        symbols = (info or {}).get("symbols") or []
        return {
            "ok": True,
            "message": "币安美股 SAPI 连接正常",
            "sample_symbol": symbols[0] if symbols else None,
            "trade_ready": client.has_trade_credentials,
        }
    except BinanceAPIError as exc:
        return {"ok": False, "message": str(exc), "code": exc.code}


@router.get("/market/status")
def market_status() -> dict[str, Any]:
    now = us_now()
    session = current_us_session(now)
    trading_day_flag = is_us_trading_day(now.date())
    client = get_binance_client()
    return {
        "timezone": "America/New_York",
        "eastern_time": now.strftime("%Y-%m-%d %H:%M:%S %Z"),
        "trade_date": now.date().isoformat(),
        "is_trading_day": trading_day_flag,
        "session": session,
        "session_label": _SESSION_LABELS.get(session, session),
        "binance_configured": client.has_api_key,
        "binance_trade_ready": client.has_trade_credentials,
    }


# ================================================================
# 标的搜索与实时行情 (币安 + yfinance 融合)
# ================================================================

@router.get("/market/symbols")
def list_symbols(
    q: str = Query("", description="按 Ticker 或名称过滤"),
    limit: int = Query(50, ge=1, le=500),
) -> dict[str, Any]:
    q_up = q.strip().upper()
    client = get_binance_client()
    default_names = {r["symbol"]: r["name"] for r in DEFAULT_US_UNIVERSE}

    if client.has_api_key:
        try:
            info = client.get_exchange_info(symbol=q_up if len(q_up) >= 1 and q_up.isalpha() and limit == 1 else None)
            rows = (info or {}).get("symbols") or []
            matched = []
            for item in rows:
                sym = str(item.get("symbol", "")).upper()
                name = default_names.get(sym, sym)
                if not q_up or q_up in sym or q_up in name.upper():
                    matched.append({
                        "symbol": sym,
                        "name": name,
                        "tradability": item.get("tradability", "BUY_SELL"),
                        "fractionable": bool(item.get("fractionable", False)),
                        "fractionableEh": bool(item.get("fractionableEh", False)),
                        "overnightSupported": bool(item.get("overnightSupported", False)),
                        "extendedSession": bool(item.get("extendedSession", False)),
                        "minNotional": item.get("minNotional"),
                        "maxNotional": item.get("maxNotional"),
                        "stepSize": item.get("stepSize"),
                    })
                    if len(matched) >= limit:
                        break
            return {"source": "binance", "total": len(matched), "symbols": matched}
        except BinanceAPIError as exc:
            logger.warning("Binance exchangeInfo failed, fallback to default universe: %s", exc)

    matched = [
        {
            "symbol": r["symbol"],
            "name": r["name"],
            "asset_type": r["asset_type"],
            "tradability": "BUY_SELL",
            "fractionable": True,
            "overnightSupported": True,
            "extendedSession": True,
        }
        for r in DEFAULT_US_UNIVERSE
        if not q_up or q_up in r["symbol"] or q_up in r["name"].upper()
    ][:limit]
    return {"source": "default_universe", "total": len(matched), "symbols": matched}


@router.get("/market/quote/{symbol}")
def get_quote(symbol: str) -> dict[str, Any]:
    sym = normalize_us_symbol(symbol)
    provider = USMarketProvider()
    rows = provider.get_realtime([sym])
    quote = rows[0] if rows else {"symbol": sym}

    # 若币安已配置，附带该标的交易规则
    client = get_binance_client()
    rules = None
    if client.has_api_key:
        try:
            info = client.get_exchange_info(symbol=sym)
            syms = (info or {}).get("symbols") or []
            if syms:
                rules = syms[0]
        except BinanceAPIError:
            pass
    return {"quote": quote, "rules": rules}


@router.get("/market/indices")
def get_us_indices() -> dict[str, Any]:
    provider = USMarketProvider()
    rows = provider.get_realtime(list(US_CORE_INDEX_SYMBOLS))
    for row in rows:
        row["name"] = US_CORE_INDEX_NAMES.get(row["symbol"], row["symbol"])
    return {"indices": rows}


# ================================================================
# 美股正股 / ETF 实盘交易
# ================================================================

@router.post("/equity/order")
def place_equity_order(req: PlaceEquityOrderRequest) -> dict[str, Any]:
    client = get_binance_client()
    try:
        return client.place_equity_order(
            symbol=req.symbol,
            side=req.side,
            order_type=req.order_type,
            price=req.price,
            quantity=req.quantity,
            notional=req.notional,
            quote_asset=req.quote_asset,
            time_in_force=req.time_in_force,
            trading_session=req.trading_session,
            wallet_type=req.wallet_type,
            client_order_id=req.client_order_id,
            tokenize=req.tokenize,
            tokenized_asset_settle_wallet_type=req.tokenized_asset_settle_wallet_type,
        )
    except Exception as exc:  # noqa: BLE001
        _raise_binance(exc)
        return {}


@router.post("/equity/order/cancel")
def cancel_equity_order(req: CancelOrderRequest) -> dict[str, Any]:
    client = get_binance_client()
    try:
        return client.cancel_equity_order(req.order_id)
    except Exception as exc:  # noqa: BLE001
        _raise_binance(exc)
        return {}


@router.post("/equity/order/cancel-all")
def cancel_all_equity_orders() -> dict[str, Any]:
    client = get_binance_client()
    try:
        return client.cancel_all_equity_orders()
    except Exception as exc:  # noqa: BLE001
        _raise_binance(exc)
        return {}


@router.get("/equity/orders/open")
def get_open_equity_orders() -> dict[str, Any]:
    client = get_binance_client()
    if not client.has_trade_credentials:
        return {"orders": [], "configured": False}
    try:
        return {"orders": client.get_open_equity_orders(), "configured": True}
    except Exception as exc:  # noqa: BLE001
        _raise_binance(exc)
        return {}


@router.get("/equity/orders/history")
def get_equity_order_history(
    days: int = Query(30, ge=1, le=180),
    symbol: str | None = None,
    side: str | None = None,
    order_type: str | None = None,
    order_status: str | None = None,
    current: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    client = get_binance_client()
    if not client.has_trade_credentials:
        return {"total": 0, "page": current, "size": size, "rows": [], "configured": False}
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - int(timedelta(days=days).total_seconds() * 1000)
    try:
        res = client.get_equity_order_history(
            start_time=start_ms,
            end_time=end_ms,
            symbol=symbol,
            side=side,
            order_type=order_type,
            order_status=order_status,
            current=current,
            size=size,
        )
        return {**(res if isinstance(res, dict) else {"rows": []}), "configured": True}
    except Exception as exc:  # noqa: BLE001
        _raise_binance(exc)
        return {}


@router.get("/equity/trades")
def get_equity_trades(
    days: int = Query(30, ge=1, le=180),
    symbol: str | None = None,
    side: str | None = None,
    current: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    client = get_binance_client()
    if not client.has_trade_credentials:
        return {"total": 0, "page": current, "size": size, "rows": [], "configured": False}
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - int(timedelta(days=days).total_seconds() * 1000)
    try:
        res = client.get_equity_trade_history(
            start_time=start_ms,
            end_time=end_ms,
            symbol=symbol,
            side=side,
            current=current,
            size=size,
        )
        return {**(res if isinstance(res, dict) else {"rows": []}), "configured": True}
    except Exception as exc:  # noqa: BLE001
        _raise_binance(exc)
        return {}


# ================================================================
# 美股期权 (/sapi/v1/equity/option/* + yfinance 实时期权报价)
# ================================================================

@router.get("/options/expirations/{symbol}")
def get_option_expirations(symbol: str) -> dict[str, Any]:
    sym = normalize_us_symbol(symbol)
    client = get_binance_client()
    if client.has_api_key:
        try:
            exps = client.get_option_expirations(sym)
            return {"symbol": sym, "source": "binance", "expirations": exps}
        except BinanceAPIError as exc:
            logger.warning("Binance option expirations failed for %s, fallback to yfinance: %s", sym, exc)

    # 免 Key 降级: 从 yfinance 读取到期日
    try:
        import yfinance as yf
        dates = list(yf.Ticker(sym).options or [])
        return {
            "symbol": sym,
            "source": "yfinance",
            "expirations": [{"expirationDate": d, "rootSymbol": sym} for d in dates],
        }
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"获取 {sym} 期权到期日失败: {exc}") from exc


@router.get("/options/chain/{symbol}")
def get_option_chain(
    symbol: str,
    expiration: str = Query(..., description="到期日 YYYY-MM-DD"),
    root_symbol: str | None = Query(None),
) -> dict[str, Any]:
    """融合币安可交易期权合约与 yfinance 实时报价/IV/成交量/OI，输出 T 型期权链。"""
    sym = normalize_us_symbol(symbol)
    provider = USMarketProvider()
    yf_quotes = provider.get_option_chain_quotes(sym, expiration)

    client = get_binance_client()
    contracts: list[dict[str, Any]] = []
    source = "yfinance"
    if client.has_api_key:
        try:
            contracts = client.get_option_contracts(sym, expiration, root_symbol=root_symbol)
            source = "binance+yfinance"
        except BinanceAPIError as exc:
            logger.warning("Binance option contracts failed for %s %s: %s", sym, expiration, exc)

    # 组织为按行权价排序的 T 型链 [{strike, call, put}]
    by_strike: dict[float, dict[str, Any]] = {}
    if contracts:
        for c in contracts:
            strike = float(c.get("strikePrice", 0))
            ctype = str(c.get("contractType", "CALL")).upper()
            occ = str(c.get("symbol", "")).upper()
            q = yf_quotes.get(occ, {})
            merged = {
                **c,
                "lastPrice": q.get("lastPrice"),
                "bid": q.get("bid"),
                "ask": q.get("ask"),
                "volume": q.get("volume", 0),
                "openInterest": q.get("openInterest", 0),
                "impliedVolatility": q.get("impliedVolatility"),
                "inTheMoney": q.get("inTheMoney", False),
            }
            bucket = by_strike.setdefault(strike, {"strike": strike, "call": None, "put": None})
            bucket["call" if ctype == "CALL" else "put"] = merged
    else:
        for occ, q in yf_quotes.items():
            strike = float(q.get("strike") or 0)
            ctype = q.get("contractType", "CALL")
            merged = {
                "symbol": occ,
                "contractType": ctype,
                "strikePrice": str(strike),
                "multiplier": "100",
                "contractSize": 100,
                "expirationDate": expiration,
                "status": "OPEN_CLOSE",
                **q,
            }
            bucket = by_strike.setdefault(strike, {"strike": strike, "call": None, "put": None})
            bucket["call" if ctype == "CALL" else "put"] = merged

    rows = [by_strike[k] for k in sorted(by_strike.keys())]
    return {
        "symbol": sym,
        "expiration": expiration,
        "source": source,
        "count": len(rows),
        "chain": rows,
    }


@router.post("/options/order")
def place_option_order(req: PlaceOptionOrderRequest) -> dict[str, Any]:
    client = get_binance_client()
    try:
        return client.place_option_order(
            symbol=req.symbol,
            side=req.side,
            quantity=req.quantity,
            price=req.price,
            position_intent=req.position_intent,
            wallet_type=req.wallet_type,
            client_order_id=req.client_order_id,
            strike_price=req.strike_price,
            contract_type=req.contract_type,
        )
    except Exception as exc:  # noqa: BLE001
        _raise_binance(exc)
        return {}


@router.post("/options/order/cancel")
def cancel_option_order(req: CancelOrderRequest) -> dict[str, Any]:
    client = get_binance_client()
    try:
        return client.cancel_option_order(req.order_id)
    except Exception as exc:  # noqa: BLE001
        _raise_binance(exc)
        return {}


@router.post("/options/exercise")
def submit_option_exercise(req: ExerciseOptionRequest) -> dict[str, Any]:
    client = get_binance_client()
    try:
        return client.submit_option_exercise(
            symbol=req.symbol,
            quantity=req.quantity,
            client_order_id=req.client_order_id,
        )
    except Exception as exc:  # noqa: BLE001
        _raise_binance(exc)
        return {}


@router.get("/options/positions")
def get_option_positions() -> dict[str, Any]:
    client = get_binance_client()
    if not client.has_trade_credentials:
        return {"positions": [], "configured": False}
    try:
        return {"positions": client.get_option_positions(), "configured": True}
    except Exception as exc:  # noqa: BLE001
        _raise_binance(exc)
        return {}


@router.get("/options/exercisable")
def get_exercisable_options() -> dict[str, Any]:
    client = get_binance_client()
    if not client.has_trade_credentials:
        return {"positions": [], "configured": False}
    try:
        return {"positions": client.get_exercisable_options(), "configured": True}
    except Exception as exc:  # noqa: BLE001
        _raise_binance(exc)
        return {}


@router.get("/options/orders/open")
def get_open_option_orders() -> dict[str, Any]:
    client = get_binance_client()
    if not client.has_trade_credentials:
        return {"orders": [], "configured": False}
    try:
        return {"orders": client.get_open_option_orders(), "configured": True}
    except Exception as exc:  # noqa: BLE001
        _raise_binance(exc)
        return {}


@router.get("/options/orders/history")
def get_option_order_history(
    days: int = Query(30, ge=1, le=180),
    underlying_symbol: str | None = None,
    side: str | None = None,
    current: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    client = get_binance_client()
    if not client.has_trade_credentials:
        return {"total": 0, "page": current, "size": size, "rows": [], "configured": False}
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - int(timedelta(days=days).total_seconds() * 1000)
    try:
        res = client.get_option_order_history(
            start_time=start_ms,
            end_time=end_ms,
            underlying_symbol=underlying_symbol,
            side=side,
            current=current,
            size=size,
        )
        return {**(res if isinstance(res, dict) else {"rows": []}), "configured": True}
    except Exception as exc:  # noqa: BLE001
        _raise_binance(exc)
        return {}


# ================================================================
# 账户余额与免责声明
# ================================================================

@router.get("/account/balances")
def get_wallet_balances() -> dict[str, Any]:
    client = get_binance_client()
    if not client.has_trade_credentials:
        return {"funding": {}, "spot": {}, "configured": False}
    return {**client.get_wallet_balances(), "configured": True}


@router.post("/account/disclaimer")
def sign_disclaimer() -> dict[str, Any]:
    client = get_binance_client()
    try:
        res = client.sign_us_equity_disclaimer()
        return {"status": "ok", "result": res}
    except Exception as exc:  # noqa: BLE001
        _raise_binance(exc)
        return {}
