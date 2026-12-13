"""FastAPI routes for Binance Cryptocurrency (Spot + USDT-M Futures) Multi-Factor, Paper, Live API & Quantclass Bridge."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.binance_crypto.crypto_client import (
    fetch_crypto_tickers,
    fetch_live_binance_account,
    get_crypto_live_status,
    save_binance_api_config,
    submit_crypto_live_order,
    test_binance_connectivity,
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
from app.binance_crypto.crypto_scheduler import (
    get_scheduler_status,
    run_scheduler_cycle_now,
    update_scheduler_config,
)
from app.binance_crypto.native_quantclass_runner import (
    get_native_backtest_status,
    get_native_trading_status,
    list_native_backtest_runs,
    start_native_backtest,
    start_native_trading,
    stop_native_backtest,
    stop_native_trading,
    validate_local_data_path,
)
from app.binance_crypto.portfolio_combiner import run_crypto_portfolio_backtest
from app.binance_crypto.quantclass_bridge import (
    audit_strategy_for_live,
    build_live_reconcile_diff,
    export_quantclass_config,
    fetch_active_usdt_universe,
    get_environment_diagnostics,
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
    slippage_bps: float = 2.0
    enable_funding_rate: bool = True
    fallback_funding_rate_8h: float = 0.0001
    offline_data_dir: Optional[str] = None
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


class CryptoLiveConfigRequest(BaseModel):
    api_key: Optional[str] = None
    api_secret: Optional[str] = None
    spot_base_url: Optional[str] = None
    fapi_base_url: Optional[str] = None
    http_proxy: Optional[str] = None
    clear_keys: bool = False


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


class BridgeAuditRequest(BaseModel):
    strategy_name: str = "quantclass_crypto_strategy"
    market_type: str = "swap"
    interval: str = "1d"
    direction: str = "short_only"
    leverage: float = 0.5
    select_coin_num: float = 0.25
    hold_period_bars: int = 1
    offset_count: int = 1
    factor_list: List[FactorItemRequest] = []
    filter_list: List[FilterItemRequest] = []
    filter_list_post: List[FilterItemRequest] = []


class BridgeReconcileRequest(BaseModel):
    target_weights: Dict[str, float]


@router.get("/factors")
def get_crypto_factors() -> Dict[str, Any]:
    """List all unified Quantclass factors (75 total including 06_75107 OtherMarketNewCoin)."""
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


@router.get("/universe/dynamic")
def get_dynamic_universe(top_n: int = Query(default=40, ge=10, le=120)) -> Dict[str, Any]:
    """Fetch top-N active Binance USDT pairs by 24h quote volume."""
    return fetch_active_usdt_universe(top_n=top_n)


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
    """Run a Quantclass multi-factor Binance crypto backtest with bar-count pre-check and data_audit."""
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
            slippage_bps=req.slippage_bps,
            enable_funding_rate=req.enable_funding_rate,
            fallback_funding_rate_8h=req.fallback_funding_rate_8h,
            offline_data_dir=req.offline_data_dir,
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
    """Check Binance Crypto API key readiness & endpoint configuration."""
    return get_crypto_live_status()


@router.post("/live/config")
def post_live_config(req: CryptoLiveConfigRequest) -> Dict[str, Any]:
    """Save Binance API key/secret, custom Spot/Futures base URLs, and optional HTTP proxy locally."""
    return save_binance_api_config(
        api_key=req.api_key,
        api_secret=req.api_secret,
        spot_base_url=req.spot_base_url,
        fapi_base_url=req.fapi_base_url,
        http_proxy=req.http_proxy,
        clear_keys=req.clear_keys,
    )


@router.post("/live/test")
def post_live_test() -> Dict[str, Any]:
    """Test connectivity to Binance public & authenticated Spot/Futures endpoints."""
    return test_binance_connectivity()


@router.get("/live/account")
def get_live_account() -> Dict[str, Any]:
    """Fetch real Binance Spot balances and USDT-M Futures wallet & open positions."""
    return fetch_live_binance_account()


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


@router.post("/bridge/audit")
def post_bridge_audit(req: BridgeAuditRequest) -> Dict[str, Any]:
    """Pre-live audit for Quantclass position-mgmt-trading v2.4.1."""
    return audit_strategy_for_live(
        market_type=req.market_type,
        interval=req.interval,
        direction=req.direction,
        leverage=req.leverage,
        factor_list=[f.model_dump() for f in req.factor_list],
        filter_list=[f.model_dump() for f in req.filter_list],
        filter_list_post=[f.model_dump() for f in req.filter_list_post],
    )


@router.post("/bridge/export-config")
def post_bridge_export(req: BridgeAuditRequest) -> Dict[str, Any]:
    """Export standard position-mgmt-trading v2.4.1 Python strategy config."""
    code = export_quantclass_config(
        strategy_name=req.strategy_name,
        market_type=req.market_type,
        interval=req.interval,
        direction=req.direction,
        leverage=req.leverage,
        select_coin_num=req.select_coin_num,
        hold_period_bars=req.hold_period_bars,
        offset_count=req.offset_count,
        factor_list=[f.model_dump() for f in req.factor_list],
        filter_list=[f.model_dump() for f in req.filter_list],
        filter_list_post=[f.model_dump() for f in req.filter_list_post],
    )
    return {"filename": f"{req.strategy_name}_quantclass_config.py", "code": code}


@router.post("/bridge/reconcile-diff")
def post_bridge_reconcile_diff(req: BridgeReconcileRequest) -> Dict[str, Any]:
    """Compare target weights against the user's real Binance Futures positions."""
    return build_live_reconcile_diff(req.target_weights)


class CryptoPortfolioRequest(BaseModel):
    preset_ids: List[str]
    allocation_mode: str = "fixed_ratio"
    weights: Optional[List[float]] = None
    top_k: int = 1
    rotation_lookback_bars: int = 20
    equity_ma_window: int = 0
    interval: str = "1d"
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    initial_capital: float = 10000.0
    slippage_bps: float = 2.0
    enable_funding_rate: bool = True


class CryptoSchedulerConfigRequest(BaseModel):
    enabled: Optional[bool] = None
    mode: Optional[str] = None
    preset_id: Optional[str] = None
    interval: Optional[str] = None
    interval_hours: Optional[int] = None
    leverage: Optional[float] = None
    allow_live_orders: Optional[bool] = None


class CryptoSchedulerRunRequest(BaseModel):
    preset_id: Optional[str] = None
    mode: Optional[str] = None
    interval: Optional[str] = None


@router.post("/portfolio/backtest")
def post_crypto_portfolio_backtest(req: CryptoPortfolioRequest) -> Dict[str, Any]:
    """Run a multi-strategy Binance crypto portfolio backtest (position-mgmt v2.3.0 FixedRatio/Rotation)."""
    try:
        return run_crypto_portfolio_backtest(
            preset_ids=req.preset_ids,
            allocation_mode=req.allocation_mode,
            weights=req.weights,
            top_k=req.top_k,
            rotation_lookback_bars=req.rotation_lookback_bars,
            equity_ma_window=req.equity_ma_window,
            interval=req.interval,
            start_date=req.start_date,
            end_date=req.end_date,
            initial_capital=req.initial_capital,
            slippage_bps=req.slippage_bps,
            enable_funding_rate=req.enable_funding_rate,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"加密货币多子策略组合回测失败: {exc}")


@router.get("/scheduler/status")
def get_crypto_scheduler_status() -> Dict[str, Any]:
    """Return 24x7 crypto auto-rebalance scheduler status and recent execution logs."""
    return get_scheduler_status()


@router.post("/scheduler/config")
def post_crypto_scheduler_config(req: CryptoSchedulerConfigRequest) -> Dict[str, Any]:
    """Configure or start/stop the 24x7 crypto auto-rebalance scheduler."""
    try:
        return update_scheduler_config(
            enabled=req.enabled,
            mode=req.mode,
            preset_id=req.preset_id,
            interval=req.interval,
            interval_hours=req.interval_hours,
            leverage=req.leverage,
            allow_live_orders=req.allow_live_orders,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/scheduler/run-now")
def post_crypto_scheduler_run_now(req: CryptoSchedulerRunRequest) -> Dict[str, Any]:
    """Trigger one immediate scheduler cycle (paper, dry_run, or guarded live)."""
    try:
        return run_scheduler_cycle_now(preset_id=req.preset_id, mode=req.mode, interval=req.interval)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/env/diagnostics")
def get_crypto_env_diagnostics() -> Dict[str, Any]:
    """Verify native Python backend runtime (zero Pyodide), untouched frameworks, cache & proxy readiness."""
    return get_environment_diagnostics()


class NativePathCheckRequest(BaseModel):
    path: str
    kind: str = "backtest"


class NativeBacktestStartRequest(BaseModel):
    pre_data_path: str
    preset_id: str = "crypto_82694_qinyueyin"
    start_date: str = "2024-01-01 00:00:00"
    end_date: str = "2026-06-01"
    hold_period: str = "1H"
    leverage: float = 1.0
    backtest_name: Optional[str] = None
    use_original_config_only: bool = False


class NativeTradingStartRequest(BaseModel):
    realtime_data_path: str
    is_simulate: str = "debug"
    exchange_name: str = "binance"
    preset_id: str = "crypto_82694_qinyueyin"
    hold_period: str = "1H"
    leverage: float = 0.5
    confirm_real_trading: bool = False


@router.post("/native/check-path")
def post_native_check_path(req: NativePathCheckRequest) -> Dict[str, Any]:
    """Validate local Quantclass preprocess/realtime directory (zero network upload)."""
    return validate_local_data_path(req.path, kind=req.kind)


@router.post("/native/backtest/start")
def post_native_backtest_start(req: NativeBacktestStartRequest) -> Dict[str, Any]:
    """Launch untouched backend/frameworks/position_mgmt/backtest.py asynchronously."""
    try:
        return start_native_backtest(
            pre_data_path=req.pre_data_path,
            preset_id=req.preset_id,
            start_date=req.start_date,
            end_date=req.end_date,
            hold_period=req.hold_period,
            leverage=req.leverage,
            backtest_name=req.backtest_name,
            use_original_config_only=req.use_original_config_only,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/native/backtest/list")
def get_native_backtest_list() -> Dict[str, Any]:
    """List recent native position_mgmt/backtest.py runs."""
    return {"runs": list_native_backtest_runs()}


@router.get("/native/backtest/{run_id}")
def get_native_backtest_detail(run_id: str) -> Dict[str, Any]:
    """Poll status, live logs, and parsed native CSV outputs for a position_mgmt run."""
    try:
        return get_native_backtest_status(run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/native/backtest/{run_id}/stop")
def post_native_backtest_stop(run_id: str) -> Dict[str, Any]:
    """Terminate a running native position_mgmt/backtest.py subprocess."""
    try:
        return stop_native_backtest(run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/native/trading/status")
def get_native_trading_state() -> Dict[str, Any]:
    """Return status and live logs of untouched position_mgmt_trading/startup.py."""
    return get_native_trading_status()


@router.post("/native/trading/start")
def post_native_trading_start(req: NativeTradingStartRequest) -> Dict[str, Any]:
    """Launch untouched position_mgmt_trading/startup.py as a managed background process."""
    try:
        return start_native_trading(
            realtime_data_path=req.realtime_data_path,
            is_simulate=req.is_simulate,
            exchange_name=req.exchange_name,
            preset_id=req.preset_id,
            hold_period=req.hold_period,
            leverage=req.leverage,
            confirm_real_trading=req.confirm_real_trading,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/native/trading/stop")
def post_native_trading_stop() -> Dict[str, Any]:
    """Stop the running position_mgmt_trading/startup.py subprocess."""
    return stop_native_trading()
