"""FastAPI routes for Binance Cryptocurrency (Spot + USDT-M Futures) Multi-Factor, Paper & Live Trading."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.binance_crypto.crypto_client import (
    fetch_crypto_tickers,
    get_crypto_live_status,
    submit_crypto_live_order,
)
from app.binance_crypto.crypto_paper import (
    get_crypto_paper_summary,
    place_crypto_paper_order,
    rebalance_crypto_paper_to_weights,
    reset_crypto_paper_account,
)
from app.binance_crypto.factor_runner import list_all_factors_metadata
from app.binance_crypto.market_data import DEFAULT_CRYPTO_UNIVERSE, SUPPORTED_INTERVALS
from app.binance_crypto.multi_factor_backtest import (
    list_crypto_presets,
    run_crypto_multi_factor_backtest,
)

router = APIRouter(prefix="/api/binance/crypto", tags=["binance-crypto"])


class FactorItemRequest(BaseModel):
    name: str
    param: Any = 14
    is_sort_asc: bool = False
    weight: float = 1.0


class FilterItemRequest(BaseModel):
    name: str
    param: Any = 20
    expr: str = "val:>0"
    ascending: bool = True


class CryptoBacktestRequest(BaseModel):
    preset_id: Optional[str] = None
    market_type: Optional[str] = Field(default=None, description="swap or spot")
    interval: Optional[str] = Field(default=None, description="1d, 4h, or 1h")
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    symbols: Optional[List[str]] = None
    factor_list: Optional[List[FactorItemRequest]] = None
    filter_list: Optional[List[FilterItemRequest]] = None
    filter_list_post: Optional[List[FilterItemRequest]] = None
    direction: Optional[str] = Field(default=None, description="long_only, short_only, or long_short")
    select_coin_num: Optional[float] = None
    hold_period_bars: Optional[int] = None
    offset_count: Optional[int] = None
    leverage: Optional[float] = None
    fee_rate: Optional[float] = None
    initial_capital: float = 10000.0
    equity_ma_window: int = 0


class CryptoPaperOrderRequest(BaseModel):
    symbol: str
    market_type: str = "swap"
    side: str = "BUY"
    notional_usdt: Optional[float] = None
    qty: Optional[float] = None
    leverage: float = 1.0
    reduce_only: bool = False
    note: str = ""


class CryptoPaperRebalanceRequest(BaseModel):
    target_weights: Dict[str, float]
    market_type: str = "swap"
    leverage: float = 1.0
    source_strategy: str = "crypto_multifactor"


class CryptoPaperResetRequest(BaseModel):
    initial_usdt: float = 10000.0


class CryptoLiveOrderRequest(BaseModel):
    symbol: str
    market_type: str = "swap"
    side: str = "BUY"
    order_type: str = "MARKET"
    quantity: Optional[float] = None
    quote_order_qty: Optional[float] = None
    price: Optional[float] = None
    leverage: Optional[int] = 1
    reduce_only: bool = False
    dry_run: bool = True


@router.get("/factors")
def get_crypto_factors() -> Dict[str, Any]:
    """List all unified Quantclass factors across all untouched framework packages."""
    factors = list_all_factors_metadata()
    by_category: Dict[str, int] = {}
    for f in factors:
        cat = f["category"]
        by_category[cat] = by_category.get(cat, 0) + 1
    return {
        "total": len(factors),
        "by_category": by_category,
        "factors": factors,
    }


@router.get("/presets")
def get_crypto_presets() -> Dict[str, Any]:
    """List built-in Binance Crypto multi-factor strategy presets (including 08_82694 & 06_75107)."""
    presets = list_crypto_presets()
    return {"total": len(presets), "presets": presets}


@router.get("/universe")
def get_crypto_universe() -> Dict[str, Any]:
    """Return default liquid Binance USDT universe and supported intervals."""
    return {
        "symbols": DEFAULT_CRYPTO_UNIVERSE,
        "intervals": list(SUPPORTED_INTERVALS.keys()),
        "markets": [
            {"id": "swap", "label": "U 本位永续合约 (支持纯多/纯空/多空)"},
            {"id": "spot", "label": "币安现货 (纯多)"},
        ],
    }


@router.get("/tickers")
def get_crypto_tickers(
    market_type: str = Query(default="swap"),
    symbols: Optional[str] = Query(default=None, description="Comma-separated symbols"),
) -> Dict[str, Any]:
    """Fetch live 24h prices & volume from Binance public endpoints."""
    sym_list = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    return fetch_crypto_tickers(symbols=sym_list, market_type=market_type)


@router.post("/backtest")
def post_crypto_backtest(req: CryptoBacktestRequest) -> Dict[str, Any]:
    """Run a Quantclass multi-factor Binance crypto backtest with pre/post filters and data_audit."""
    try:
        return run_crypto_multi_factor_backtest(
            preset_id=req.preset_id,
            market_type=req.market_type,
            interval=req.interval,
            start_date=req.start_date,
            end_date=req.end_date,
            symbols=req.symbols,
            factor_list=[f.model_dump() for f in req.factor_list] if req.factor_list is not None else None,
            filter_list=[f.model_dump() for f in req.filter_list] if req.filter_list is not None else None,
            filter_list_post=[f.model_dump() for f in req.filter_list_post] if req.filter_list_post is not None else None,
            direction=req.direction,
            select_coin_num=req.select_coin_num,
            hold_period_bars=req.hold_period_bars,
            offset_count=req.offset_count,
            leverage=req.leverage,
            fee_rate=req.fee_rate,
            initial_capital=req.initial_capital,
            equity_ma_window=req.equity_ma_window,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"加密货币多因子回测执行失败: {exc}")


@router.get("/paper/summary")
def get_paper_summary() -> Dict[str, Any]:
    """Return 24x7 Crypto Paper account summary with live mark-to-market prices."""
    return get_crypto_paper_summary()


@router.post("/paper/order")
def post_paper_order(req: CryptoPaperOrderRequest) -> Dict[str, Any]:
    """Execute a 24x7 Binance Crypto paper order (Spot or USDT-M Futures, Long/Short)."""
    try:
        return place_crypto_paper_order(
            symbol=req.symbol,
            market_type=req.market_type,
            side=req.side,
            notional_usdt=req.notional_usdt,
            qty=req.qty,
            leverage=req.leverage,
            reduce_only=req.reduce_only,
            note=req.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"加密货币模拟盘下单失败: {exc}")


@router.post("/paper/rebalance")
def post_paper_rebalance(req: CryptoPaperRebalanceRequest) -> Dict[str, Any]:
    """One-click rebalance 24x7 Crypto Paper portfolio to signed target weights."""
    try:
        return rebalance_crypto_paper_to_weights(
            target_weights=req.target_weights,
            market_type=req.market_type,
            leverage=req.leverage,
            source_strategy=req.source_strategy,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"加密货币模拟盘一键调仓失败: {exc}")


@router.post("/paper/reset")
def post_paper_reset(req: CryptoPaperResetRequest) -> Dict[str, Any]:
    """Reset 24x7 Crypto Paper account balance."""
    try:
        return reset_crypto_paper_account(initial_usdt=req.initial_usdt)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/live/status")
def get_live_status() -> Dict[str, Any]:
    """Check Binance Crypto API key readiness for live Spot/Futures trading."""
    return get_crypto_live_status()


@router.post("/live/order")
def post_live_order(req: CryptoLiveOrderRequest) -> Dict[str, Any]:
    """Preview (dry_run=True) or submit a live Binance Spot / USDT-M Futures order."""
    try:
        return submit_crypto_live_order(
            symbol=req.symbol,
            market_type=req.market_type,
            side=req.side,
            order_type=req.order_type,
            quantity=req.quantity,
            quote_order_qty=req.quote_order_qty,
            price=req.price,
            leverage=req.leverage,
            reduce_only=req.reduce_only,
            dry_run=req.dry_run,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"币安加密货币实盘下单失败: {exc}")
