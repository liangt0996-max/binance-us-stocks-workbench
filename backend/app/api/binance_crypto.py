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
    create_crypto_paper_account,
    delete_crypto_paper_account,
    detect_account_preset_mismatch,
    get_crypto_paper_summary,
    list_crypto_paper_accounts,
    place_crypto_paper_order,
    rebalance_crypto_paper_to_weights,
    reset_crypto_paper_account,
)
from app.binance_crypto.factor_runner import list_all_factors_metadata
from app.binance_crypto.equity_perp_catalog import get_equity_perp_catalog_summary
from app.binance_crypto.feed_health import get_data_feed_health
from app.binance_crypto.market_regime import get_live_market_regime
from app.binance_crypto.monitor_bridge import check_and_emit_crypto_system_alerts
from app.binance_crypto.market_data import DEFAULT_CRYPTO_UNIVERSE, SUPPORTED_INTERVALS, fetch_crypto_ohlcv_bundle, normalize_crypto_symbol
from app.binance_crypto.signal_scorecard import clear_signal_scorecard, evaluate_signal_scorecard
from app.binance_crypto.multi_factor_backtest import (
    CRYPTO_PRESETS,
    list_crypto_presets,
    run_crypto_multi_factor_backtest,
)
from app.binance_crypto.crypto_scheduler import (
    delete_scheduler_task,
    get_scheduler_status,
    list_scheduler_tasks,
    run_scheduler_cycle_now,
    update_scheduler_config,
)
from app.binance_crypto.native_quantclass_runner import (
    get_native_trading_status,
    get_native_bmac_status,
    start_native_bmac,
    start_native_trading,
    stop_native_bmac,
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
    max_gross_leverage: float = 1.0
    fallback_funding_rate_8h: float = 0.0001
    offline_data_dir: Optional[str] = None
    initial_capital: float = 10000.0
    equity_ma_window: int = 0


class CreateCryptoPaperAccountRequest(BaseModel):
    preset_id: str = "crypto_82694_qinyueyin"
    name: Optional[str] = None
    interval: str = "1h"
    leverage: float = 1.0
    initial_usdt: float = 10000.0
    account_id: Optional[str] = None


class CryptoPaperOrderRequest(BaseModel):
    account_id: str = "default"
    symbol: str
    market_type: str = "swap"
    side: str = "BUY"
    notional_usdt: Optional[float] = None
    qty: Optional[float] = None
    leverage: float = 1.0
    reduce_only: bool = False
    note: str = ""


class CryptoPaperRebalanceRequest(BaseModel):
    account_id: str = "default"
    target_weights: Dict[str, float]
    market_type: str = "swap"
    leverage: float = 1.0
    source_strategy: str = "crypto_multifactor"


class CryptoPaperResetRequest(BaseModel):
    account_id: str = "default"
    initial_usdt: float = 10000.0


class CryptoPaperCloseAllRequest(BaseModel):
    account_id: Optional[str] = "default"  # pass "__ALL__" to flatten every strategy sub-account


class CryptoLiveCloseAllRequest(BaseModel):
    symbol: Optional[str] = None  # omit to close all open futures positions
    dry_run: bool = True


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
    """List all unified Quantclass factors (82 total including 06_75107, 12_94598, 11_94134 & 07_93514 TokenUnlockEvent)."""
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
    """List built-in Binance Crypto multi-factor strategy presets (including 08_82694, 06_75107, 12_94598 & 07_93514)."""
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


@router.get("/paper/accounts")
def get_paper_accounts() -> Dict[str, Any]:
    """List all isolated strategy paper sub-accounts with live KPIs, scheduler state, and aggregate totals."""
    data = list_crypto_paper_accounts()
    tasks = list_scheduler_tasks()
    running_count = 0
    valid_presets = list(CRYPTO_PRESETS.keys())
    for acct in data.get("accounts", []):
        aid = acct["account_id"]
        t = tasks.get(aid) or {}
        is_running = bool(t.get("enabled"))
        if is_running:
            running_count += 1
        actual_pid = str(t.get("preset_id") or acct.get("preset_id") or "")
        expected_pid = detect_account_preset_mismatch(
            account_id=aid,
            name=str(acct.get("name") or ""),
            actual_preset_id=actual_pid,
            valid_presets=valid_presets,
        )
        acct["preset_id"] = actual_pid or acct.get("preset_id")
        acct["scheduler_preset_id"] = actual_pid
        if t.get("interval"):
            acct["interval"] = str(t["interval"])
        if t.get("leverage") is not None:
            acct["leverage"] = float(t["leverage"])
        acct["preset_mismatch"] = bool(expected_pid)
        acct["expected_preset_id"] = expected_pid

        # Detect leftover trades from a different preset inside this account's ledger
        target_pid = expected_pid or actual_pid or str(acct.get("preset_id") or "")
        foreign_presets: List[str] = []
        if target_pid:
            seen_foreign: set[str] = set()
            for tr in acct.get("trades") or []:
                note = str(tr.get("note") or "")
                if "scheduler:" in note:
                    after = note.split("scheduler:", 1)[1]
                    tok = after.split()[0].strip("()[].,;:")
                    if tok in valid_presets and tok != target_pid and tok not in seen_foreign:
                        seen_foreign.add(tok)
                        foreign_presets.append(tok)
        acct["ledger_strategy_mismatch"] = bool(foreign_presets)
        acct["ledger_mismatch_presets"] = foreign_presets
        acct["running"] = is_running
        acct["mode"] = t.get("mode", "paper")
        acct["last_run_at"] = t.get("last_run_at")
        acct["next_run_at"] = t.get("next_run_at")
        acct["schedule_mode"] = t.get("schedule_mode", "candle_close_utc")
        acct["last_status"] = t.get("last_status", "idle")
        acct["last_message"] = t.get("last_message", "")
        acct["last_signal_audit"] = t.get("last_signal_audit")
    data["totals"]["running_count"] = running_count
    return data


@router.post("/paper/accounts")
def post_paper_accounts(req: CreateCryptoPaperAccountRequest) -> Dict[str, Any]:
    """Create a new isolated strategy paper sub-account and initialize its dedicated scheduler config."""
    try:
        res = create_crypto_paper_account(
            preset_id=req.preset_id,
            name=req.name,
            interval=req.interval,
            leverage=req.leverage,
            initial_usdt=req.initial_usdt,
            account_id=req.account_id,
        )
        aid = res["account"]["account_id"]
        iv = res["account"]["interval"]
        iv_hours = 1 if iv == "1h" else (4 if iv == "4h" else 24)
        update_scheduler_config(
            account_id=aid,
            enabled=False,
            mode="paper",
            preset_id=res["account"]["preset_id"],
            interval=iv,
            interval_hours=iv_hours,
            leverage=res["account"]["leverage"],
        )
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"创建策略模拟子账户失败: {exc}")


@router.delete("/paper/accounts/{account_id}")
def delete_paper_account_route(account_id: str) -> Dict[str, Any]:
    """Delete an isolated strategy paper sub-account and its dedicated scheduler task."""
    try:
        res = delete_crypto_paper_account(account_id)
        delete_scheduler_task(account_id)
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"删除策略模拟子账户失败: {exc}")


@router.get("/paper/summary")
def get_paper_summary(account_id: str = Query(default="default")) -> Dict[str, Any]:
    """Return 24x7 Crypto Paper account summary with live mark-to-market prices for the specified account_id."""
    return get_crypto_paper_summary(account_id=account_id)


@router.post("/paper/order")
def post_paper_order(req: CryptoPaperOrderRequest) -> Dict[str, Any]:
    """Execute a 24x7 Binance Crypto paper order in the specified isolated strategy account."""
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
            account_id=req.account_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"加密货币模拟盘下单失败: {exc}")


@router.post("/paper/rebalance")
def post_paper_rebalance(req: CryptoPaperRebalanceRequest) -> Dict[str, Any]:
    """One-click rebalance a specific isolated Crypto Paper account to signed target weights."""
    try:
        return rebalance_crypto_paper_to_weights(
            target_weights=req.target_weights,
            market_type=req.market_type,
            leverage=req.leverage,
            source_strategy=req.source_strategy,
            account_id=req.account_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"加密货币模拟盘一键调仓失败: {exc}")


@router.post("/paper/reset")
def post_paper_reset(req: CryptoPaperResetRequest) -> Dict[str, Any]:
    """Reset a specific isolated Crypto Paper account balance."""
    try:
        res = reset_crypto_paper_account(initial_usdt=req.initial_usdt, account_id=req.account_id)
        clear_signal_scorecard(req.account_id)
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/paper/close-all")
def post_paper_close_all(req: CryptoPaperCloseAllRequest) -> Dict[str, Any]:
    """Flatten all open positions for one strategy sub-account or all sub-accounts ('__ALL__'), preserving realized PnL & trades."""
    try:
        accts_data = list_crypto_paper_accounts()
        accounts = accts_data.get("accounts", [])
        if req.account_id == "__ALL__":
            targets = [a for a in accounts if a.get("positions")]
        else:
            aid = req.account_id or "default"
            targets = [a for a in accounts if a["account_id"] == aid]
            if not targets:
                raise ValueError(f"未找到模拟策略子账户: {aid}")

        closed_accounts: List[Dict[str, Any]] = []
        total_closed_orders = 0
        for acct in targets:
            aid = acct["account_id"]
            if not acct.get("positions"):
                continue
            reb = rebalance_crypto_paper_to_weights(
                target_weights={},
                market_type="swap",
                leverage=float(acct.get("leverage") or 0.5),
                source_strategy="manual_close_all",
                account_id=aid,
            )
            cnt = int(reb.get("executed_count", len(reb.get("executed_trades", []))))
            total_closed_orders += cnt
            closed_accounts.append({"account_id": aid, "name": acct.get("name", aid), "closed_orders": cnt})

        return {
            "ok": True,
            "scope": "all" if req.account_id == "__ALL__" else (req.account_id or "default"),
            "closed_accounts": closed_accounts,
            "total_closed_orders": total_closed_orders,
            "accounts_data": list_crypto_paper_accounts(),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"模拟盘一键平仓失败: {exc}")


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


@router.post("/live/close-all")
def post_live_close_all(req: CryptoLiveCloseAllRequest) -> Dict[str, Any]:
    """Close one or all open Binance USDT-M Futures positions using reduce_only MARKET orders (supports dry_run)."""
    try:
        acct = fetch_live_binance_account()
        if not acct.get("configured"):
            raise ValueError("尚未配置币安 API Key / Secret，无法执行实盘平仓")
        positions = list(acct.get("futures_positions") or [])
        if req.symbol:
            target_sym = req.symbol.strip().upper()
            positions = [p for p in positions if str(p.get("symbol", "")).upper() == target_sym]
            if not positions:
                raise ValueError(f"当前实盘账户未持有 {req.symbol} 永续合约仓位")

        results: List[Dict[str, Any]] = []
        errors: List[str] = []
        for pos in positions:
            sym = pos["symbol"]
            qty = float(pos.get("qty") or 0.0)
            if qty <= 0:
                continue
            close_side = "SELL" if pos.get("side") == "LONG" else "BUY"
            try:
                res = submit_crypto_live_order(
                    symbol=sym,
                    market_type="swap",
                    side=close_side,
                    order_type="MARKET",
                    quantity=qty,
                    reduce_only=True,
                    dry_run=req.dry_run,
                )
                results.append({"symbol": sym, "side": close_side, "qty": qty, "result": res})
            except Exception as oe:
                errors.append(f"{sym}: {oe}")

        return {
            "ok": len(errors) == 0,
            "dry_run": req.dry_run,
            "closed_count": len(results),
            "results": results,
            "errors": errors,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"币安实盘一键平仓失败: {exc}")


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
    account_id: str = "default"
    enabled: Optional[bool] = None
    mode: Optional[str] = None
    preset_id: Optional[str] = None
    interval: Optional[str] = None
    interval_hours: Optional[int] = None
    leverage: Optional[float] = None
    allow_live_orders: Optional[bool] = None


class CryptoSchedulerRunRequest(BaseModel):
    account_id: str = "default"
    preset_id: Optional[str] = None
    mode: Optional[str] = None
    interval: Optional[str] = None
    leverage: Optional[float] = None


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
            max_gross_leverage=req.max_gross_leverage,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"加密货币多子策略组合回测失败: {exc}")


class CryptoPortfolioExportV241Request(BaseModel):
    preset_ids: List[str]
    allocation_mode: str = "shared_margin"
    leverage: float = 1.0
    hold_period: str = "1H"
    combo_name: str = "event_long_trifecta_v241"
    max_gross_leverage: float = 1.0


@router.get("/portfolio/templates")
def get_crypto_portfolio_templates() -> Dict[str, Any]:
    """Return curated multi-strategy event portfolio templates (ready for backtest & v2.4.1 export)."""
    return {"templates": PORTFOLIO_COMBO_TEMPLATES}


@router.post("/portfolio/export-v241")
def post_crypto_portfolio_export_v241(req: CryptoPortfolioExportV241Request) -> Dict[str, Any]:
    """Export a multi-strategy v2.4.1 position-mgmt-trading config.py for the selected presets."""
    try:
        return export_v241_portfolio_config(
            preset_ids=req.preset_ids,
            allocation_mode=req.allocation_mode,
            leverage=req.leverage,
            hold_period=req.hold_period,
            combo_name=req.combo_name,
            max_gross_leverage=req.max_gross_leverage,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/scheduler/status")
def get_crypto_scheduler_status(account_id: str = Query(default="default")) -> Dict[str, Any]:
    """Return 24x7 crypto auto-rebalance scheduler status and recent execution logs for a specific account."""
    return get_scheduler_status(account_id=account_id)


@router.post("/scheduler/config")
def post_crypto_scheduler_config(req: CryptoSchedulerConfigRequest) -> Dict[str, Any]:
    """Configure or start/stop the 24x7 crypto auto-rebalance scheduler for a specific account."""
    try:
        return update_scheduler_config(
            account_id=req.account_id,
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
    """Trigger one immediate scheduler cycle for a specific strategy account."""
    try:
        return run_scheduler_cycle_now(
            account_id=req.account_id,
            preset_id=req.preset_id,
            mode=req.mode,
            interval=req.interval,
            leverage=req.leverage,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/env/diagnostics")
def get_crypto_env_diagnostics() -> Dict[str, Any]:
    """Verify native Python backend runtime (zero Pyodide), untouched frameworks, cache & proxy readiness."""
    return get_environment_diagnostics()


class NativePathCheckRequest(BaseModel):
    path: str
    kind: str = "trading"


class NativeTradingStartRequest(BaseModel):
    realtime_data_path: str
    is_simulate: str = "simulate"
    exchange_name: str = "binance"
    preset_id: str = "crypto_82694_qinyueyin"
    preset_ids: Optional[List[str]] = None
    cap_ratios: Optional[List[float]] = None
    hold_period: str = "1H"
    leverage: float = 0.5
    confirm_real_trading: bool = False
    position_strategy: str = "FixedRatioStrategy"
    rotation_factor: str = "PctChange"
    rotation_param: int = 24
    hour_offset: str = "0m"
    account_type: str = "普通账户"
    has_spot: Optional[bool] = None
    is_pure_long: bool = False
    proxy: Optional[str] = None
    re_timing: Optional[Dict[str, Any]] = None
    enable_regime_guard: bool = True
    custom_accounts_dir: Optional[str] = None
    min_kline_num: int = 168
    get_kline_num: int = 999


@router.post("/native/check-path")
def post_native_check_path(req: NativePathCheckRequest) -> Dict[str, Any]:
    """Validate local Quantclass preprocess/realtime directory (zero network upload)."""
    return validate_local_data_path(req.path, kind=req.kind)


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
            preset_ids=req.preset_ids,
            cap_ratios=req.cap_ratios,
            hold_period=req.hold_period,
            leverage=req.leverage,
            confirm_real_trading=req.confirm_real_trading,
            position_strategy=req.position_strategy,
            rotation_factor=req.rotation_factor,
            rotation_param=req.rotation_param,
            hour_offset=req.hour_offset,
            account_type=req.account_type,
            has_spot=req.has_spot,
            is_pure_long=req.is_pure_long,
            proxy=req.proxy,
            re_timing=req.re_timing,
            enable_regime_guard=req.enable_regime_guard,
            custom_accounts_dir=req.custom_accounts_dir,
            min_kline_num=req.min_kline_num,
            get_kline_num=req.get_kline_num,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/native/trading/stop")
def post_native_trading_stop() -> Dict[str, Any]:
    """Stop the running position_mgmt_trading/startup.py subprocess."""
    return stop_native_trading()


@router.get("/native/trading/ledger")
def get_native_trading_ledger_route() -> Dict[str, Any]:
    """Read isolated v2.4.1 equity curves, order history, target weights, and regime guard state."""
    from app.binance_crypto.native_v241_adapter import get_native_trading_ledger_summary
    return get_native_trading_ledger_summary()


@router.post("/native/trading/regime-guard/sync")
def post_native_regime_guard_sync() -> Dict[str, Any]:
    """Publish latest workbench v34 risk-brain state for position_mgmt_trading WorkbenchRegimeGuard."""
    from app.binance_crypto.native_v241_adapter import publish_regime_guard_state
    return publish_regime_guard_state()


class NativeBmacStartRequest(BaseModel):
    storage_path: Optional[str] = None
    kline_count_1h: int = 2000
    proxy: Optional[str] = None
    enabled_hour_offsets: Optional[List[str]] = None
    funding_rate: bool = True
    use_api_kline: bool = False
    data_api_uuid: str = ""
    data_api_key: str = ""


@router.get("/native/bmac/status")
def get_native_bmac_state() -> Dict[str, Any]:
    """Return status and live logs of untouched bmac_realtime_data/realtime_data.py."""
    return get_native_bmac_status()


@router.post("/native/bmac/start")
def post_native_bmac_start(req: NativeBmacStartRequest) -> Dict[str, Any]:
    """Launch untouched bmac_realtime_data/realtime_data.py as a managed background process."""
    try:
        return start_native_bmac(
            storage_path=req.storage_path,
            kline_count_1h=req.kline_count_1h,
            proxy=req.proxy,
            enabled_hour_offsets=req.enabled_hour_offsets,
            funding_rate=req.funding_rate,
            use_api_kline=req.use_api_kline,
            data_api_uuid=req.data_api_uuid,
            data_api_key=req.data_api_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/native/bmac/stop")
def post_native_bmac_stop() -> Dict[str, Any]:
    """Stop the running bmac_realtime_data/realtime_data.py subprocess."""
    return stop_native_bmac()


@router.get("/equity-perps/catalog")
def get_equity_perps_catalog_route() -> Dict[str, Any]:
    """Return categorized 150+ TradFi equity/ETF/commodity perpetuals catalog."""
    return get_equity_perp_catalog_summary()


@router.get("/feeds/health")
def get_feeds_health_route(probe: bool = Query(default=False)) -> Dict[str, Any]:
    """Return cache freshness and optional live connectivity latency across all 5 crypto data feeds."""
    return get_data_feed_health(active_probe=probe)


@router.get("/paper/scorecard")
def get_paper_signal_scorecard_route(account_id: Optional[str] = Query(default=None)) -> Dict[str, Any]:
    """Return settled 1h/4h/24h forward signal scorecard for one or all strategy accounts."""
    return evaluate_signal_scorecard(account_id=account_id)


@router.get("/paper/position-review")
def get_paper_position_review_route(
    symbol: str = Query(...),
    account_id: str = Query(default="default"),
    interval: str = Query(default="1h"),
    bars: int = Query(default=72, ge=24, le=240),
) -> Dict[str, Any]:
    """Return recent OHLCV candles plus this account's open position and historical fills for K-line review."""
    from datetime import datetime, timedelta, timezone

    norm_sym = normalize_crypto_symbol(symbol)
    if not norm_sym:
        raise HTTPException(status_code=400, detail="无效的交易对符号")
    eff_iv = interval.lower() if interval.lower() in ("1h", "4h", "1d") else "1h"
    lookback_days = 7 if eff_iv == "1h" else (20 if eff_iv == "4h" else 120)
    now_utc = datetime.now(timezone.utc)
    start_str = (now_utc - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    end_str = now_utc.strftime("%Y-%m-%d")

    sm = get_crypto_paper_summary(account_id=account_id)
    pos = next((p for p in sm.get("positions", []) if normalize_crypto_symbol(p.get("symbol", "")) == norm_sym), None)
    sym_trades = [
        t for t in sm.get("trades", [])
        if normalize_crypto_symbol(t.get("symbol", "")) == norm_sym
    ]

    market_type = str((pos or {}).get("market_type") or (sym_trades[0].get("market_type") if sym_trades else "swap"))
    candles_out: List[Dict[str, Any]] = []
    source_used = "cache"
    try:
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
        sources = audit.get("sources") or []
        if sources:
            source_used = " / ".join(str(x) for x in sources)
        df = panel.get(norm_sym)
        if df is not None and not df.empty:
            tail = df.tail(int(bars))
            for _, row in tail.iterrows():
                ts_val = row["candle_begin_time"]
                ts_str = ts_val.strftime("%Y-%m-%d %H:%M") if hasattr(ts_val, "strftime") else str(ts_val)[:16]
                candles_out.append(
                    {
                        "time": ts_str,
                        "open": round(float(row["open"]), 6),
                        "high": round(float(row["high"]), 6),
                        "low": round(float(row["low"]), 6),
                        "close": round(float(row["close"]), 6),
                        "volume": round(float(row.get("volume", 0.0) or 0.0), 2),
                    }
                )
    except Exception as exc:
        source_used = f"error:{str(exc)[:60]}"

    return {
        "account_id": account_id,
        "symbol": norm_sym,
        "interval": eff_iv,
        "market_type": market_type,
        "source": source_used,
        "bars": candles_out,
        "position": pos,
        "trades": sym_trades[:60],
    }


@router.get("/market/regime")
def get_market_regime_route(
    symbol: str = Query(default="BTC-USDT"),
    interval: str = Query(default="1h"),
    market_type: str = Query(default="swap"),
) -> Dict[str, Any]:
    """Return Wilder ADX-14 + ATR% 252-bar percentile market regime classification."""
    res = get_live_market_regime(symbol=symbol, interval=interval, market_type=market_type)
    try:
        if res.get("state") == "volatile":
            check_and_emit_crypto_system_alerts(regime=res)
    except Exception:
        pass
    return res


@router.post("/monitor/sync-alerts")
def post_sync_crypto_monitor_alerts() -> Dict[str, Any]:
    """Scan BTC regime, data feed health, and paper sub-account consistency and emit Monitor Center alerts."""
    regime = None
    try:
        regime = get_live_market_regime(symbol="BTC-USDT", interval="1h", market_type="swap")
    except Exception:
        pass
    fh = get_data_feed_health(active_probe=False)
    accts_resp = get_paper_accounts()
    emitted = check_and_emit_crypto_system_alerts(
        regime=regime,
        feed_health=fh,
        accounts=accts_resp.get("accounts") or [],
        cooldown_sec=300.0,
    )
    return {"ok": True, "emitted_count": len(emitted), "events": emitted}
