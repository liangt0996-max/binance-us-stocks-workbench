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

import asyncio
import json
import logging
import time
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse
from tivelo_market_us.calendar import is_us_trading_day
from tivelo_market_us.market_time import current_us_session, us_now
from tivelo_market_us.rules import US_CORE_INDEX_NAMES, US_CORE_INDEX_SYMBOLS, normalize_us_symbol

from app import secrets_store
from app.binance_equity import BinanceAPIError, get_binance_client
from app.binance_equity.auto_executor import (
    AutoTradeSignalRequest,
    execute_strategy_signal,
    get_auto_trade_config,
    get_auto_trade_logs,
    update_auto_trade_config,
)
from app.binance_equity.live_hub import live_hub
from app.data_providers.us_market_provider import DEFAULT_US_UNIVERSE, USMarketProvider
from app.services.us_sync import get_us_sync_status, sync_us_universe_to_repo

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
        "tokenized_24x7_open": True,
        "tokenized_session_label": "币安美股代币 24×7 交易中",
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


# ================================================================
# 第一批补齐: 美股 11 大行业 ETF / 美股财务摘要 / 一键同步到本地回测仓库
# ================================================================

@router.get("/market/sectors")
def get_us_sectors() -> dict[str, Any]:
    """美股 11 大 GICS 行业 SPDR ETF 实时轮动数据。"""
    provider = USMarketProvider()
    return {"sectors": provider.get_sector_etf_quotes()}


@router.get("/market/regime")
def get_us_regime(request: Request, history_days: int = Query(45, ge=10, le=250)) -> dict[str, Any]:
    """美股市场周期与宽度 (VIX + 宽基 + 11 大 GICS 板块 + 本地池 MA20/MA50 宽度)。"""
    from app.services.us_regime import get_us_market_regime
    repo = getattr(request.app.state, "repo", None)
    return get_us_market_regime(repo=repo, history_days=history_days)


@router.get("/market/recap")
def get_us_recap(request: Request) -> dict[str, Any]:
    """美股结构化盘后/实时复盘摘要与 Markdown 简报。"""
    from app.services.us_scanner import build_us_market_recap
    repo = getattr(request.app.state, "repo", None)
    return build_us_market_recap(repo=repo)


@router.get("/scanner/movers")
def get_us_movers(
    preset: str = Query("core"),
    sort_by: str = Query("gainers"),
    limit: int = Query(30, ge=5, le=100),
) -> dict[str, Any]:
    """美股盘前/盘中异动与跳空扫描（支持 preset=crypto/crypto_majors/crypto_all 切入加密货币 24/7 扫描）。"""
    from app.services.us_scanner import scan_us_movers
    return scan_us_movers(preset=preset, sort_by=sort_by, limit=limit)


@router.get("/scanner/crypto-movers")
def get_crypto_movers(
    universe: str = Query("top60"),
    sort_by: str = Query("gainers"),
    limit: int = Query(30, ge=5, le=100),
) -> dict[str, Any]:
    """加密货币 USDT 永续合约 24/7 实时异动扫描 (gainers/losers/volatility/abs_move/active)。"""
    from app.services.us_scanner import scan_crypto_movers
    return scan_crypto_movers(universe=universe, sort_by=sort_by, limit=limit)


@router.get("/scanner/options/{symbol}")
def get_us_options_radar(
    symbol: str,
    expiration: str | None = Query(None),
) -> dict[str, Any]:
    """美股期权异动雷达 (Max Pain / Put-Call Ratio / ATM IV / Expected Move / Unusual Contracts)。"""
    from app.services.us_scanner import analyze_us_options_activity
    return analyze_us_options_activity(symbol, expiration=expiration)


@router.get("/financials/{symbol}")
def get_us_financials(symbol: str) -> dict[str, Any]:
    """美股核心估值指标与近 4 期季报三表摘要。"""
    provider = USMarketProvider()
    return provider.get_financials(symbol)


@router.get("/data/presets")
def get_us_data_presets() -> dict[str, Any]:
    """可选美股分层标的池清单 (core / nasdaq100 / sp500_top)。"""
    from app.data_providers.us_universes import list_us_presets
    return {"presets": list_us_presets()}


class USSyncRequest(BaseModel):
    symbols: list[str] | None = None
    preset: str = Field(default="core")
    days: int = Field(default=365, ge=30, le=3650)
    include_minute: bool = True
    minute_freq: str = Field(default="5m")


@router.post("/data/sync")
def trigger_us_sync(request: Request, req: USSyncRequest | None = None) -> dict[str, Any]:
    """一键同步美股分层标的池/指定标的日 K、复权因子、分钟线、维表与技术指标到本地 Parquet 仓库。"""
    repo = getattr(request.app.state, "repo", None)
    if repo is None:
        raise HTTPException(status_code=503, detail="本地行情仓库尚未初始化")
    body = req or USSyncRequest()
    return sync_us_universe_to_repo(
        repo,
        symbols=body.symbols,
        preset=body.preset,
        days=body.days,
        include_minute=body.include_minute,
        minute_freq=body.minute_freq,
    )


@router.get("/data/sync/status")
def us_sync_status() -> dict[str, Any]:
    return get_us_sync_status()


# ================================================================
# 第二批补齐: 美股正股持仓 & 实时浮盈亏 / WebSocket -> SSE 实时推送流
# ================================================================

@router.get("/equity/positions")
def get_equity_positions() -> dict[str, Any]:
    """聚合美股正股持仓并融合实时报价计算市值与浮盈亏。"""
    client = get_binance_client()
    if not client.has_trade_credentials:
        return {"positions": [], "configured": False}
    raw_positions = client.get_equity_positions()
    if not raw_positions:
        return {"positions": [], "configured": True}

    provider = USMarketProvider()
    syms = [p["symbol"] for p in raw_positions]
    quote_map = {q["symbol"]: q for q in provider.get_realtime(syms)}

    enriched = []
    for p in raw_positions:
        q = quote_map.get(p["symbol"], {})
        last_price = q.get("last_price")
        qty = float(p["quantity"])
        avg_cost = p.get("avg_cost")
        market_value = round(qty * last_price, 2) if last_price is not None else None
        unrealized_pnl = (
            round(qty * (last_price - avg_cost), 2)
            if last_price is not None and avg_cost is not None
            else None
        )
        pnl_pct = (
            round((last_price - avg_cost) / avg_cost * 100.0, 2)
            if last_price is not None and avg_cost and avg_cost > 0
            else None
        )
        enriched.append({
            **p,
            "last_price": last_price,
            "change_pct": q.get("change_pct"),
            "market_value": market_value,
            "unrealized_pnl": unrealized_pnl,
            "pnl_pct": pnl_pct,
        })
    return {"positions": enriched, "configured": True}


@router.get("/stream")
async def binance_event_stream(request: Request):
    """SSE 实时事件流: 推送币安美股/期权 WebSocket 订单回报与美东市场心跳。"""
    q = live_hub.subscribe()

    async def event_generator():
        try:
            yield {
                "event": "heartbeat",
                "data": json.dumps(live_hub.heartbeat_payload(), ensure_ascii=False),
            }
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield {
                        "event": msg.get("event", "message"),
                        "data": json.dumps(msg, ensure_ascii=False),
                    }
                except asyncio.TimeoutError:
                    yield {
                        "event": "heartbeat",
                        "data": json.dumps(live_hub.heartbeat_payload(), ensure_ascii=False),
                    }
        finally:
            live_hub.unsubscribe(q)

    return EventSourceResponse(event_generator())


# ================================================================
# 第三批补齐: 策略信号 -> 币安实盘自动跟单执行 (带风控限额与审计日志)
# ================================================================

class AutoTradeConfigPatch(BaseModel):
    enabled: bool | None = None
    dry_run: bool | None = None
    max_order_notional_usd: float | None = Field(default=None, ge=1.0, le=1_000_000.0)
    max_daily_orders: int | None = Field(default=None, ge=1, le=500)
    max_daily_notional_usd: float | None = Field(default=None, ge=1.0, le=10_000_000.0)
    default_order_type: str | None = None
    default_trading_session: str | None = None
    default_wallet_type: str | None = None
    tokenize: bool | None = None
    allowed_symbols: list[str] | None = None
    blocked_symbols: list[str] | None = None


@router.get("/auto-trade/config")
def api_get_auto_trade_config() -> dict[str, Any]:
    return {"config": get_auto_trade_config()}


@router.post("/auto-trade/config")
def api_update_auto_trade_config(patch: AutoTradeConfigPatch) -> dict[str, Any]:
    cfg = update_auto_trade_config(patch.model_dump(exclude_none=True))
    return {"status": "ok", "config": cfg}


@router.post("/auto-trade/trigger")
def api_trigger_auto_trade(req: AutoTradeSignalRequest) -> dict[str, Any]:
    return execute_strategy_signal(req)


@router.get("/auto-trade/logs")
def api_get_auto_trade_logs(limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
    return {"logs": get_auto_trade_logs(limit=limit)}



# ================================================================
# 币安 24×7 美股代币标的池 & 自研 Python 策略 / 回测框架导入
# ================================================================

from app.binance_equity.tokenized_universe import get_tokenized_universe
from app.binance_equity.us_backtest_hub import (
    DEFAULT_US_BACKTEST_TEMPLATE,
    delete_us_framework,
    get_us_framework,
    import_us_framework,
    list_us_frameworks,
    run_us_framework_backtest,
)
from app.binance_equity.us_strategy_hub import (
    DEFAULT_US_STRATEGY_TEMPLATE,
    delete_us_strategy,
    get_us_strategy,
    import_us_strategy,
    list_us_strategies,
    run_us_strategy,
)


class ImportPythonCodeRequest(BaseModel):
    code: str
    filename: str | None = None


class RunUSStrategyRequest(BaseModel):
    params: dict[str, Any] | None = None
    symbols: list[str] | None = None
    days: int = Field(default=60, ge=15, le=365)


class RunUSFrameworkBacktestRequest(BaseModel):
    framework_id: str
    strategy_id: str
    initial_cash_usd: float = Field(default=10000.0, ge=100.0, le=100_000_000.0)
    slippage_bps: float = Field(default=5.0, ge=0.0, le=500.0)
    max_positions: int = Field(default=5, ge=1, le=50)
    hold_days: int = Field(default=5, ge=1, le=120)
    benchmark: str = Field(default="SPY")
    days: int = Field(default=90, ge=20, le=365)
    symbols: list[str] | None = None
    params: dict[str, Any] | None = None


@router.get("/tokenized/universe")
def api_tokenized_universe(
    q: str = Query("", description="按美股代码、代币代码或名称搜索"),
    only_tradable: bool = Query(True),
) -> dict[str, Any]:
    return get_tokenized_universe(query=q, only_tradable=only_tradable)


@router.get("/us-strategies")
def api_list_us_strategies() -> dict[str, Any]:
    return {"items": list_us_strategies()}


@router.get("/us-strategies/template")
def api_us_strategy_template() -> dict[str, Any]:
    return {"filename": "us_momentum_breakout.py", "code": DEFAULT_US_STRATEGY_TEMPLATE}


@router.get("/us-strategies/{strategy_id}")
def api_get_us_strategy(strategy_id: str) -> dict[str, Any]:
    item = get_us_strategy(strategy_id)
    if not item:
        raise HTTPException(status_code=404, detail=f"未找到美股策略: {strategy_id}")
    return item


@router.post("/us-strategies/import")
def api_import_us_strategy(req: ImportPythonCodeRequest) -> dict[str, Any]:
    try:
        rec = import_us_strategy(req.code, filename=req.filename)
        return {"status": "ok", "strategy": rec}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/us-strategies/{strategy_id}")
def api_delete_us_strategy(strategy_id: str) -> dict[str, Any]:
    ok = delete_us_strategy(strategy_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"未找到美股策略: {strategy_id}")
    return {"status": "ok", "deleted": strategy_id}


@router.post("/us-strategies/{strategy_id}/run")
def api_run_us_strategy(strategy_id: str, req: RunUSStrategyRequest) -> dict[str, Any]:
    try:
        return run_us_strategy(
            strategy_id,
            params=req.params,
            symbols=req.symbols,
            days=req.days,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/us-backtest/frameworks")
def api_list_us_frameworks() -> dict[str, Any]:
    return {"items": list_us_frameworks()}


@router.get("/us-backtest/template")
def api_us_backtest_template() -> dict[str, Any]:
    return {"filename": "us_tokenized_24x7_bt.py", "code": DEFAULT_US_BACKTEST_TEMPLATE}


@router.get("/us-backtest/frameworks/{framework_id}")
def api_get_us_framework(framework_id: str) -> dict[str, Any]:
    item = get_us_framework(framework_id)
    if not item:
        raise HTTPException(status_code=404, detail=f"未找到回测框架: {framework_id}")
    return item


@router.post("/us-backtest/frameworks/import")
def api_import_us_framework(req: ImportPythonCodeRequest) -> dict[str, Any]:
    try:
        rec = import_us_framework(req.code, filename=req.filename)
        return {"status": "ok", "framework": rec}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/us-backtest/frameworks/{framework_id}")
def api_delete_us_framework(framework_id: str) -> dict[str, Any]:
    ok = delete_us_framework(framework_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"未找到回测框架: {framework_id}")
    return {"status": "ok", "deleted": framework_id}


@router.post("/us-backtest/run")
def api_run_us_framework_backtest(req: RunUSFrameworkBacktestRequest) -> dict[str, Any]:
    try:
        return run_us_framework_backtest(
            framework_id=req.framework_id,
            strategy_id=req.strategy_id,
            days=req.days,
            symbols=req.symbols,
            config={
                "initial_cash_usd": req.initial_cash_usd,
                "slippage_bps": req.slippage_bps,
                "max_positions": req.max_positions,
                "hold_days": req.hold_days,
                "benchmark": req.benchmark,
                "params": req.params or {},
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ================================================================
# Position Mgmt v2.3.0 美股代币化组合仓位管理回测接口
# ================================================================

from app.binance_equity.position_mgmt_engine import (
    get_position_mgmt_catalog,
    run_position_mgmt_backtest,
)


class PositionMgmtSubStrategySpec(BaseModel):
    name: str = Field(default="子策略")
    factor_type: str = Field(default="momentum", description="momentum / ma_trend / low_vol / mean_reversion / only_symbol")
    lookback_days: int = Field(default=20, ge=2, le=250)
    hold_days: int = Field(default=5, ge=1, le=90)
    top_n: int = Field(default=3, ge=1, le=30)
    cap_weight: float = Field(default=1.0, ge=0.0, le=10.0)
    exit_cooldown: int = Field(default=0, ge=0, le=60)
    max_hold_days: int = Field(default=0, ge=0, le=365)
    re_timing_ma: int = Field(default=0, ge=0, le=250)
    symbols: list[str] | None = None


class PositionMgmtCapitalFlowSpec(BaseModel):
    name: str = Field(default="none", description="none / DrawdownAdd / ScheduledDCA")
    dd_threshold: float = Field(default=0.12, ge=0.01, le=0.9)
    original_ratio: float = Field(default=0.30, ge=0.01, le=5.0)
    period_days: int = Field(default=20, ge=1, le=250)
    amount_usdc: float = Field(default=500.0, ge=1.0, le=1_000_000.0)


class RunPositionMgmtRequest(BaseModel):
    strategy_pool: list[PositionMgmtSubStrategySpec]
    position_strategy: str = Field(default="FixedRatioStrategy", description="FixedRatioStrategy / RotationStrategy")
    rotation_lookback: int = Field(default=20, ge=2, le=120)
    rate_limit: float = Field(default=0.35, ge=0.0, le=1.0)
    initial_cash_usdc: float = Field(default=10000.0, ge=100.0, le=100_000_000.0)
    fee_bps: float = Field(default=6.0, ge=0.0, le=200.0)
    slippage_bps: float = Field(default=4.0, ge=0.0, le=200.0)
    days: int = Field(default=365, ge=60, le=3650)
    start_date: str | None = Field(default=None, description="自定义回测开始日期 YYYY-MM-DD")
    end_date: str | None = Field(default=None, description="自定义回测结束日期 YYYY-MM-DD")
    capital_flow: PositionMgmtCapitalFlowSpec | None = None


@router.get("/position-mgmt/presets")
def api_position_mgmt_presets() -> dict[str, Any]:
    return get_position_mgmt_catalog()


@router.post("/position-mgmt/run")
def api_run_position_mgmt(req: RunPositionMgmtRequest) -> dict[str, Any]:
    try:
        return run_position_mgmt_backtest(
            strategy_pool=[s.model_dump() for s in req.strategy_pool],
            position_strategy=req.position_strategy,
            rotation_lookback=req.rotation_lookback,
            rate_limit=req.rate_limit,
            initial_cash_usdc=req.initial_cash_usdc,
            fee_bps=req.fee_bps,
            slippage_bps=req.slippage_bps,
            days=req.days,
            start_date=req.start_date,
            end_date=req.end_date,
            capital_flow=req.capital_flow.model_dump() if req.capital_flow else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ================================================================
# 币安 24×7 美股代币化模拟盘与自动交易对账闭环 API
# ================================================================

from app.binance_equity.tokenized_paper import (
    get_tokenized_paper_account,
    place_tokenized_paper_order,
    rebalance_tokenized_paper,
    reconcile_auto_trade_fills,
    reset_tokenized_paper_account,
)


class TokenizedPaperOrderRequest(BaseModel):
    symbol: str
    side: str = Field(..., description="BUY / SELL")
    notional_usdc: float | None = Field(default=None, gt=0)
    quantity: float | None = Field(default=None, gt=0)
    close_all: bool = False
    reason: str = "manual"


class TokenizedPaperResetRequest(BaseModel):
    initial_cash_usdc: float = Field(default=100_000.0, ge=100.0, le=100_000_000.0)
    spread_bps: float = Field(default=5.0, ge=0.0, le=200.0)
    slippage_bps: float = Field(default=3.0, ge=0.0, le=200.0)


class TokenizedPaperTargetItem(BaseModel):
    symbol: str
    weight_pct: float = Field(..., ge=0.0, le=100.0)


class TokenizedPaperRebalanceRequest(BaseModel):
    targets: list[TokenizedPaperTargetItem]
    reason: str = "position_mgmt_rebalance"


@router.get("/paper/account")
def api_tokenized_paper_account() -> dict[str, Any]:
    return get_tokenized_paper_account()


@router.post("/paper/order")
def api_tokenized_paper_order(req: TokenizedPaperOrderRequest) -> dict[str, Any]:
    try:
        return place_tokenized_paper_order(
            symbol=req.symbol,
            side=req.side,
            notional_usdc=req.notional_usdc,
            quantity=req.quantity,
            close_all=req.close_all,
            reason=req.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/paper/rebalance")
def api_tokenized_paper_rebalance(req: TokenizedPaperRebalanceRequest) -> dict[str, Any]:
    try:
        return rebalance_tokenized_paper(
            targets=[t.model_dump() for t in req.targets],
            reason=req.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/paper/reset")
def api_tokenized_paper_reset(req: TokenizedPaperResetRequest) -> dict[str, Any]:
    return reset_tokenized_paper_account(
        initial_cash_usdc=req.initial_cash_usdc,
        spread_bps=req.spread_bps,
        slippage_bps=req.slippage_bps,
    )


@router.get("/auto-trade/reconcile")
def api_auto_trade_reconcile() -> dict[str, Any]:
    return reconcile_auto_trade_fills()


from app.binance_equity.us_paper_scheduler import (
    get_us_paper_scheduler_status,
    run_us_paper_strategy_once,
    start_us_paper_scheduler,
    stop_us_paper_scheduler,
)


class UsPaperStrategyStartRequest(BaseModel):
    preset_id: str = Field(default="babiq_qqq_brkb_rotation")
    rebalance_interval_hours: int = Field(default=24, ge=1, le=168)
    custom_symbols: list[str] | str | None = None
    days: int = Field(default=365, ge=60, le=1825)
    run_immediately: bool = True


class UsPaperStrategyRunNowRequest(BaseModel):
    preset_id: str = Field(default="babiq_qqq_brkb_rotation")
    custom_symbols: list[str] | str | None = None
    days: int = Field(default=365, ge=60, le=1825)
    rebalance: bool = True


@router.get("/paper/scheduler/status")
def api_us_paper_scheduler_status() -> dict[str, Any]:
    return get_us_paper_scheduler_status()


@router.post("/paper/scheduler/start")
def api_us_paper_scheduler_start(req: UsPaperStrategyStartRequest) -> dict[str, Any]:
    try:
        return start_us_paper_scheduler(
            preset_id=req.preset_id,
            rebalance_interval_hours=req.rebalance_interval_hours,
            custom_symbols=req.custom_symbols,
            days=req.days,
            run_immediately=req.run_immediately,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"启动美股策略模拟失败: {exc}") from exc


@router.post("/paper/scheduler/stop")
def api_us_paper_scheduler_stop() -> dict[str, Any]:
    return stop_us_paper_scheduler()


@router.post("/paper/scheduler/run-now")
def api_us_paper_scheduler_run_now(req: UsPaperStrategyRunNowRequest) -> dict[str, Any]:
    try:
        return run_us_paper_strategy_once(
            preset_id=req.preset_id,
            custom_symbols=req.custom_symbols,
            days=req.days,
            rebalance=req.rebalance,
            trigger="manual_run_now",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"美股策略立即调仓失败: {exc}") from exc
