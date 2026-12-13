"""FastAPI routes for Binance Cryptocurrency (Spot + USDT-M Futures) Quantclass Multi-Factor Engine."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.binance_crypto.factor_runner import list_all_factors_metadata
from app.binance_crypto.market_data import DEFAULT_CRYPTO_UNIVERSE, SUPPORTED_INTERVALS
from app.binance_crypto.multi_factor_backtest import (
    list_crypto_presets,
    run_crypto_multi_factor_backtest,
)

router = APIRouter(prefix="/api/binance/crypto", tags=["binance-crypto-multifactor"])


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


@router.post("/backtest")
def post_crypto_backtest(req: CryptoBacktestRequest) -> Dict[str, Any]:
    """Run a Quantclass multi-factor Binance crypto backtest with pre/post filters and data_audit."""
    try:
        res = run_crypto_multi_factor_backtest(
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
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"加密货币多因子回测执行失败: {exc}")
