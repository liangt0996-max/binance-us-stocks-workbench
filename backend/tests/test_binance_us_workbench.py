"""美股市场规则、币安美股/期权 SAPI 客户端与 /api/binance/* 路由全面测试。"""
from __future__ import annotations

import json
from datetime import date, datetime
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from tivelo_market_us.calendar import is_us_trading_day, latest_us_trading_day
from tivelo_market_us.market_time import (
    US_TZ,
    current_us_session,
    in_continuous_session,
    trading_minutes_elapsed_from_dt,
)
from tivelo_market_us.rules import (
    is_cn_symbol,
    is_occ_option_symbol,
    is_us_equity_symbol,
    validate_binance_equity_order,
    validate_binance_option_order,
)

from app import price_limits
from app.api.binance_trade import router as binance_router
from app.binance_equity.client import BinanceAPIError, BinanceEquityClient
from app.services.index_const import CORE_INDEX_NAMES, CORE_INDEX_SYMBOLS
from app.strategy import paper as paper_mod


# ================================================================
# 1. 美股时钟、交易日历与市场规则测试
# ================================================================

def test_us_market_sessions_and_minutes():
    # 周三 10:30 ET -> RTH，已交易 60 分钟
    rth_dt = datetime(2026, 7, 15, 10, 30, tzinfo=US_TZ)
    assert current_us_session(rth_dt) == "RTH"
    assert in_continuous_session(rth_dt) is True
    assert trading_minutes_elapsed_from_dt(rth_dt) == pytest.approx(60.0)

    # 周三 08:00 ET -> PRE_MARKET
    pre_dt = datetime(2026, 7, 15, 8, 0, tzinfo=US_TZ)
    assert current_us_session(pre_dt) == "PRE_MARKET"
    assert trading_minutes_elapsed_from_dt(pre_dt) == 0.0

    # 周三 17:30 ET -> AFTER_HOURS
    ah_dt = datetime(2026, 7, 15, 17, 30, tzinfo=US_TZ)
    assert current_us_session(ah_dt) == "AFTER_HOURS"
    assert trading_minutes_elapsed_from_dt(ah_dt) == 390.0

    # 周三 22:00 ET -> OVERNIGHT (币安 24×5 夜盘)
    on_dt = datetime(2026, 7, 15, 22, 0, tzinfo=US_TZ)
    assert current_us_session(on_dt) == "OVERNIGHT"

    # 周六 -> CLOSED
    sat_dt = datetime(2026, 7, 18, 12, 0, tzinfo=US_TZ)
    assert current_us_session(sat_dt) == "CLOSED"

    # 周日 20:30 ET -> OVERNIGHT 开盘
    sun_on_dt = datetime(2026, 7, 19, 20, 30, tzinfo=US_TZ)
    assert current_us_session(sun_on_dt) == "OVERNIGHT"


def test_us_calendar_and_symbols():
    assert is_us_trading_day(date(2026, 7, 3)) is False  # Independence Day observed
    assert is_us_trading_day(date(2026, 7, 6)) is True
    assert latest_us_trading_day(date(2026, 7, 4)) == date(2026, 7, 2)

    assert is_us_equity_symbol("NVDA") is True
    assert is_us_equity_symbol("BRK.B") is True
    assert is_us_equity_symbol("SPY") is True
    assert is_cn_symbol("600519.SH") is True
    assert is_cn_symbol("AAPL") is False
    assert is_occ_option_symbol("NVDA260930C00100000") is True
    assert is_occ_option_symbol("NVDA") is False

    # 美股无涨跌停，核心指数为美股四大 ETF
    assert price_limits.board_limit_pct("NVDA") == 0.0
    assert price_limits.price_limit_pct("AAPL", date(2026, 7, 15)) == 0.0
    assert CORE_INDEX_SYMBOLS == ("SPY", "QQQ", "DIA", "IWM")
    assert CORE_INDEX_NAMES["SPY"] == "标普500"


def test_paper_trading_us_t0_and_zero_fees():
    assert paper_mod.DEFAULT_COMMISSION_PCT == 0.0
    assert paper_mod.DEFAULT_STAMP_TAX_PCT == 0.0
    assert paper_mod.LOT_SIZE == 1
    # 当日买入的持仓在 T+0 下立即可卖
    pos = {"lots": [{"date": "2026-12-10", "qty": 10}]}
    assert paper_mod._available_of(pos, "2026-12-10") == 10


# ================================================================
# 2. 币安美股与期权下单参数矩阵校验测试
# ================================================================

def test_binance_equity_order_validation_matrix():
    # BUY LIMIT 合法
    p = validate_binance_equity_order(
        symbol="aapl", side="BUY", order_type="LIMIT",
        price="180.50", quantity="1.5", time_in_force="GTC", trading_session="EXTENDED",
    )
    assert p["symbol"] == "AAPL"
    assert p["tradingSession"] == "EXTENDED"

    # 碎股 GTC + RTH 必须拒绝
    with pytest.raises(ValueError, match="碎股 GTC"):
        validate_binance_equity_order(
            symbol="AAPL", side="BUY", order_type="LIMIT",
            price="180.50", quantity="0.5", time_in_force="GTC", trading_session="RTH",
        )

    # BUY MARKET 必填 notional，禁传 quantity
    p_mkt = validate_binance_equity_order(
        symbol="NVDA", side="BUY", order_type="MARKET", notional="500",
    )
    assert p_mkt["notional"] == "500"
    assert "quantity" not in p_mkt

    with pytest.raises(ValueError, match="notional"):
        validate_binance_equity_order(
            symbol="NVDA", side="BUY", order_type="MARKET", quantity="2",
        )

    # SELL MARKET 必填 quantity，禁传 notional
    p_sell = validate_binance_equity_order(
        symbol="NVDA", side="SELL", order_type="MARKET", quantity="2.5",
    )
    assert p_sell["quantity"] == "2.5"


def test_binance_option_order_validation():
    p = validate_binance_option_order(
        symbol="NVDA260930C00100000",
        side="BUY",
        quantity=2,
        price="3.25",
        position_intent="BUY_TO_OPEN",
    )
    assert p["quantity"] == "2"
    assert p["timeInForce"] == "DAY"
    assert p["quoteAsset"] == "USDC"

    # positionIntent 与 side 不匹配
    with pytest.raises(ValueError, match="positionIntent"):
        validate_binance_option_order(
            symbol="NVDA260930C00100000",
            side="BUY",
            quantity=1,
            price="1.00",
            position_intent="SELL_TO_OPEN",
        )

    # 卖出 PUT 限价高于行权价
    with pytest.raises(ValueError, match="高于行权价"):
        validate_binance_option_order(
            symbol="NVDA260930P00100000",
            side="SELL",
            quantity=1,
            price="105.00",
            position_intent="SELL_TO_OPEN",
            strike_price="100",
            contract_type="PUT",
        )


# ================================================================
# 3. BinanceEquityClient SAPI 签名与请求测试 (Mock Transport)
# ================================================================

def test_binance_client_hmac_signing_and_endpoints():
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        path = request.url.path
        if path == "/sapi/v1/equity/market/exchangeInfo":
            return httpx.Response(200, json={"timezone": "UTC", "symbols": [{"symbol": "AAPL", "tradability": "BUY_SELL"}]})
        if path == "/sapi/v1/equity/order/place":
            return httpx.Response(200, json={"status": "S", "orderId": "ord-123", "clientOrderId": "cid-123"})
        if path == "/sapi/v1/equity/option/order/place":
            return httpx.Response(200, json={"status": "S", "orderId": "opt-456", "clientOrderId": "cid-456"})
        return httpx.Response(400, json={"code": -1121, "msg": "Invalid symbol."})

    transport = httpx.MockTransport(handler)
    http_client = httpx.Client(transport=transport)
    client = BinanceEquityClient(
        api_key="test-key",
        api_secret="test-secret",
        key_type="HMAC",
        http_client=http_client,
    )

    # 1) Market data endpoint: X-MBX-APIKEY present, no signature
    info = client.get_exchange_info(symbol="AAPL")
    assert info["symbols"][0]["symbol"] == "AAPL"
    assert captured[-1].headers["X-MBX-APIKEY"] == "test-key"
    assert "signature" not in str(captured[-1].url)

    # 2) Signed equity order placement
    res = client.place_equity_order(
        symbol="AAPL", side="BUY", order_type="LIMIT",
        price="180.50", quantity="2", trading_session="RTH",
    )
    assert res["orderId"] == "ord-123"
    qs = parse_qs(urlparse(str(captured[-1].url)).query)
    assert qs["symbol"] == ["AAPL"]
    assert qs["side"] == ["BUY"]
    assert "signature" in qs and len(qs["signature"][0]) == 64

    # 3) Signed option order placement
    opt_res = client.place_option_order(
        symbol="NVDA260930C00100000", side="BUY", quantity=1,
        price="2.50", position_intent="BUY_TO_OPEN",
    )
    assert opt_res["orderId"] == "opt-456"

    # 4) Error handling
    with pytest.raises(BinanceAPIError) as exc_info:
        client._request("GET", "/sapi/v1/equity/unknown")
    assert exc_info.value.code == -1121


# ================================================================
# 4. FastAPI /api/binance/* 路由集成测试
# ================================================================

def test_binance_api_routes_status_and_symbols():
    app = FastAPI()
    app.include_router(binance_router)
    tc = TestClient(app)

    resp = tc.get("/api/binance/market/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["timezone"] == "America/New_York"
    assert body["session"] in ("PRE_MARKET", "RTH", "AFTER_HOURS", "OVERNIGHT", "CLOSED")

    resp2 = tc.get("/api/binance/market/symbols?q=NVDA")
    assert resp2.status_code == 200
    syms = resp2.json()["symbols"]
    assert any(s["symbol"] == "NVDA" for s in syms)

    resp3 = tc.get("/api/binance/config")
    assert resp3.status_code == 200
    assert "key_type" in resp3.json()


# ================================================================
# 5. 第一/二/三批新增能力测试 (SPY基准 / 11行业ETF / 持仓聚合 / 自动跟单风控)
# ================================================================

def test_backtest_benchmark_is_spy_and_us_sectors_complete():
    from app.backtest.strategy import BENCHMARK_SYMBOL
    from app.data_providers.us_market_provider import US_SECTOR_ETFS, USMarketProvider

    assert BENCHMARK_SYMBOL == "SPY"
    assert len(US_SECTOR_ETFS) == 11
    assert {s["symbol"] for s in US_SECTOR_ETFS} >= {"XLK", "XLF", "XLE", "XLV", "XLC"}
    assert USMarketProvider.capabilities.financial is True


def test_equity_positions_aggregation_from_wallet_and_trades():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/sapi/v1/equity/market/tokenized-assets":
            return httpx.Response(200, json=[
                {"assetCode": "NVDAB", "underlyingEquitySymbol": "NVDA", "multiplier": "1"},
            ])
        if path == "/sapi/v1/asset/get-funding-asset":
            return httpx.Response(200, json=[
                {"asset": "NVDAB", "free": "4.5", "locked": "0.5"},
            ])
        if path == "/sapi/v3/asset/getUserAsset":
            return httpx.Response(200, json=[])
        if path == "/sapi/v1/equity/trade/history":
            return httpx.Response(200, json={
                "rows": [
                    {"symbol": "NVDA", "side": "BUY", "qty": "5", "price": "120.00"},
                ],
            })
        return httpx.Response(200, json=[])

    client = BinanceEquityClient(
        api_key="k",
        api_secret="s",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    positions = client.get_equity_positions()
    assert len(positions) == 1
    assert positions[0]["symbol"] == "NVDA"
    assert positions[0]["quantity"] == 5.0
    assert positions[0]["avg_cost"] == 120.0


def test_auto_trade_risk_limits_idempotency_and_live_execution(tmp_path):
    from app.binance_equity.auto_executor import (
        AutoTradeSignalRequest,
        execute_strategy_signal,
        get_auto_trade_logs,
        update_auto_trade_config,
    )

    # 1. 配置风控上限: 单笔 $300，单日 2 笔，白名单 NVDA/AAPL，先走演练模式
    update_auto_trade_config({
        "enabled": True,
        "dry_run": True,
        "max_order_notional_usd": 300.0,
        "max_daily_orders": 2,
        "max_daily_notional_usd": 500.0,
        "allowed_symbols": ["NVDA", "AAPL"],
    }, data_dir=tmp_path)

    # 白名单拦截
    r_block = execute_strategy_signal(
        AutoTradeSignalRequest(strategy_name="s1", symbol="TSLA", side="BUY", notional_usd=100),
        data_dir=tmp_path,
    )
    assert r_block["status"] == "REJECTED"

    # 单笔超限拦截
    r_over = execute_strategy_signal(
        AutoTradeSignalRequest(strategy_name="s1", symbol="NVDA", side="BUY", notional_usd=400),
        data_dir=tmp_path,
    )
    assert r_over["status"] == "REJECTED"

    # 正常演练通过
    r_ok = execute_strategy_signal(
        AutoTradeSignalRequest(strategy_name="s1", symbol="NVDA", side="BUY", notional_usd=200),
        data_dir=tmp_path,
    )
    assert r_ok["status"] == "DRY_RUN_OK"

    # 幂等防重: 同日同策略同标的同方向必须跳过
    r_dup = execute_strategy_signal(
        AutoTradeSignalRequest(strategy_name="s1", symbol="NVDA", side="BUY", notional_usd=200),
        data_dir=tmp_path,
    )
    assert r_dup["status"] == "SKIPPED"

    # 切换为实盘执行 (Mock Binance client)
    update_auto_trade_config({"dry_run": False}, data_dir=tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/sapi/v1/equity/order/place":
            return httpx.Response(200, json={"status": "S", "orderId": "live-999", "clientOrderId": "cid-999"})
        return httpx.Response(404, json={})

    mock_client = BinanceEquityClient(
        api_key="k",
        api_secret="s",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    r_live = execute_strategy_signal(
        AutoTradeSignalRequest(strategy_name="s2", symbol="AAPL", side="BUY", notional_usd=250),
        data_dir=tmp_path,
        client=mock_client,
    )
    assert r_live["status"] == "EXECUTED"
    assert r_live["order_id"] == "live-999"
    assert len(get_auto_trade_logs(data_dir=tmp_path)) >= 5


def test_us_signal_seeds_and_monitor_auto_trade_bridge(tmp_path):
    from app.binance_equity.auto_executor import get_auto_trade_logs, update_auto_trade_config
    from app.strategy.monitor import MonitorRuleEngine
    from app.strategy.signal_seeds import SEED_SIGNALS

    # 1. 默认信号种子全部为纯美股通用信号，不含涨跌停字段
    assert len(SEED_SIGNALS) >= 10
    for sig in SEED_SIGNALS:
        for cond in sig["conditions"]:
            assert "limit_up_price" not in str(cond.get("right", ""))
            assert "limit_down_price" not in str(cond.get("right", ""))

    # 2. 监控命中美股标的自动触发 Binance auto_executor (Dry-Run)
    update_auto_trade_config(
        {"enabled": True, "dry_run": True, "max_order_notional_usd": 500.0},
        data_dir=tmp_path,
    )
    engine = MonitorRuleEngine()
    engine._data_dir = tmp_path
    engine._dispatch_binance_auto_trade([
        {
            "symbol": "NVDA",
            "rule_name": "US_Breakout_Rule",
            "event_type": "pool_entry",
            "summary": "NVDA 突破 20 日新高",
        },
        {
            "symbol": "600519.SH",  # A 股代码应自动忽略
            "rule_name": "Legacy_CN_Rule",
            "event_type": "pool_entry",
        },
    ])
    logs = get_auto_trade_logs(data_dir=tmp_path)
    assert len(logs) == 1
    assert logs[0]["symbol"] == "NVDA"
    assert logs[0]["side"] == "BUY"
    assert logs[0]["status"] == "DRY_RUN_OK"


def test_us_regime_phase_and_local_breadth(tmp_path):
    from datetime import date, timedelta
    from types import SimpleNamespace
    import polars as pl
    from app.services.us_regime import _compute_local_breadth, classify_us_market_phase

    # 1. 市场周期分类校验
    phase_bull, score_bull = classify_us_market_phase(
        vix_price=13.5, spy_change_pct=1.1, sector_adv_pct=81.8, above_ma50_pct=72.0,
    )
    assert phase_bull == "risk_on"
    assert score_bull >= 70

    phase_panic, score_panic = classify_us_market_phase(
        vix_price=34.2, spy_change_pct=-2.5, sector_adv_pct=9.1, above_ma50_pct=20.0,
    )
    assert phase_panic == "panic"
    assert score_panic <= 20

    # 2. 本地美股池宽度计算 (排除 .SH A 股残留)
    daily_dir = tmp_path / "kline_daily" / "date=2026-04-01"
    daily_dir.mkdir(parents=True)
    rows = []
    base = date(2026, 1, 2)
    for i in range(30):
        d = base + timedelta(days=i)
        rows.append({"symbol": "SPY", "date": d, "close": 500.0 + i * 1.5, "high": 502.0 + i * 1.5, "low": 498.0 + i * 1.5})
        rows.append({"symbol": "NVDA", "date": d, "close": 100.0 + i * 1.0, "high": 102.0 + i * 1.0, "low": 99.0 + i * 1.0})
        rows.append({"symbol": "TSLA", "date": d, "close": 250.0 - i * 0.5, "high": 252.0 - i * 0.5, "low": 248.0 - i * 0.5})
        rows.append({"symbol": "600519.SH", "date": d, "close": 1500.0, "high": 1510.0, "low": 1490.0})
    pl.DataFrame(rows).write_parquet(daily_dir / "part.parquet")

    fake_repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    breadth = _compute_local_breadth(fake_repo, history_days=20)
    assert breadth["available"] is True
    assert breadth["universe_size"] == 3  # SPY + NVDA + TSLA，不含 600519.SH
    assert breadth["advancers"] == 2
    assert breadth["decliners"] == 1
    assert breadth["above_ma20_pct"] is not None
    assert len(breadth["history"]) == 20


def test_us_sync_persists_adj_factors_and_minute(tmp_path, monkeypatch):
    from datetime import date, datetime, timedelta
    from types import SimpleNamespace
    import polars as pl
    from app.services import us_sync

    saved: dict[str, int] = {"daily": 0, "index_daily": 0, "enriched": 0, "index_inst": 0, "refreshed": 0}

    class FakeRepo:
        def __init__(self, data_dir):
            self.store = SimpleNamespace(data_dir=data_dir)

        def save_index_instruments(self, df):
            saved["index_inst"] += len(df)

        def append_daily(self, df):
            saved["daily"] += len(df)

        def append_index_daily(self, df):
            saved["index_daily"] += len(df)

        def append_enriched(self, df):
            saved["enriched"] += len(df)

        def refresh_index_views(self):
            saved["refreshed"] += 1

        def refresh_cache(self):
            saved["refreshed"] += 1

    class FakeUSProvider:
        def get_instruments(self, asset_type="stock"):
            return pl.DataFrame([
                {"symbol": "NVDA", "name": "NVIDIA", "exchange": "US", "asset_type": asset_type},
                {"symbol": "SPY", "name": "SPDR S&P 500", "exchange": "US", "asset_type": asset_type},
            ])

        def get_daily(self, symbols, start_time=None, end_time=None):
            base = date(2026, 2, 1)
            rows = []
            for sym in ("NVDA", "SPY"):
                for i in range(25):
                    d = base + timedelta(days=i)
                    c = 120.0 + i
                    rows.append({
                        "symbol": sym, "date": d,
                        "open": c - 1, "high": c + 1, "low": c - 2, "close": c,
                        "volume": 1_000_000.0, "amount": c * 1_000_000.0,
                    })
            return pl.DataFrame(rows)

        def get_adj_factors(self, symbols, start_time=None, end_time=None):
            return pl.DataFrame([
                {"symbol": "NVDA", "date": date(2026, 2, 10), "adj_factor": 1.0025, "source": "yfinance"},
            ])

        def get_minute(self, symbols, freq="5m"):
            t0 = datetime(2026, 2, 20, 9, 35)
            return pl.DataFrame([
                {
                    "symbol": "NVDA", "timestamp": int(t0.timestamp() * 1000), "datetime": t0,
                    "open": 130.0, "high": 131.0, "low": 129.5, "close": 130.8,
                    "volume": 50_000.0, "amount": 6_540_000.0,
                },
            ])

    monkeypatch.setattr(us_sync, "USMarketProvider", FakeUSProvider)
    res = us_sync.sync_us_universe_to_repo(
        FakeRepo(tmp_path), symbols=["NVDA"], days=60, include_minute=True, minute_freq="5m",
    )
    assert res["status"] == "ok"
    assert res["daily_rows"] == 50
    assert res["adj_factor_rows"] == 1
    assert res["minute_rows"] == 1
    assert saved["daily"] == 50
    assert saved["index_daily"] == 25
    assert (tmp_path / "instruments" / "instruments.parquet").exists()
    assert (tmp_path / "adj_factor" / "all.parquet").exists()
    assert (tmp_path / "kline_minute" / "date=2026-02-20" / "part.parquet").exists()


def test_us_universe_presets_and_pipeline_us_benchmark():
    import polars as pl
    from app.data_providers.us_universes import get_us_preset_symbols, list_us_presets
    from app.indicators.pipeline import _BENCHMARK_PREFERENCE, _bench_key_expr

    presets = {p["id"]: p for p in list_us_presets()}
    assert {"core", "nasdaq100", "sp500_top"}.issubset(presets.keys())
    assert len(get_us_preset_symbols("nasdaq100")) >= 100
    assert len(get_us_preset_symbols("sp500_top")) > len(get_us_preset_symbols("nasdaq100"))
    assert "US" in _BENCHMARK_PREFERENCE and _BENCHMARK_PREFERENCE["US"][0] == "SPY"

    df = pl.DataFrame({"symbol": ["NVDA", "AAPL", "600519.SH", "300750.SZ"]})
    out = df.select(_bench_key_expr().alias("bk"))["bk"].to_list()
    assert out == ["US", "US", "SH", "GEM"]


def test_us_scanner_movers_and_max_pain(monkeypatch):
    from app.services import us_scanner

    # 1. Max Pain 精确计算校验:
    # 100C OI=1000, 110C OI=500, 110P OI=1200, 120P OI=800
    # settle=100 -> 10*1200 + 20*800 = 28000
    # settle=110 -> 10*1000 + 10*800 = 18000 (最小!)
    # settle=120 -> 20*1000 + 10*500 = 25000
    chain = [
        {"strikePrice": 100.0, "contractType": "CALL", "openInterest": 1000},
        {"strikePrice": 110.0, "contractType": "CALL", "openInterest": 500},
        {"strikePrice": 110.0, "contractType": "PUT", "openInterest": 1200},
        {"strikePrice": 120.0, "contractType": "PUT", "openInterest": 800},
    ]
    assert us_scanner.compute_max_pain(chain) == 110.0

    # 2. 异动扫描 Gap% / 排序 / 标签校验
    class FakeProvider:
        def get_realtime(self, symbols):
            return [
                {"symbol": "NVDA", "last_price": 150.0, "prev_close": 140.0, "open": 145.0, "high": 152.0, "low": 144.0, "volume": 50_000_000, "change_pct": 7.14, "source": "yfinance"},
                {"symbol": "TSLA", "last_price": 230.0, "prev_close": 250.0, "open": 240.0, "high": 242.0, "low": 228.0, "volume": 30_000_000, "change_pct": -8.0, "source": "yfinance"},
            ]

    monkeypatch.setattr(us_scanner, "USMarketProvider", FakeProvider)
    res = us_scanner.scan_us_movers(symbols=["NVDA", "TSLA"], sort_by="gap_up", limit=10)
    assert res["total_scanned"] == 2
    assert res["rows"][0]["symbol"] == "NVDA"
    assert res["rows"][0]["gap_pct"] == 3.57
    assert "高开跳空" in res["rows"][0]["tags"]
    assert "强势大涨" in res["rows"][0]["tags"]
    assert res["rows"][1]["symbol"] == "TSLA"
    assert "低开跳空" in res["rows"][1]["tags"]




# ================================================================
# 6. 24x7 美股代币标的池 + 自研 Python 策略与回测框架导入执行测试
# ================================================================

def test_tokenized_universe_24x7_and_resolve():
    from app.binance_equity.tokenized_universe import get_tokenized_universe, resolve_token_symbol

    uni = get_tokenized_universe(query="NVDA")
    assert uni["trading_hours"] == "24x7"
    assert uni["quote_asset"] == "USDC"
    assert any(x["symbol"] == "NVDA" and x["token_symbol"] == "NVDAB" for x in uni["items"])

    tok = resolve_token_symbol("AAPL")
    assert tok["symbol"] == "AAPL"
    assert tok["token_symbol"] == "AAPLB"
    assert tok["trading_hours"] == "24x7"


def test_us_python_strategy_and_backtest_framework_end_to_end(tmp_path):
    from app.binance_equity.us_backtest_hub import (
        DEFAULT_US_BACKTEST_TEMPLATE,
        import_us_framework,
        list_us_frameworks,
        run_us_framework_backtest,
    )
    from app.binance_equity.us_strategy_hub import (
        DEFAULT_US_STRATEGY_TEMPLATE,
        import_us_strategy,
        list_us_strategies,
        run_us_strategy,
    )

    # 1. AST 安全拦截测试
    with pytest.raises(ValueError, match="安全拦截"):
        import_us_strategy("import subprocess\nMETA={'id':'bad'}\ndef generate_signals(a,b,c): return []", data_dir=tmp_path)

    with pytest.raises(ValueError, match="安全拦截"):
        import_us_framework("import subprocess\nFRAMEWORK_META={'id':'bad'}\ndef run_backtest(a,b,c): return {}", data_dir=tmp_path)

    # 2. 导入默认模板策略与回测框架
    st = import_us_strategy(DEFAULT_US_STRATEGY_TEMPLATE, data_dir=tmp_path)
    assert st["id"] == "us_momentum_breakout"
    assert len(list_us_strategies(data_dir=tmp_path)) == 1

    fw = import_us_framework(DEFAULT_US_BACKTEST_TEMPLATE, data_dir=tmp_path)
    assert fw["id"] == "us_tokenized_24x7_bt"
    assert len(list_us_frameworks(data_dir=tmp_path)) == 1

    # 3. 构造模拟历史行情测试选股与回测全链路
    fake_data = {}
    for sym, base, step in [("SPY", 500.0, 0.5), ("NVDA", 100.0, 1.8), ("AAPL", 180.0, 0.9)]:
        bars = []
        for i in range(30):
            px = base + i * step
            bars.append({
                "date": f"2026-10-{i+1:02d}",
                "open": px - 0.5,
                "high": px + 1.0,
                "low": px - 1.0,
                "close": px,
                "volume": 1_000_000.0,
            })
        fake_data[sym] = bars

    screen_res = run_us_strategy("us_momentum_breakout", market_data=fake_data, data_dir=tmp_path)
    assert screen_res["trading_hours"] == "24x7"
    assert screen_res["signal_count"] >= 2
    assert screen_res["signals"][0]["token_symbol"].endswith("B")

    bt_res = run_us_framework_backtest(
        framework_id="us_tokenized_24x7_bt",
        strategy_id="us_momentum_breakout",
        market_data=fake_data,
        data_dir=tmp_path,
    )
    assert bt_res["trading_hours"] == "24x7"
    assert bt_res["metrics"]["trade_count"] >= 1
    assert len(bt_res["equity_curve"]) == 30
    assert bt_res["trades"][0]["token_symbol"].endswith("B")


def test_position_mgmt_v23_engine_full_pipeline():
    import numpy as np
    import pandas as pd
    from app.binance_equity.position_mgmt_engine import (
        get_position_mgmt_catalog,
        run_position_mgmt_backtest,
    )

    catalog = get_position_mgmt_catalog()
    assert catalog["framework_installed"] is True
    assert "FixedRatioStrategy" in catalog["modules"]["positions"]
    assert "RotationStrategy" in catalog["modules"]["positions"]
    assert "DrawdownAdd" in catalog["modules"]["capital_flows"]
    assert "ScheduledDCA" in catalog["modules"]["capital_flows"]
    assert "MovingAverage" in catalog["modules"]["signals"]
    assert len(catalog["presets"]) >= 3

    # Build deterministic synthetic 160-day OHLCV map with a drawdown dip to test DrawdownAdd
    dates = pd.bdate_range("2025-01-02", periods=160)
    t = np.arange(160, dtype=float)
    dip = np.where((t >= 50) & (t <= 75), 1.0 - 0.22 * np.sin((t - 50) / 25.0 * np.pi), 1.0)
    ohlcv_map = {
        "NVDA": pd.DataFrame({"close": 100.0 * (1.0 + 0.0025 * t) * dip}, index=dates),
        "AAPL": pd.DataFrame({"close": 180.0 * (1.0 + 0.0012 * t) * dip}, index=dates),
        "MSFT": pd.DataFrame({"close": 380.0 * (1.0 + 0.0015 * t) * dip}, index=dates),
        "SPY": pd.DataFrame({"close": 500.0 * (1.0 + 0.0008 * t)}, index=dates),
    }

    res = run_position_mgmt_backtest(
        strategy_pool=[
            {
                "name": "动量子策略",
                "factor_type": "momentum",
                "lookback_days": 10,
                "hold_days": 5,
                "top_n": 2,
                "cap_weight": 0.6,
                "exit_cooldown": 1,
                "max_hold_days": 20,
                "re_timing_ma": 15,
                "symbols": ["NVDA", "AAPL", "MSFT"],
            },
            {
                "name": "低波防御",
                "factor_type": "low_vol",
                "lookback_days": 10,
                "hold_days": 5,
                "top_n": 1,
                "cap_weight": 0.4,
                "re_timing_ma": 0,
                "symbols": ["AAPL", "MSFT", "SPY"],
            },
        ],
        position_strategy="FixedRatioStrategy",
        rate_limit=0.5,
        initial_cash_usdc=10000.0,
        capital_flow={"name": "DrawdownAdd", "dd_threshold": 0.10, "original_ratio": 0.25},
        ohlcv_map=ohlcv_map,
    )

    assert res["metrics"]["cumulative_nav"] > 0
    assert res["metrics"]["ulcer_index"] >= 0
    assert res["metrics"]["total_invested_usdc"] >= 10000.0
    assert len(res["sub_strategies"]) == 2
    assert len(res["curve"]) == 160
    assert len(res["latest_holdings"]) >= 1
    assert all(h["trading_hours"] == "24x7" for h in res["latest_holdings"])
    assert any(h["token_symbol"].endswith("B") for h in res["latest_holdings"])

    # Also test RotationStrategy + ScheduledDCA
    res_rot = run_position_mgmt_backtest(
        strategy_pool=[
            {"name": "S1", "factor_type": "momentum", "lookback_days": 10, "hold_days": 5, "top_n": 1, "symbols": ["NVDA", "AAPL"]},
            {"name": "S2", "factor_type": "low_vol", "lookback_days": 10, "hold_days": 5, "top_n": 1, "symbols": ["MSFT", "SPY"]},
        ],
        position_strategy="RotationStrategy",
        rotation_lookback=10,
        initial_cash_usdc=10000.0,
        capital_flow={"name": "ScheduledDCA", "period_days": 30, "amount_usdc": 500.0},
        ohlcv_map=ohlcv_map,
    )
    assert len(res_rot["capital_flow_events"]) == 5
    assert res_rot["metrics"]["total_invested_usdc"] == 12500.0


def test_babiq_multirotation_and_69_momentum_factors():
    import numpy as np
    import pandas as pd
    from app.binance_equity.position_mgmt_engine import (
        get_position_mgmt_catalog,
        run_position_mgmt_backtest,
    )

    catalog = get_position_mgmt_catalog()
    pkgs = catalog["installed_packages"]
    assert pkgs["position_mgmt_trading"] is True
    assert pkgs["position_mgmt_trading"] is True
    assert pkgs["babiq_rotation"] is True
    assert pkgs["short_strategy_75107"] is True
    assert pkgs["short_strategy_82694"] is True
    assert "UpVolumeRatio" in catalog["modules"]["momentum_factors"]
    assert pkgs["momentum_factors_69"] >= 65
    assert "ClassicROC" in catalog["modules"]["momentum_factors"]
    assert "ClassicRSI" in catalog["modules"]["momentum_factors"]
    assert "MultiRotationStrategy" in catalog["modules"]["positions"]
    assert any(p["id"] == "babiq_qqq_brkb_rotation" for p in catalog["presets"])

    dates = pd.bdate_range("2025-01-02", periods=140)
    t = np.arange(140, dtype=float)
    ohlcv_map = {
        "QQQ": pd.DataFrame({
            "open": 480.0 * (1.0 + 0.002 * t),
            "high": 485.0 * (1.0 + 0.002 * t),
            "low": 475.0 * (1.0 + 0.002 * t),
            "close": 480.0 * (1.0 + 0.002 * t),
            "volume": 1_000_000.0,
        }, index=dates),
        "BRK.B": pd.DataFrame({
            "open": 420.0 * (1.0 + 0.001 * t),
            "high": 423.0 * (1.0 + 0.001 * t),
            "low": 418.0 * (1.0 + 0.001 * t),
            "close": 420.0 * (1.0 + 0.001 * t),
            "volume": 500_000.0,
        }, index=dates),
        "NVDA": pd.DataFrame({
            "open": 120.0 * (1.0 + 0.003 * t),
            "high": 122.0 * (1.0 + 0.003 * t),
            "low": 118.0 * (1.0 + 0.003 * t),
            "close": 120.0 * (1.0 + 0.003 * t),
            "volume": 2_000_000.0,
        }, index=dates),
        "SPY": pd.DataFrame({"close": 550.0 * (1.0 + 0.0012 * t)}, index=dates),
    }

    # Test BabiQ MultiRotationStrategy
    res_babiq = run_position_mgmt_backtest(
        strategy_pool=[
            {"name": "QQQ单标的", "factor_type": "only_symbol", "lookback_days": 20, "hold_days": 2, "top_n": 1, "symbols": ["QQQ"]},
            {"name": "BRK.B单标的", "factor_type": "only_symbol", "lookback_days": 20, "hold_days": 2, "top_n": 1, "symbols": ["BRK.B"]},
        ],
        position_strategy="MultiRotationStrategy",
        rate_limit=1.0,
        ohlcv_map=ohlcv_map,
    )
    assert res_babiq["metrics"]["cumulative_nav"] > 1.0
    assert len(res_babiq["curve"]) == 140

    # Test loading ClassicROC + ClassicRSI directly from untouched momentum_factors_69
    res_mom = run_position_mgmt_backtest(
        strategy_pool=[
            {"name": "ClassicROC 选股", "factor_type": "ClassicROC", "lookback_days": 10, "hold_days": 5, "top_n": 1, "symbols": ["QQQ", "BRK.B", "NVDA"]},
            {"name": "ClassicRSI 选股", "factor_type": "ClassicRSI", "lookback_days": 14, "hold_days": 5, "top_n": 1, "symbols": ["QQQ", "BRK.B", "NVDA"]},
        ],
        position_strategy="FixedRatioStrategy",
        ohlcv_map=ohlcv_map,
    )
    assert res_mom["metrics"]["cumulative_nav"] > 1.0


def test_tokenized_24x7_paper_trading_and_rebalance_reconcile(tmp_path):
    from app.binance_equity.tokenized_paper import (
        get_tokenized_paper_account,
        place_tokenized_paper_order,
        rebalance_tokenized_paper,
        reconcile_auto_trade_fills,
        reset_tokenized_paper_account,
    )

    acct0 = reset_tokenized_paper_account(initial_cash_usdc=50000.0, spread_bps=6.0, slippage_bps=2.0, data_dir=tmp_path)
    assert acct0["cash_usdc"] == 50000.0
    assert acct0["trading_hours"] == "24x7"

    # Fractional BUY with bid/ask spread + slippage
    buy_res = place_tokenized_paper_order(
        symbol="NVDA",
        side="BUY",
        notional_usdc=10000.0,
        price_override=125.0,
        data_dir=tmp_path,
    )
    fill = buy_res["fill"]
    assert fill["token_symbol"] == "NVDAB"
    assert fill["fill_price"] > 125.0  # ask + slippage
    assert fill["status"] == "PAPER_FILLED"
    assert len(buy_res["account"]["positions"]) == 1

    # One-click rebalance to 50% QQQ + 30% BRK.B (sells NVDA, buys QQQ + BRK.B)
    reb = rebalance_tokenized_paper(
        targets=[
            {"symbol": "QQQ", "weight_pct": 50.0},
            {"symbol": "BRK.B", "weight_pct": 30.0},
        ],
        price_overrides={"NVDA": 130.0, "QQQ": 500.0, "BRK.B": 450.0},
        data_dir=tmp_path,
    )
    assert reb["fills_count"] == 3
    held_syms = {p["symbol"] for p in reb["account"]["positions"]}
    assert held_syms == {"QQQ", "BRK.B"}
    assert reb["account"]["realized_pnl_usdc"] > 0  # sold NVDA at 130 vs ~125

    # Reconciliation summary
    rec = reconcile_auto_trade_fills(data_dir=tmp_path)
    assert rec["paper_trade_count"] == 4
    assert "checked_at" in rec


def test_position_mgmt_custom_date_range_and_no_lookahead_bfill():
    """Verify explicit start_date/end_date slicing, data_audit coverage, and no future-price bfill."""
    import pandas as pd
    import numpy as np
    from app.binance_equity.position_mgmt_engine import run_position_mgmt_backtest

    dates = pd.date_range("2024-01-02", periods=160, freq="B")
    rng = np.random.default_rng(7)
    def mk(start_idx=0):
        idx = dates[start_idx:]
        close = 100.0 * np.cumprod(1.0 + rng.normal(0.0005, 0.01, len(idx)))
        return pd.DataFrame({
            "open": close, "high": close * 1.01, "low": close * 0.99,
            "close": close, "volume": np.full(len(idx), 1_000_000.0),
        }, index=idx)

    # LATE lists 60 business days after start -> must trigger coverage warning and NOT bfill
    ohlcv_map = {"QQQ": mk(0), "SPY": mk(0), "LATE": mk(60)}
    res = run_position_mgmt_backtest(
        strategy_pool=[{
            "name": "test_sub",
            "factor_type": "momentum",
            "lookback_days": 10,
            "hold_days": 5,
            "top_n": 2,
            "cap_weight": 1.0,
            "symbols": ["QQQ", "LATE"],
        }],
        start_date="2024-01-15",
        end_date="2024-07-31",
        ohlcv_map=ohlcv_map,
    )
    audit = res["data_audit"]
    assert audit["adjusted"] is True
    assert audit["no_lookahead_bfill"] is True
    assert audit["start_date"] >= "2024-01-15"
    assert audit["end_date"] <= "2024-07-31"
    late_info = next(x for x in audit["symbols_detail"] if x["symbol"] == "LATE")
    assert late_info["missing_days"] > 0
    assert any("LATE" in w for w in audit["warnings"])


def test_us_paper_scheduler_strategy_switching(monkeypatch, tmp_path):
    """Verify 24x7 US tokenized paper supports free strategy switching, immediate rebalance, and scheduler start/stop."""
    from app.binance_equity import us_paper_scheduler as ups

    monkeypatch.setattr(ups, "_STATE_PATH", tmp_path / "us_paper_scheduler.json")

    def fake_bt(**kwargs):
        pos = kwargs.get("position_strategy")
        if pos == "MultiRotationStrategy":
            holdings = [{"symbol": "BRK.B", "token_symbol": "BRKBB", "weight_pct": 100.0, "target_usdc": 10000.0, "last_price": 560.0}]
        else:
            holdings = [{"symbol": "NVDA", "token_symbol": "NVDAX", "weight_pct": 50.0, "target_usdc": 5000.0, "last_price": 140.0}]
        return {
            "latest_holdings": holdings,
            "metrics": {"total_return_pct": 12.5, "annual_return_pct": 12.5, "max_drawdown_pct": -8.0, "sharpe_ratio": 1.1},
        }

    def fake_rebalance(targets, reason="test"):
        return {
            "status": "ok",
            "fills_count": len(targets),
            "fills": [],
            "account": {"cash_usdc": 0.0, "positions": [{"symbol": t["symbol"], "weight_pct": t["weight_pct"]} for t in targets]},
        }

    monkeypatch.setattr(ups, "run_position_mgmt_backtest", fake_bt)
    monkeypatch.setattr(ups, "rebalance_tokenized_paper", fake_rebalance)

    r1 = ups.start_us_paper_scheduler(preset_id="babiq_qqq_brkb_rotation", rebalance_interval_hours=24, run_immediately=True)
    assert r1["status"]["running"] is True
    assert r1["status"]["preset_id"] == "babiq_qqq_brkb_rotation"
    assert r1["fills_count"] == 1
    assert r1["latest_holdings"][0]["symbol"] == "BRK.B"

    r2 = ups.run_us_paper_strategy_once(preset_id="us_rotation_momentum", custom_symbols=["NVDA", "QQQ"], rebalance=True)
    assert r2["status"]["preset_id"] == "us_rotation_momentum"
    assert r2["status"]["custom_symbols"] == ["NVDA", "QQQ"]
    assert r2["latest_holdings"][0]["symbol"] == "NVDA"

    stopped = ups.stop_us_paper_scheduler()
    assert stopped["running"] is False
    assert stopped["run_count"] == 2
