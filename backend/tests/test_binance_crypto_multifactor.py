"""Unit & API tests for Binance Cryptocurrency Quantclass Multi-Factor Engine (Step 1)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.binance_crypto.factor_runner import (
    apply_filter_expr,
    compute_factor_matrix,
    compute_multi_factor_score,
    discover_all_factors,
    list_all_factors_metadata,
)
from app.binance_crypto.market_data import normalize_crypto_symbol, to_binance_raw_symbol
from app.binance_crypto.multi_factor_backtest import list_crypto_presets, run_crypto_multi_factor_backtest


def _make_synthetic_panel(n_bars: int = 120, freq: str = "1h") -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(42)
    ts = pd.date_range("2026-01-01", periods=n_bars, freq=freq)
    symbols = ["BTC-USDT", "ETH-USDT", "SOL-USDT", "BNB-USDT", "XRP-USDT", "DOGE-USDT"]

    btc_ret = rng.normal(0.0005, 0.01, size=n_bars)
    btc_close = 80000.0 * np.cumprod(1.0 + btc_ret)

    panel: dict[str, pd.DataFrame] = {}
    for idx, sym in enumerate(symbols):
        if sym == "BTC-USDT":
            close = btc_close.copy()
        else:
            drift = 0.0002 * (idx - 2)
            noise = rng.normal(drift, 0.015, size=n_bars)
            close = (100.0 * (idx + 1)) * np.cumprod(1.0 + 0.4 * btc_ret + noise)
        high = close * (1.0 + rng.uniform(0.001, 0.015, size=n_bars))
        low = close * (1.0 - rng.uniform(0.001, 0.015, size=n_bars))
        open_p = np.roll(close, 1)
        open_p[0] = close[0]
        vol = rng.uniform(1000, 50000, size=n_bars)
        qvol = vol * close
        df = pd.DataFrame(
            {
                "candle_begin_time": ts,
                "symbol": sym,
                "open": open_p,
                "high": high,
                "low": low,
                "close": close,
                "volume": vol,
                "quote_volume": qvol,
                "trade_num": rng.integers(100, 5000, size=n_bars).astype(float),
                "taker_buy_base_asset_volume": vol * rng.uniform(0.35, 0.65, size=n_bars),
                "taker_buy_quote_asset_volume": qvol * rng.uniform(0.35, 0.65, size=n_bars),
                "btc_close": btc_close,
                "symbol_spot": sym,
                "symbol_swap": sym,
            }
        )
        panel[sym] = df
    return panel


def test_symbol_normalization():
    assert normalize_crypto_symbol("btcusdt") == "BTC-USDT"
    assert normalize_crypto_symbol("ETH/USDT") == "ETH-USDT"
    assert normalize_crypto_symbol("SOL-USDT") == "SOL-USDT"
    assert to_binance_raw_symbol("BTC-USDT") == "BTCUSDT"


def test_discover_all_74_quantclass_factors():
    reg = discover_all_factors(force_refresh=True)
    assert len(reg) == 83
    assert 'OtherMarketNewCoin' in reg
    assert 'BtcRollingSmallCap' in reg
    assert 'TakerBuyQuoteRatio' in reg
    assert 'PctChangeMax' in reg
    assert 'VolumeSum' in reg
    assert "ClassicBias" in reg
    assert "ClassicBTCAlpha" in reg
    assert reg["ClassicBTCAlpha"].needs_btc is True
    assert "ClassicTwoRiskResidual" in reg
    assert reg["ClassicTwoRiskResidual"].is_cross is True
    assert "UpVolumeRatio" in reg
    assert "CorrBTC" in reg
    assert "BTCBias" in reg
    assert "HoursSinceSpotAndSwap" in reg
    assert "Volume" in reg
    assert len(list_all_factors_metadata()) == 83


def test_filter_expressions():
    mat = pd.DataFrame(
        {"A": [1.0, 10.0], "B": [2.0, 20.0], "C": [3.0, 30.0], "D": [4.0, np.nan]},
        index=pd.date_range("2026-01-01", periods=2, freq="1d"),
    )
    m_val = apply_filter_expr(mat, "val:>2")
    assert list(m_val.iloc[0]) == [False, False, True, True]
    assert bool(m_val.iloc[1]["D"]) is False

    m_pct = apply_filter_expr(mat, "pct:<=0.5", ascending=True)
    assert list(m_pct.iloc[0]) == [True, True, False, False]

    m_rank = apply_filter_expr(mat, "rank:<=2", ascending=True)
    assert list(m_rank.iloc[0]) == [True, True, False, False]


def test_all_four_factor_categories_and_composite_score():
    panel = _make_synthetic_panel(n_bars=120, freq="1h")
    syms = list(panel.keys())

    # 1. OHLCV time-series
    m1, d1 = compute_factor_matrix(panel, syms, "UpVolumeRatio", 14)
    assert d1["valid_ratio_pct"] > 90.0

    # 2. BTC-relative
    m2, d2 = compute_factor_matrix(panel, syms, "ClassicBTCAlpha", 20)
    assert d2["needs_btc"] is True
    assert d2["valid_ratio_pct"] > 70.0

    # 3. Cross-sectional panel factor
    m3, d3 = compute_factor_matrix(panel, syms, "ClassicTwoRiskResidual", 20)
    assert d3["is_cross"] is True
    assert d3["valid_ratio_pct"] > 50.0

    # 4. Pre-filter factor
    m4, d4 = compute_factor_matrix(panel, syms, "HoursSinceSpotAndSwap", 1)
    assert d4["valid_ratio_pct"] == 100.0

    eligible = m1.notna()
    comp = compute_multi_factor_score([(m1, False, 1.0), (m2, False, 1.0), (m3, False, 1.0)], eligible)
    assert comp.notna().sum().sum() > 0


def test_multi_factor_backtest_with_mocked_market_data(monkeypatch):
    panel = _make_synthetic_panel(n_bars=120, freq="1h")
    syms = list(panel.keys())

    def fake_fetch(*args, **kwargs):
        return panel, {
            "market_type": "swap",
            "interval": "1h",
            "sources": ["synthetic_test"],
            "requested_start": "2026-01-01",
            "requested_end": "2026-01-05",
            "actual_start": "2026-01-01 00:00",
            "actual_end": "2026-01-05 23:00",
            "total_bars": 120,
            "symbols_requested": len(syms),
            "symbols_loaded": len(syms),
            "btc_aligned": True,
            "no_lookahead_bfill": True,
            "coverage_by_symbol": {s: 100.0 for s in syms},
            "warnings": [],
        }

    monkeypatch.setattr("app.binance_crypto.multi_factor_backtest.fetch_crypto_ohlcv_bundle", fake_fetch)

    assert len(list_crypto_presets()) == 8

    # Pure-short 08_82694 preset with pre-filters & post-filter
    res_short = run_crypto_multi_factor_backtest(preset_id="crypto_82694_qinyueyin", symbols=syms)
    assert res_short["config"]["direction"] == "short_only"
    assert res_short["data_audit"]["no_lookahead_bfill"] is True
    assert len(res_short["equity_curve"]) == 120
    assert all(p["side"] == "SHORT" for p in res_short["latest_positions"])

    # Multi-factor long_short with time-series + BTC-relative + cross-section
    res_ls = run_crypto_multi_factor_backtest(preset_id="crypto_multifactor_long_short", symbols=syms)
    assert res_ls["config"]["direction"] == "long_short"
    assert len(res_ls["factor_diagnostics"]) == 3
    assert any(d["is_cross"] for d in res_ls["factor_diagnostics"])


def test_crypto_paper_long_short_and_rebalance(tmp_path):
    from app.binance_crypto.crypto_client import submit_crypto_live_order
    from app.binance_crypto.crypto_paper import (
        get_crypto_paper_summary,
        place_crypto_paper_order,
        rebalance_crypto_paper_to_weights,
        reset_crypto_paper_account,
    )

    ledger = tmp_path / "crypto_paper.json"
    s0 = reset_crypto_paper_account(initial_usdt=10000.0, ledger_path=ledger)
    assert s0["equity_usdt"] == 10000.0

    # Open SHORT on swap (pure-short strategy leg)
    r1 = place_crypto_paper_order(
        symbol="SOL-USDT",
        market_type="swap",
        side="SELL",
        notional_usdt=2000.0,
        leverage=2.0,
        price_override=200.0,
        ledger_path=ledger,
    )
    assert r1["trade"]["side"] == "SELL"
    assert len(r1["summary"]["positions"]) == 1
    assert r1["summary"]["positions"][0]["side"] == "SHORT"
    assert r1["summary"]["positions"][0]["qty"] == 10.0

    # Price drops from 200 -> 180 => SHORT gains +200 USDT unrealized
    s_mark = get_crypto_paper_summary(price_overrides={"SOL-USDT": 180.0}, ledger_path=ledger)
    assert s_mark["unrealized_pnl_usdt"] == 200.0

    # Spot shorting must be rejected
    with pytest.raises(ValueError, match="现货模式不支持做空"):
        place_crypto_paper_order(
            symbol="BTC-USDT",
            market_type="spot",
            side="SELL",
            notional_usdt=1000.0,
            price_override=80000.0,
            ledger_path=ledger,
        )

    # One-click rebalance to signed LONG/SHORT weights
    reb = rebalance_crypto_paper_to_weights(
        target_weights={"BTC-USDT": 0.4, "ETH-USDT": -0.3},
        market_type="swap",
        leverage=1.0,
        source_strategy="test_multifactor",
        price_overrides={"SOL-USDT": 180.0, "BTC-USDT": 80000.0, "ETH-USDT": 3000.0},
        ledger_path=ledger,
    )
    assert reb["executed_count"] == 3  # close SOL, open BTC LONG, open ETH SHORT
    pos_by_sym = {p["symbol"]: p for p in reb["summary"]["positions"]}
    assert "SOL-USDT" not in pos_by_sym
    assert pos_by_sym["BTC-USDT"]["side"] == "LONG"
    assert pos_by_sym["ETH-USDT"]["side"] == "SHORT"
    assert reb["summary"]["realized_pnl_usdt"] == 200.0

    # Live order dry_run preview (does not require API key)
    # Monkeypatch-free check using real price or fallback: just verify dry_run structure via monkeypatch in next test


def test_bar_count_precheck_and_quantclass_bridge(tmp_path, monkeypatch):
    from app.binance_crypto.quantclass_bridge import audit_strategy_for_live, export_quantclass_config
    from app.binance_crypto import crypto_client

    # 1h > 120 days must be blocked early with Chinese error
    with pytest.raises(ValueError, match="超过上限（365 天"):
        run_crypto_multi_factor_backtest(
            preset_id="crypto_82694_qinyueyin",
            interval="1h",
            start_date="2024-01-01",
            end_date="2026-01-01",
        )

    # ClassicTwoRiskResidual on 1d must be blocked early with Chinese error
    with pytest.raises(ValueError, match="仅支持 1h 小时线周期"):
        run_crypto_multi_factor_backtest(
            interval="1d",
            start_date="2025-06-01",
            end_date="2025-12-01",
            factor_list=[{"name": "ClassicTwoRiskResidual", "param": 14, "is_sort_asc": False, "weight": 1.0}],
        )

    # Pre-live audit + Quantclass config export
    audit = audit_strategy_for_live(
        market_type="swap",
        interval="1d",
        direction="short_only",
        leverage=0.5,
        factor_list=[{"name": "UpVolumeRatio", "param": 14, "is_sort_asc": False, "weight": 1.0}],
        filter_list=[{"name": "OtherMarketNewCoin", "param": 1, "expr": "val:>0", "ascending": True}],
        filter_list_post=[{"name": "BTCBias", "param": 20, "expr": "val:>0", "ascending": True}],
    )
    assert audit["blockers"] == 0
    assert audit["ready_for_paper"] is True

    code = export_quantclass_config(
        strategy_name="qinyueyin_test",
        market_type="swap",
        interval="1d",
        direction="short_only",
        leverage=0.5,
        select_coin_num=0.25,
        hold_period_bars=1,
        offset_count=1,
        factor_list=[{"name": "UpVolumeRatio", "param": 14, "is_sort_asc": False, "weight": 1.0}],
        filter_list=[],
        filter_list_post=[],
    )
    assert "strategy_list" in code
    assert "UpVolumeRatio" in code

    # Local API config persistence (isolated tmp path)
    monkeypatch.setattr(crypto_client, "CONFIG_PATH", tmp_path / "binance_api_config.json")
    st1 = crypto_client.save_binance_api_config(
        api_key="test_binance_key_123456",
        api_secret="test_binance_secret_7890",
        http_proxy="http://127.0.0.1:7890",
    )
    assert st1["configured"] is True
    assert st1["http_proxy"] == "http://127.0.0.1:7890"
    assert "123456" not in st1["api_key_masked"] or "…" in st1["api_key_masked"]
    st2 = crypto_client.save_binance_api_config(clear_keys=True)
    assert st2["configured"] is False


def test_gap2_75107_preset_defaults_to_other_market_new_coin():
    from app.binance_crypto.multi_factor_backtest import CRYPTO_PRESETS
    p75 = CRYPTO_PRESETS["crypto_75107_xiangdongliu"]
    flt_names = [f["name"] for f in p75["filter_list"]]
    assert "OtherMarketNewCoin" in flt_names


def test_gap3_cost_breakdown_and_survivorship_audit(monkeypatch):
    import app.binance_crypto.multi_factor_backtest as mfb
    panel = _make_synthetic_panel(n_bars=50, freq="1D")
    audit = {
        "market_type": "swap",
        "interval": "1d",
        "sources": ["synthetic_test"],
        "requested_start": "2025-01-01",
        "requested_end": "2025-02-20",
        "actual_start": "2025-01-01 00:00",
        "actual_end": "2025-02-19 00:00",
        "total_bars": 50,
        "symbols_requested": len(panel),
        "symbols_loaded": len(panel),
        "btc_aligned": True,
        "no_lookahead_bfill": True,
        "survivorship_audit": {
            "includes_delisted": False,
            "offline_data_dir": "",
            "note": "synthetic test audit",
        },
        "coverage_by_symbol": {s: 100.0 for s in panel},
        "warnings": [],
    }
    monkeypatch.setattr(mfb, "fetch_crypto_ohlcv_bundle", lambda **kwargs: (panel, audit))
    monkeypatch.setattr(mfb, "fetch_funding_rate_series", lambda *a, **kw: (pd.Series(dtype=float), "model_estimate"))

    res = mfb.run_crypto_multi_factor_backtest(
        preset_id="crypto_75107_xiangdongliu",
        symbols=list(panel.keys()),
        slippage_bps=3.0,
        enable_funding_rate=True,
        fallback_funding_rate_8h=0.0001,
    )
    cb = res["cost_breakdown"]
    assert cb["slippage_bps"] == 3.0
    assert cb["enable_funding_rate"] is True
    assert cb["total_slippage_pct"] >= 0.0
    assert cb["total_funding_pnl_pct"] >= 0.0  # pure-short receives positive funding
    assert "OtherMarketNewCoin" in [d["name"] for d in res["factor_diagnostics"]]
    assert "survivorship_audit" in res["data_audit"]
    assert isinstance(res["latest_target_weights"], dict)


def test_gap4_portfolio_combiner_and_scheduler(monkeypatch, tmp_path):
    import app.binance_crypto.multi_factor_backtest as mfb
    import app.binance_crypto.crypto_scheduler as sched
    from app.binance_crypto.portfolio_combiner import run_crypto_portfolio_backtest

    panel = _make_synthetic_panel(n_bars=45, freq="1D")
    audit = {
        "market_type": "swap",
        "interval": "1d",
        "sources": ["synthetic_test"],
        "requested_start": "2025-01-01",
        "requested_end": "2025-02-15",
        "actual_start": "2025-01-01 00:00",
        "actual_end": "2025-02-14 00:00",
        "total_bars": 45,
        "symbols_requested": len(panel),
        "symbols_loaded": len(panel),
        "btc_aligned": True,
        "no_lookahead_bfill": True,
        "survivorship_audit": {"includes_delisted": False, "offline_data_dir": "", "note": "test"},
        "coverage_by_symbol": {s: 100.0 for s in panel},
        "warnings": [],
    }
    monkeypatch.setattr(mfb, "fetch_crypto_ohlcv_bundle", lambda **kwargs: (panel, audit))
    monkeypatch.setattr(mfb, "fetch_funding_rate_series", lambda *a, **kw: (pd.Series(dtype=float), "model_estimate"))

    port = run_crypto_portfolio_backtest(
        preset_ids=["crypto_82694_qinyueyin", "crypto_75107_xiangdongliu"],
        allocation_mode="rotation",
        top_k=1,
        rotation_lookback_bars=10,
    )
    assert len(port["sub_strategies"]) == 2
    assert len(port["equity_curve"]) >= 10
    assert "crypto_82694_qinyueyin" in port["correlation_matrix"]

    # Test scheduler state persistence & dry_run cycle
    monkeypatch.setattr(sched, "STATE_PATH", tmp_path / "sched.json")
    st = sched.update_scheduler_config(enabled=False, mode="dry_run", preset_id="crypto_75107_xiangdongliu", interval_hours=4)
    assert st["mode"] == "dry_run"
    assert st["interval_hours"] == 4
    out = sched.run_scheduler_cycle_now(mode="dry_run")
    assert out["log"]["status"] == "OK"
    assert out["log"]["mode"] == "dry_run"


def test_gap5_environment_diagnostics():
    from app.binance_crypto.quantclass_bridge import get_environment_diagnostics
    diag = get_environment_diagnostics()
    assert diag["pyodide_used"] is False
    assert diag["registered_factors"] == 83
    assert diag["frameworks_intact"] is True
    assert diag["launcher_scripts_present"] is True
    assert diag["cache_writable"] is True


def test_1h_kline_portfolio_and_live_scheduler(monkeypatch, tmp_path):
    import app.binance_crypto.multi_factor_backtest as mfb
    import app.binance_crypto.crypto_scheduler as sched
    from app.binance_crypto.portfolio_combiner import run_crypto_portfolio_backtest

    panel = _make_synthetic_panel(n_bars=72, freq="1h")
    audit = {
        "market_type": "swap",
        "interval": "1h",
        "sources": ["synthetic_1h"],
        "requested_start": "2026-05-01",
        "requested_end": "2026-05-04",
        "actual_start": "2026-05-01 00:00",
        "actual_end": "2026-05-03 23:00",
        "total_bars": 72,
        "symbols_requested": len(panel),
        "symbols_loaded": len(panel),
        "btc_aligned": True,
        "no_lookahead_bfill": True,
        "survivorship_audit": {"includes_delisted": False, "offline_data_dir": "", "note": "1h test"},
        "coverage_by_symbol": {s: 100.0 for s in panel},
        "warnings": [],
    }
    monkeypatch.setattr(mfb, "fetch_crypto_ohlcv_bundle", lambda **kwargs: (panel, audit))
    monkeypatch.setattr(mfb, "fetch_funding_rate_series", lambda *a, **kw: (pd.Series(dtype=float), "model_estimate"))

    port = run_crypto_portfolio_backtest(
        preset_ids=["crypto_82694_qinyueyin", "crypto_75107_xiangdongliu"],
        allocation_mode="fixed_ratio",
        interval="1h",
    )
    assert port["interval"] == "1h"
    assert len(port["equity_curve"]) >= 48
    assert ":" in port["equity_curve"][0]["date"]  # full hourly timestamp preserved

    monkeypatch.setattr(sched, "STATE_PATH", tmp_path / "sched_1h.json")
    st = sched.update_scheduler_config(enabled=False, mode="dry_run", interval="1h", interval_hours=1)
    assert st["interval"] == "1h"
    assert st["interval_hours"] == 1
    out = sched.run_scheduler_cycle_now(mode="dry_run", interval="1h")
    assert out["log"]["status"] == "OK"
    assert out["log"]["interval"] == "1h"


def test_native_quantclass_live_trading_runner_and_zero_omission_factors(tmp_path):
    import os, subprocess, sys
    from app.binance_crypto.multi_factor_backtest import CRYPTO_PRESETS
    from app.binance_crypto.native_quantclass_runner import (
        POSITION_MGMT_TRADING_DIR,
        _materialize_native_overlay_packages,
        _preset_to_native_strategy_pool,
        audit_native_strategy_factors,
        get_native_trading_status,
        start_native_trading,
        validate_local_data_path,
    )

    # 1. Non-existent path check
    missing = validate_local_data_path(str(tmp_path / "does_not_exist"), kind="trading")
    assert missing["exists"] is False

    # 2. Existing realtime data directory check (strict BMAC subdirs: preprocess_1h_resample + exginfo)
    rt_dir = tmp_path / "coin_realtime_data"
    rt_dir.mkdir()
    (rt_dir / "spot").mkdir()
    not_ready = validate_local_data_path(str(rt_dir), kind="trading")
    assert not_ready["exists"] is True
    assert not_ready["ready"] is False
    (rt_dir / "preprocess_1h_resample").mkdir()
    (rt_dir / "exginfo").mkdir()
    ok = validate_local_data_path(str(rt_dir), kind="trading")
    assert ok["exists"] is True
    assert ok["ready"] is True
    assert set(ok["expected_matched"]) == {"preprocess_1h_resample", "exginfo"}

    # 3. Preset -> native strategy_pool mapping supports 1H & position strategies
    name, strategy_cfg, pool = _preset_to_native_strategy_pool("crypto_82694_qinyueyin", hold_period="1H")
    assert name == "crypto_82694_qinyueyin"
    assert strategy_cfg["hold_period"] == "1H"
    assert len(pool) == 1
    st0 = pool[0]["strategy_list"][0]
    assert st0["hold_period"] == "1H"
    assert st0["long_select_coin_num"] == 0
    assert st0["short_select_coin_num"] > 0

    # 4. Native trading status reports untouched live framework present
    nt = get_native_trading_status()
    assert nt["framework_present"] is True
    assert nt["running"] is False

    # 5. Safety guards
    with pytest.raises(ValueError, match="confirm_real_trading"):
        start_native_trading(
            realtime_data_path=str(rt_dir),
            is_simulate="none",
            confirm_real_trading=False,
        )

    with pytest.raises(ValueError, match="不存在"):
        start_native_trading(
            realtime_data_path=str(tmp_path / "missing_rt"),
            is_simulate="debug",
        )

    # 6. Materialize overlay for live trading and verify ALL coin + position + section + signal files exist
    rt_overlay = tmp_path / "rt_overlay"
    inv_rt = _materialize_native_overlay_packages(rt_overlay, POSITION_MGMT_TRADING_DIR)
    assert len(inv_rt["factors"]) >= 76
    assert "PctChange" in inv_rt["factors"]
    assert "OtherMarketNewCoin" in inv_rt["factors"]
    assert "其他市场新币" in inv_rt["factors"]
    assert "ClassicBTCAlpha" in inv_rt["factors"]
    assert "ClassicTwoRiskResidual" in inv_rt["sections"]
    assert "FixedRatioStrategy" in inv_rt["positions"]
    assert "RotationStrategy" in inv_rt["positions"]
    assert "MovingAverage" in inv_rt["signals"]

    # 7. Every built-in preset passes zero-omission audit for BOTH FixedRatioStrategy AND RotationStrategy
    for pid in CRYPTO_PRESETS:
        for pos_mode in ("FixedRatioStrategy", "RotationStrategy"):
            _, scfg, spool = _preset_to_native_strategy_pool(
                pid, hold_period="1H", position_strategy=pos_mode, rotation_factor="PctChange"
            )
            audit = audit_native_strategy_factors(scfg, spool, inv_rt)
            assert audit["all_present"] is True, f"{pid}/{pos_mode} missing: {audit['missing_items']}"

    # 8. Missing coin or position factor MUST be caught and blocked
    bad_audit = audit_native_strategy_factors(
        {"name": "RotationStrategy", "params": {"factor_list": [("NonExistentPosFactor", False, 24, 1)]}},
        [{"strategy_list": [{"factor_list": [("NonExistentCoinFactor", False, 14, 1)]}]}],
        inv_rt,
    )
    assert bad_audit["all_present"] is False
    assert any("NonExistentCoinFactor" in m for m in bad_audit["missing_items"])
    assert any("NonExistentPosFactor" in m for m in bad_audit["missing_items"])

    # 9. Simulate Windows ProcessPoolExecutor ('spawn') child process resolving native FactorHub in live framework
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(rt_overlay), str(POSITION_MGMT_TRADING_DIR)])
    check_script = """
from core.utils.factor_hub import FactorHub
for name in ("UpVolumeRatio", "CorrBTC", "BTCBias", "HoursSinceSpotAndSwap", "Volume", "OtherMarketNewCoin", "其他市场新币", "ClassicBias", "ClassicBTCAlpha", "PctChange"):
    f = FactorHub.get_by_name(name)
    assert f.is_cross is False, f"{name} should not be cross"
btc_alpha = FactorHub.get_by_name("ClassicBTCAlpha")
assert getattr(btc_alpha, "extra_data_dict", {}).get("coin-btc") == ["btc_close"]
sec = FactorHub.get_by_name("ClassicTwoRiskResidual")
assert sec.is_cross is True
print("LIVE_CHILD_PROCESS_FACTORHUB_OK")
"""
    proc = subprocess.run(
        [sys.executable, "-c", check_script],
        cwd=str(POSITION_MGMT_TRADING_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "LIVE_CHILD_PROCESS_FACTORHUB_OK" in proc.stdout


def test_native_bmac_realtime_data_center_present_and_status():
    from app.binance_crypto.native_quantclass_runner import (
        BMAC_REALTIME_DIR,
        get_native_bmac_status,
    )
    from app.binance_crypto.quantclass_bridge import get_environment_diagnostics

    assert (BMAC_REALTIME_DIR / "realtime_data.py").is_file()
    assert (BMAC_REALTIME_DIR / "config.py").is_file()

    diag = get_environment_diagnostics()
    fw_names = {f["name"]: f["present"] for f in diag["frameworks"]}
    assert fw_names.get("bmac_realtime_data") is True

    st = get_native_bmac_status()
    assert st["framework_present"] is True
    assert st["running"] is False
    assert st["storage_path"]


def test_multi_strategy_isolated_paper_accounts_and_scheduler(monkeypatch, tmp_path):
    import app.binance_crypto.crypto_paper as cp
    import app.binance_crypto.crypto_scheduler as sched

    # Isolate all state files inside tmp_path
    monkeypatch.setattr(cp, "LEDGER_PATH", tmp_path / "binance_crypto_paper.json")
    monkeypatch.setattr(cp, "ACCOUNTS_DIR", tmp_path / "crypto_paper_accounts")
    monkeypatch.setattr(cp, "ACCOUNTS_INDEX_PATH", tmp_path / "crypto_paper_accounts_index.json")
    monkeypatch.setattr(sched, "STATE_PATH", tmp_path / "crypto_scheduler_state.json")

    prices = {"BTC-USDT": 90000.0, "ETH-USDT": 3000.0, "SOL-USDT": 150.0}

    # 1. Create two distinct strategy sub-accounts
    acct_a = cp.create_crypto_paper_account(
        preset_id="crypto_75107_xiangdongliu",
        name="向东流 · 1H",
        interval="1h",
        leverage=1.0,
        initial_usdt=10000.0,
        account_id="acct_xiangdongliu_1h",
    )
    acct_b = cp.create_crypto_paper_account(
        preset_id="crypto_82694_qinyueyin",
        name="琴月阴 · 1H",
        interval="1h",
        leverage=1.0,
        initial_usdt=20000.0,
        account_id="acct_qinyueyin_1h",
    )
    assert acct_a["account"]["account_id"] == "acct_xiangdongliu_1h"
    assert acct_b["account"]["account_id"] == "acct_qinyueyin_1h"

    # 2. Rebalance A to BTC short, B to ETH long — verify 100% isolation
    reb_a = cp.rebalance_crypto_paper_to_weights(
        target_weights={"BTC-USDT": -0.5},
        market_type="swap",
        leverage=1.0,
        source_strategy="scheduler:crypto_75107_xiangdongliu",
        price_overrides=prices,
        account_id="acct_xiangdongliu_1h",
    )
    reb_b = cp.rebalance_crypto_paper_to_weights(
        target_weights={"ETH-USDT": 0.5, "SOL-USDT": -0.25},
        market_type="swap",
        leverage=1.0,
        source_strategy="scheduler:crypto_82694_qinyueyin",
        price_overrides=prices,
        account_id="acct_qinyueyin_1h",
    )
    assert reb_a["executed_count"] == 1
    assert reb_b["executed_count"] == 2

    sum_a = cp.get_crypto_paper_summary(price_overrides=prices, account_id="acct_xiangdongliu_1h")
    sum_b = cp.get_crypto_paper_summary(price_overrides=prices, account_id="acct_qinyueyin_1h")
    sum_def = cp.get_crypto_paper_summary(price_overrides=prices, account_id="default")

    assert [p["symbol"] for p in sum_a["positions"]] == ["BTC-USDT"]
    assert sum_a["positions"][0]["side"] == "SHORT"
    assert sorted(p["symbol"] for p in sum_b["positions"]) == ["ETH-USDT", "SOL-USDT"]
    assert sum_def["positions"] == []  # default account untouched

    # 3. Aggregate listing computes cross-strategy totals cleanly
    listed = cp.list_crypto_paper_accounts(price_overrides=prices)
    assert listed["totals"]["account_count"] == 3  # default + A + B
    assert listed["totals"]["positions_count"] == 3
    assert listed["totals"]["trades_count"] == 3

    # 4. Scheduler config is isolated per account_id
    st_a = sched.update_scheduler_config(
        account_id="acct_xiangdongliu_1h",
        enabled=False,
        mode="paper",
        preset_id="crypto_75107_xiangdongliu",
        interval="1h",
        interval_hours=1,
        leverage=1.0,
    )
    st_b = sched.update_scheduler_config(
        account_id="acct_qinyueyin_1h",
        enabled=False,
        mode="dry_run",
        preset_id="crypto_82694_qinyueyin",
        interval="4h",
        interval_hours=4,
        leverage=0.5,
    )
    assert st_a["preset_id"] == "crypto_75107_xiangdongliu"
    assert st_a["interval"] == "1h"
    assert st_b["preset_id"] == "crypto_82694_qinyueyin"
    assert st_b["interval"] == "4h"
    assert sched.get_scheduler_status("acct_xiangdongliu_1h")["preset_id"] == "crypto_75107_xiangdongliu"

    # 5. Deletion removes sub-account and refuses deleting default
    with pytest.raises(ValueError, match="不可删除"):
        cp.delete_crypto_paper_account("default")
    cp.delete_crypto_paper_account("acct_xiangdongliu_1h")
    sched.delete_scheduler_task("acct_xiangdongliu_1h")
    listed_after = cp.list_crypto_paper_accounts(price_overrides=prices)
    assert listed_after["totals"]["account_count"] == 2


def test_original_1h_presets_and_candle_close_scheduler(monkeypatch, tmp_path):
    """Verify faithful 1H original strategy params (82694 & 75107), UTC candle-close scheduling, and flat-cash rebalance."""
    from datetime import datetime, timezone
    import app.binance_crypto.multi_factor_backtest as mfb
    import app.binance_crypto.crypto_scheduler as sched
    import app.binance_crypto.crypto_paper as cp

    # 1. Verify 08_82694 & 06_75107 presets faithfully match original 1H perp parameters
    p82 = mfb.CRYPTO_PRESETS["crypto_82694_qinyueyin"]
    assert p82["market_type"] == "swap"
    assert p82["interval"] == "1h"
    assert p82["direction"] == "short_only"
    assert p82["leverage"] == 0.5
    assert p82["hold_period_bars"] == 24
    assert p82["offset_count"] == 24
    assert p82["fee_rate"] == 0.0006
    assert [f["param"] for f in p82["factor_list"]] == [300, 400, 500, 600]
    assert any(f["name"] == "CorrBTC" and f["expr"] == "pct:<0.1" for f in p82["filter_list"])
    assert any(f["name"] == "BTCBias" and f["param"] == 24 and f["expr"] == "val:>0" for f in p82["filter_list_post"])

    p75 = mfb.CRYPTO_PRESETS["crypto_75107_xiangdongliu"]
    assert p75["market_type"] == "swap"
    assert p75["interval"] == "1h"
    assert p75["direction"] == "short_only"
    assert p75["leverage"] == 0.5
    assert p75["hold_period_bars"] == 8
    assert p75["offset_count"] == 7
    assert p75["fee_rate"] == 0.0006
    assert p75["factor_list"] == [{"name": "Volume", "param": 100, "is_sort_asc": True, "weight": 1.0}]

    # 2. Verify strict UTC candle-close schedule calculation (+20s settlement buffer)
    t_mid = datetime(2026, 12, 14, 14, 35, 10, tzinfo=timezone.utc)
    assert sched.compute_next_candle_close_utc("1h", 1, now_utc=t_mid) == datetime(2026, 12, 14, 15, 0, 20, tzinfo=timezone.utc)
    assert sched.compute_next_candle_close_utc("4h", 4, now_utc=t_mid) == datetime(2026, 12, 14, 16, 0, 20, tzinfo=timezone.utc)
    assert sched.compute_next_candle_close_utc("1d", 24, now_utc=t_mid) == datetime(2026, 12, 15, 0, 0, 20, tzinfo=timezone.utc)

    # Just before buffer (14:00:05 < 14:00:20) should trigger at 14:00:20
    t_edge = datetime(2026, 12, 14, 14, 0, 5, tzinfo=timezone.utc)
    assert sched.compute_next_candle_close_utc("1h", 1, now_utc=t_edge) == datetime(2026, 12, 14, 14, 0, 20, tzinfo=timezone.utc)

    # 3. Verify scheduler persists signal_audit and closes positions cleanly when target_weights is empty (flat cash)
    monkeypatch.setattr(sched, "STATE_PATH", tmp_path / "sched_flat.json")
    monkeypatch.setattr(cp, "LEDGER_PATH", tmp_path / "paper_flat.json")
    cp.reset_crypto_paper_account(initial_usdt=10000.0, account_id="default")
    cp.place_crypto_paper_order(
        symbol="SOL-USDT",
        market_type="swap",
        side="SELL",
        notional_usdt=2000.0,
        leverage=0.5,
        price_override=150.0,
        account_id="default",
    )
    monkeypatch.setattr(cp, "_mark_prices", lambda syms, price_overrides=None: {s: 150.0 for s in syms})

    def fake_flat_bt(**kwargs):
        return {
            "latest_positions": [],
            "data_audit": {"sources": ["gate_usdt_perp"]},
            "signal_audit": {
                "latest_bar_time": "2026-12-14 14:00 UTC",
                "interval": "1h",
                "market_type": "swap",
                "sources": ["gate_usdt_perp"],
                "universe_count": 24,
                "pre_filter_passed_count": 2,
                "post_filter_passed_count": 0,
                "post_filter_passed": False,
                "selected_count": 0,
                "selected_symbols": [],
                "is_flat_cash": True,
            },
        }

    monkeypatch.setattr(sched, "run_crypto_multi_factor_backtest", fake_flat_bt)
    out = sched.run_scheduler_cycle_now(preset_id="crypto_82694_qinyueyin", mode="paper", interval="1h", leverage=0.5, account_id="default")
    assert out["log"]["status"] == "OK"
    assert "空仓观望" in out["log"]["detail"]
    assert "BTCBias" in out["log"]["detail"]
    assert out["status"]["last_signal_audit"]["is_flat_cash"] is True
    assert out["status"]["last_signal_audit"]["sources"] == ["gate_usdt_perp"]
    # Existing SOL-USDT short must have been closed to flat cash
    s_after = cp.get_crypto_paper_summary(price_overrides={"SOL-USDT": 150.0}, account_id="default")
    assert len(s_after["positions"]) == 0


def test_paper_and_live_close_all_endpoints(monkeypatch, tmp_path):
    """Verify one-click close-all endpoints for paper sub-accounts and live futures positions."""
    import app.binance_crypto.crypto_paper as cp
    import app.api.binance_crypto as api

    monkeypatch.setattr(cp, "DATA_CACHE_DIR", tmp_path)
    monkeypatch.setattr(cp, "ACCOUNTS_INDEX_PATH", tmp_path / "crypto_paper_accounts_index.json")
    monkeypatch.setattr(cp, "LEDGER_PATH", tmp_path / "paper_close_all.json")
    cp.reset_crypto_paper_account(initial_usdt=10000.0, account_id="default")
    cp.create_crypto_paper_account(
        preset_id="crypto_75107_xiangdongliu",
        name="向东流测试",
        interval="1h",
        leverage=0.5,
        initial_usdt=10000.0,
        account_id="sub_75107",
    )
    monkeypatch.setattr(cp, "_mark_prices", lambda syms, price_overrides=None: {s: 100.0 for s in syms})
    cp.place_crypto_paper_order(symbol="SOL-USDT", market_type="swap", side="SELL", notional_usdt=2000.0, leverage=0.5, price_override=100.0, account_id="default")
    cp.place_crypto_paper_order(symbol="ETH-USDT", market_type="swap", side="SELL", notional_usdt=2000.0, leverage=0.5, price_override=100.0, account_id="default")
    cp.place_crypto_paper_order(symbol="BNB-USDT", market_type="swap", side="SELL", notional_usdt=1500.0, leverage=0.5, price_override=100.0, account_id="sub_75107")

    # 1. Close all positions in 'default' only -> 'sub_75107' stays open
    res_one = api.post_paper_close_all(api.CryptoPaperCloseAllRequest(account_id="default"))
    assert res_one["ok"] is True
    assert res_one["total_closed_orders"] == 2
    by_id = {a["account_id"]: a for a in res_one["accounts_data"]["accounts"]}
    assert by_id["default"]["positions_count"] == 0
    assert by_id["default"]["trades_count"] == 4  # 2 opens + 2 closes preserved
    assert by_id["sub_75107"]["positions_count"] == 1

    # 2. Close all remaining positions across all accounts
    res_all = api.post_paper_close_all(api.CryptoPaperCloseAllRequest(account_id="__ALL__"))
    assert res_all["ok"] is True
    assert res_all["total_closed_orders"] == 1
    assert res_all["accounts_data"]["totals"]["positions_count"] == 0

    # 3. Live close-all dry_run & single symbol
    monkeypatch.setattr(
        api,
        "fetch_live_binance_account",
        lambda: {
            "configured": True,
            "futures_positions": [
                {"symbol": "BTC-USDT", "side": "SHORT", "qty": 0.05},
                {"symbol": "SOL-USDT", "side": "LONG", "qty": 5.0},
            ],
        },
    )
    calls = []

    def fake_live_order(**kwargs):
        calls.append(kwargs)
        return {"ok": True, "dry_run": kwargs.get("dry_run")}

    monkeypatch.setattr(api, "submit_crypto_live_order", fake_live_order)
    live_res = api.post_live_close_all(api.CryptoLiveCloseAllRequest(dry_run=True))
    assert live_res["ok"] is True
    assert live_res["closed_count"] == 2
    assert calls[0]["side"] == "BUY" and calls[0]["reduce_only"] is True
    assert calls[1]["side"] == "SELL" and calls[1]["reduce_only"] is True


def test_other_market_new_coin_hours_and_fee_6bps(monkeypatch, tmp_path):
    """Verify OtherMarketNewCoin computes real elapsed listing hours (<430h), 75107 select_coin_num=999, and 6bps swap fee."""
    import app.binance_crypto.factor_runner as fr
    import app.binance_crypto.multi_factor_backtest as mfb
    import app.binance_crypto.crypto_paper as cp

    assert mfb.CRYPTO_PRESETS["crypto_75107_xiangdongliu"]["select_coin_num"] == 999
    assert cp.FEE_BY_MARKET["swap"] == 0.0006

    # Fake listing times: NEWCOIN listed 100h before bar end (qualifies), OLDCOIN listed 1000h before (filtered out)
    end_ts = pd.Timestamp("2026-12-15 00:00:00")
    monkeypatch.setattr(
        fr,
        "_load_other_market_listing_times",
        lambda: {
            "NEWCOIN": end_ts - pd.Timedelta(hours=100),
            "OLDCOIN": end_ts - pd.Timedelta(hours=1000),
        },
    )
    panel = _make_synthetic_panel(n_bars=5, freq="1h")
    ts = pd.date_range(end_ts - pd.Timedelta(hours=4), periods=5, freq="1h")
    base_df = panel["SOL-USDT"].copy()
    base_df["candle_begin_time"] = ts
    test_panel = {
        "NEWCOIN-USDT": base_df.assign(symbol="NEWCOIN-USDT"),
        "OLDCOIN-USDT": base_df.assign(symbol="OLDCOIN-USDT"),
        "UNLISTED-USDT": base_df.assign(symbol="UNLISTED-USDT"),
    }
    mat, _ = fr.compute_factor_matrix(test_panel, list(test_panel.keys()), "OtherMarketNewCoin", 1)
    m_gt0 = fr.apply_filter_expr(mat, "val:>0")
    m_lt430 = fr.apply_filter_expr(mat, "val:<430")
    passed = m_gt0 & m_lt430
    assert bool(passed.iloc[-1]["NEWCOIN-USDT"]) is True
    assert bool(passed.iloc[-1]["OLDCOIN-USDT"]) is False
    assert bool(passed.iloc[-1]["UNLISTED-USDT"]) is False

    # Verify paper swap order charges 0.0006 (6 bps)
    monkeypatch.setattr(cp, "DATA_CACHE_DIR", tmp_path)
    monkeypatch.setattr(cp, "ACCOUNTS_INDEX_PATH", tmp_path / "idx.json")
    monkeypatch.setattr(cp, "LEDGER_PATH", tmp_path / "paper.json")
    cp.reset_crypto_paper_account(initial_usdt=10000.0, account_id="default")
    res = cp.place_crypto_paper_order(
        symbol="BTC-USDT",
        market_type="swap",
        side="SELL",
        notional_usdt=2000.0,
        leverage=0.5,
        price_override=50000.0,
        account_id="default",
    )
    assert res["trade"]["fee_usdt"] == 1.2  # 2000 * 0.0006


def test_btc_rolling_small_cap_94598_faithful_logic():
    """Verify 12_94598 BtcRollingSmallCap exact gate extension (72h), bottom-20% mcap, and flat-cash idle."""
    import app.binance_crypto.factor_runner as fr
    import app.binance_crypto.multi_factor_backtest as mfb

    p94 = mfb.CRYPTO_PRESETS["crypto_94598_btc_surge"]
    assert p94["market_type"] == "swap"
    assert p94["interval"] == "1h"
    assert p94["direction"] == "long_only"
    assert p94["leverage"] == 1.0
    assert p94["select_coin_num"] == 9999
    assert p94["hold_period_bars"] == 1
    assert p94["offset_count"] == 1
    assert p94["fee_rate"] == 0.0006
    assert p94["factor_list"][0]["name"] == "BtcRollingSmallCap"
    assert p94["factor_list"][0]["param"] == [0.05, 72, 0.20]
    assert p94["filter_list"][0]["expr"] == "val:>0"

    # Build 160 hourly bars:
    # - bars 0..39: BTC flat at 100 (no trigger)
    # - bar 40: BTC jumps from 100 to 106 (+6% > 5%) -> triggers gate for bars 40..111 (72 bars)
    # - bars 41..159: BTC stays flat at 106 -> gate expires at bar 112
    n = 160
    idx = pd.date_range("2026-12-01 00:00:00", periods=n, freq="1h")
    btc_close = np.full(n, 100.0)
    btc_close[40:] = 106.0

    syms = ["BTC-USDT"] + [f"C{i}-USDT" for i in range(1, 10)]  # 10 coins total -> floor(10 * 0.20) = 2 smallest
    panel = {}
    for i, sym in enumerate(syms):
        c = btc_close if sym == "BTC-USDT" else np.full(n, 10.0 + i)
        # C9 has smallest mcap (10), C8 second smallest (20), ..., BTC largest (1000)
        mcap = 1000.0 if sym == "BTC-USDT" else float((10 - i) * 10.0)
        panel[sym] = pd.DataFrame({
            "candle_begin_time": idx,
            "symbol": sym,
            "open": c,
            "high": c,
            "low": c,
            "close": c,
            "volume": 1000.0,
            "quote_volume": 10000.0,
            "circulating_mcap": mcap,
        })

    mat, diag = fr.compute_factor_matrix(panel, syms, "BtcRollingSmallCap", "0.05, 72, 0.20")
    assert diag["mcap_source"] == "panel_circulating_mcap"
    # Rolling 24h return > 5% triggers at bars 40..63 (repeated trigger extends 72h from bar 63 -> active 40..134 = 95 bars)
    assert diag["gate_active_bars"] == 95

    # Before trigger (bar 39): all 0.0 -> val:>0 selects 0 coins (flat cash)
    assert (mat.iloc[39] == 0.0).all()
    # Active window (bar 40 and extended bar 134): ONLY C8-USDT & C9-USDT are 1.0
    for bar_i in (40, 134):
        row = mat.iloc[bar_i]
        selected = [s for s in syms if row[s] > 0]
        assert selected == ["C8-USDT", "C9-USDT"]
    # Expired (bar 135): back to all 0.0 (flat cash)
    assert (mat.iloc[135] == 0.0).all()


def test_94134_taker_buy_factors_75107_2_filters_and_default_name_sync(monkeypatch, tmp_path):
    """Verify 94134 TakerBuyQuoteRatio/PctChangeMax/VolumeSum, 75107 exact 2 filters, perp base filter, and default name sync."""
    import app.binance_crypto.factor_runner as fr
    import app.binance_crypto.multi_factor_backtest as mfb
    import app.binance_crypto.crypto_paper as cp
    import app.binance_crypto.quantclass_bridge as qb

    # 1. 75107 has exact 2 filters matching original 06_75107/config.py
    p75 = mfb.CRYPTO_PRESETS["crypto_75107_xiangdongliu"]
    assert len(p75["filter_list"]) == 2
    assert [f["name"] for f in p75["filter_list"]] == ["OtherMarketNewCoin", "OtherMarketNewCoin"]

    # 2. TakerBuyQuoteRatio computes exact rolling taker_buy / quote_volume ratio
    panel = _make_synthetic_panel(n_bars=30, freq="1h")
    for sym, df in panel.items():
        df["quote_volume"] = 1000.0
        df["taker_buy_quote_asset_volume"] = 600.0 if sym == "BTC-USDT" else 300.0
    mat, diag = fr.compute_factor_matrix(panel, list(panel.keys()), "TakerBuyQuoteRatio", 24)
    assert diag["valid_ratio_pct"] == 100.0
    assert abs(float(mat.iloc[-1]["BTC-USDT"]) - 0.6) < 1e-6
    assert abs(float(mat.iloc[-1]["ETH-USDT"]) - 0.3) < 1e-6

    # 3. Stock tokens like SOXLB are rejected by _is_valid_crypto_base
    assert qb._is_valid_crypto_base("BTC") is True
    assert qb._is_valid_crypto_base("SOXLB") is False
    assert qb._is_valid_crypto_base("USDC") is False

    # 4. Default account name syncs when preset_id changes
    monkeypatch.setattr(cp, "DATA_CACHE_DIR", tmp_path)
    monkeypatch.setattr(cp, "ACCOUNTS_INDEX_PATH", tmp_path / "idx.json")
    monkeypatch.setattr(cp, "LEDGER_PATH", tmp_path / "paper.json")
    cp.reset_crypto_paper_account(initial_usdt=10000.0, account_id="default")
    cp.update_crypto_paper_account_meta("default", preset_id="crypto_94598_btc_surge", interval="1h", leverage=1.0)
    accts = cp.list_crypto_paper_accounts()
    assert accts["accounts"][0]["name"] == "默认策略账户 (BTC急涨小市值 · 1H)"
    cp.update_crypto_paper_account_meta("default", preset_id="crypto_82694_qinyueyin", interval="1h", leverage=0.5)
    accts2 = cp.list_crypto_paper_accounts()
    assert accts2["accounts"][0]["name"] == "默认策略账户 (琴月阴 · 1H)"


def test_93514_token_unlock_and_supply_factors(monkeypatch):
    """Verify 07_93514 untouched factors (本所现货标记, 流通量增加事件) + TokenUnlockEvent + 3 presets."""
    from app.binance_crypto.factor_runner import discover_all_factors, compute_factor_matrix, apply_filter_expr
    from app.binance_crypto.multi_factor_backtest import CRYPTO_PRESETS
    from app.binance_crypto.quantclass_bridge import audit_strategy_for_live
    from app.binance_crypto import token_unlock_data

    reg = discover_all_factors(force_refresh=True)
    assert len(reg) >= 82
    assert "本所现货标记" in reg
    assert "流通量增加事件" in reg
    assert "TokenUnlockEvent" in reg

    for pid in (
        "crypto_93514_unlock_short",
        "crypto_93514_unlock_long_perponly",
        "crypto_93514_supply_short",
    ):
        assert pid in CRYPTO_PRESETS
        preset = CRYPTO_PRESETS[pid]
        audit = audit_strategy_for_live(
            market_type=preset["market_type"],
            interval=preset["interval"],
            direction=preset["direction"],
            leverage=preset["leverage"],
            factor_list=preset["factor_list"],
            filter_list=preset["filter_list"],
            filter_list_post=preset["filter_list_post"],
        )
        assert audit["blockers"] == 0

    # Synthetic 100-hour panel for testing untouched 07_93514 factors & TokenUnlockEvent
    idx = pd.date_range("2026-12-01 00:00:00", periods=100, freq="1h")
    sup_a = np.full(100, 1000.0)
    sup_a[30:] = 1050.0  # +5% circulating supply jump at bar 30
    df_a = pd.DataFrame({
        "candle_begin_time": idx,
        "symbol": "STRK-USDT",
        "symbol_spot": "STRK-USDT",
        "circulating_supply": sup_a,
        "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 100.0, "quote_volume": 100.0,
    })
    df_b = pd.DataFrame({
        "candle_begin_time": idx,
        "symbol": "PERPONLY-USDT",
        "symbol_spot": "",
        "circulating_supply": np.full(100, 1000.0),
        "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 100.0, "quote_volume": 100.0,
    })
    panel = {"STRK-USDT": df_a, "PERPONLY-USDT": df_b}

    # 1. 本所现货标记 (untouched 07_93514)
    mat_spot, _ = compute_factor_matrix(panel, ["STRK-USDT", "PERPONLY-USDT"], "本所现货标记", 1)
    assert mat_spot["STRK-USDT"].iloc[-1] == 1
    assert mat_spot["PERPONLY-USDT"].iloc[-1] == 0

    # 2. 流通量增加事件 (untouched 07_93514)
    mat_sup, _ = compute_factor_matrix(panel, ["STRK-USDT", "PERPONLY-USDT"], "流通量增加事件", 0.01)
    assert pd.isna(mat_sup["STRK-USDT"].iloc[20])
    assert mat_sup["STRK-USDT"].iloc[30] == 1.0
    assert mat_sup["STRK-USDT"].iloc[-1] == 1.0
    assert mat_sup["PERPONLY-USDT"].isna().all()

    # 3. TokenUnlockEvent (B1 720H vs B2 72H & <= 20% cap)
    ev_ts_a = int(pd.Timestamp("2026-12-02 00:00:00").timestamp())  # bar 24
    ev_ts_b = int(pd.Timestamp("2026-12-04 00:00:00").timestamp())  # bar 72
    mock_events = {
        "STRK": [{"timestamp": ev_ts_a, "tokens": 30000.0, "unlock_ratio": 0.03, "unlock_type": "cliff", "category": "insiders"}],
        "PERPONLY": [{"timestamp": ev_ts_b, "tokens": 250000.0, "unlock_ratio": 0.25, "unlock_type": "cliff", "category": "insiders"}],
    }
    monkeypatch.setattr(
        token_unlock_data,
        "fetch_token_unlock_events_for_symbols",
        lambda syms, force_refresh=False: (mock_events, {"unlock_source": "mock"}),
    )
    mat_b1, _ = compute_factor_matrix(panel, ["STRK-USDT", "PERPONLY-USDT"], "TokenUnlockEvent", [720, 0.001, 10.0])
    assert pd.isna(mat_b1["STRK-USDT"].iloc[23])
    assert abs(mat_b1["STRK-USDT"].iloc[24] - 0.03) < 1e-6
    assert abs(mat_b1["PERPONLY-USDT"].iloc[-1] - 0.25) < 1e-6

    # B2 caps unlock_ratio <= 0.20 so PERPONLY (0.25) is excluded
    mat_b2, _ = compute_factor_matrix(panel, ["STRK-USDT", "PERPONLY-USDT"], "TokenUnlockEvent", [72, 0.001, 0.20])
    assert mat_b2["PERPONLY-USDT"].isna().all()
    assert abs(mat_b2["STRK-USDT"].iloc[24] - 0.03) < 1e-6
    assert pd.isna(mat_b2["STRK-USDT"].iloc[97])  # 73h > 72h window


def test_subaccount_scheduler_does_not_default_to_82694_and_detects_mismatch(tmp_path, monkeypatch):
    """Ensure named sub-accounts inherit/infer their own preset (never 82694) and mismatch is detected."""
    from app.binance_crypto import crypto_paper, crypto_scheduler

    monkeypatch.setattr(crypto_paper, "ACCOUNTS_INDEX_PATH", tmp_path / "crypto_paper_accounts.json")
    monkeypatch.setattr(crypto_paper, "ACCOUNTS_DIR", tmp_path / "crypto_paper_accounts")
    monkeypatch.setattr(crypto_paper, "LEDGER_PATH", tmp_path / "crypto_paper_ledger.json")
    monkeypatch.setattr(crypto_scheduler, "STATE_PATH", tmp_path / "crypto_scheduler_state.json")

    # 1. Create a 94598 sub-account without initializing scheduler state first
    crypto_paper.create_crypto_paper_account(
        preset_id="crypto_94598_btc_surge",
        name="crypto_94598_btc_surge",
        interval="1h",
        leverage=1.0,
        initial_usdt=10000.0,
        account_id="crypto_94598_btc_surge",
    )
    st = crypto_scheduler.get_scheduler_status(account_id="crypto_94598_btc_surge")
    assert st["preset_id"] == "crypto_94598_btc_surge"
    assert st["leverage"] == 1.0

    # 2. Even if an account_id has no meta row yet, inferring from ID matches 94598 instead of 82694
    st_inferred = crypto_scheduler.get_scheduler_status(account_id="acct_crypto_94598_btc_surge_1h")
    assert st_inferred["preset_id"] == "crypto_94598_btc_surge"

    # 3. Mismatch detection catches a 94598-named sub-account accidentally bound to 82694
    expected = crypto_paper.detect_account_preset_mismatch(
        account_id="crypto_94598_btc_surge",
        name="crypto_94598_btc_surge",
        actual_preset_id="crypto_82694_qinyueyin",
        valid_presets=["crypto_82694_qinyueyin", "crypto_94598_btc_surge"],
    )
    assert expected == "crypto_94598_btc_surge"

    # 4. No false positive when matched or on default account
    assert crypto_paper.detect_account_preset_mismatch(
        account_id="crypto_94598_btc_surge",
        name="crypto_94598_btc_surge",
        actual_preset_id="crypto_94598_btc_surge",
        valid_presets=["crypto_82694_qinyueyin", "crypto_94598_btc_surge"],
    ) is None
    assert crypto_paper.detect_account_preset_mismatch(
        account_id="default",
        name="默认策略账户 (琴月阴 · 1H)",
        actual_preset_id="crypto_94598_btc_surge",
        valid_presets=["crypto_82694_qinyueyin", "crypto_94598_btc_surge"],
    ) is None


def test_tradfi_perp_exclusion_in_crypto_universe():
    from app.binance_crypto.quantclass_bridge import _is_valid_crypto_base

    for bad in ("NVDA", "QQQ", "SPY", "MSTR", "MU", "SOXL", "XAU", "XAG", "SKHYNIX", "SNDK", "OPENAI", "SPCX", "IBIT", "TSMC"):
        assert _is_valid_crypto_base(bad) is False, f"{bad} should be excluded from crypto perp universe"
    for good in ("BTC", "ETH", "SOL", "ARB", "STRK", "PREDICT", "ZRO", "KAITO"):
        assert _is_valid_crypto_base(good) is True, f"{good} should be allowed in crypto perp universe"


def test_75107_live_listing_merge_and_universe_enrichment(monkeypatch):
    import time
    import pandas as pd
    import app.binance_crypto.factor_runner as fr
    import app.binance_crypto.quantclass_bridge as qb
    import app.binance_crypto.token_unlock_data as tud

    now = time.time()
    # Simulate a brand-new coin listed 24 hours ago on OKX/Gate
    fake_live = {"NEWCOIN": now - 24 * 3600.0, "OLDCOIN": now - 2000 * 3600.0}
    monkeypatch.setattr(tud, "fetch_live_other_market_listings", lambda force_refresh=False, **kw: fake_live)
    monkeypatch.setattr(qb, "fetch_all_active_swap_symbols", lambda **kw: ["BTC-USDT", "NEWCOIN-USDT", "OLDCOIN-USDT"])
    # Reset cache so live merge runs deterministically
    monkeypatch.setattr(fr, "_OTHER_MARKET_LISTING_TIMES_CACHE", None)
    monkeypatch.setattr(fr, "_OTHER_MARKET_CACHE_TS", 0.0)

    times = fr._load_other_market_listing_times(force_refresh=True)
    assert "NEWCOIN" in times
    age_h = (pd.Timestamp.now(tz="UTC").tz_localize(None) - times["NEWCOIN"]).total_seconds() / 3600.0
    assert 20.0 < age_h < 28.0

    enriched, meta = qb.enrich_symbols_for_preset("crypto_75107_xiangdongliu", ["BTC-USDT", "ETH-USDT"], market_type="swap")
    assert "NEWCOIN-USDT" in enriched
    assert "OLDCOIN-USDT" not in enriched
    assert meta["added_count"] == 1
    assert meta["added_symbols"] == ["NEWCOIN-USDT"]


def test_93514_unlock_enrichment_for_perponly_and_short(monkeypatch):
    import app.binance_crypto.quantclass_bridge as qb
    import app.binance_crypto.token_unlock_data as tud

    monkeypatch.setattr(qb, "fetch_all_active_swap_symbols", lambda **kw: ["BTC-USDT", "SMALLPERP-USDT", "BIGUNLOCK-USDT"])

    def _fake_discover(window_hours=72.0, active_swap_symbols=None, perp_only=False, min_ratio=0.0, max_candidates=30, **kw):
        if perp_only and window_hours <= 72.0:
            return ["SMALLPERP-USDT"]
        return ["BIGUNLOCK-USDT"]

    monkeypatch.setattr(tud, "discover_recent_unlock_swap_symbols", _fake_discover)

    en_long, meta_long = qb.enrich_symbols_for_preset(
        "crypto_93514_unlock_long_perponly", ["BTC-USDT", "ETH-USDT"], market_type="swap"
    )
    assert "SMALLPERP-USDT" in en_long
    assert meta_long["added_count"] == 1

    en_short, meta_short = qb.enrich_symbols_for_preset(
        "crypto_93514_unlock_short", ["BTC-USDT", "ETH-USDT"], market_type="swap"
    )
    assert "BIGUNLOCK-USDT" in en_short
    assert meta_short["added_count"] == 1


def test_paper_accounts_detects_ledger_strategy_mismatch_even_after_scheduler_fixed(monkeypatch, tmp_path):
    import app.binance_crypto.crypto_paper as cp
    import app.binance_crypto.crypto_scheduler as sched
    from app.api.binance_crypto import get_paper_accounts

    monkeypatch.setattr(cp, "LEDGER_PATH", tmp_path / "binance_crypto_paper.json")
    monkeypatch.setattr(cp, "ACCOUNTS_DIR", tmp_path / "crypto_paper_accounts")
    monkeypatch.setattr(cp, "ACCOUNTS_INDEX_PATH", tmp_path / "crypto_paper_accounts_index.json")
    monkeypatch.setattr(sched, "STATE_PATH", tmp_path / "crypto_scheduler_state.json")

    # Create a 94598 sub-account, then simulate an old trade from 82694 left in its ledger
    cp.create_crypto_paper_account(
        preset_id="crypto_94598_btc_surge",
        name="12_94598 BTC急涨做多小市值",
        account_id="crypto_94598_btc_surge",
    )
    cp.rebalance_crypto_paper_to_weights(
        target_weights={"BTC-USDT": -0.5},
        market_type="swap",
        leverage=3.0,
        source_strategy="scheduler:crypto_82694_qinyueyin",
        account_id="crypto_94598_btc_surge",
        price_overrides={"BTC-USDT": 90000.0},
    )
    # Even if scheduler is already corrected to 94598, get_paper_accounts MUST flag ledger_strategy_mismatch
    sched.update_scheduler_config(
        account_id="crypto_94598_btc_surge",
        enabled=False,
        mode="paper",
        preset_id="crypto_94598_btc_surge",
        interval="1h",
        interval_hours=1,
        leverage=1.0,
    )
    res = get_paper_accounts()
    acct = next(a for a in res["accounts"] if a["account_id"] == "crypto_94598_btc_surge")
    assert acct["preset_mismatch"] is False
    assert acct["ledger_strategy_mismatch"] is True
    assert "crypto_82694_qinyueyin" in acct["ledger_mismatch_presets"]


def test_equity_perp_catalog_150_plus_and_crypto_filter():
    from app.binance_crypto.equity_perp_catalog import get_equity_perp_catalog_summary
    from app.binance_crypto.quantclass_bridge import _is_valid_crypto_base

    cat = get_equity_perp_catalog_summary()
    assert cat["total_tradfi_perps"] >= 180
    assert cat["total_excluded_from_crypto"] >= 200
    assert "US_EQUITY" in cat["categories"]
    assert "HK_EQUITY" in cat["categories"]
    assert "KR_EQUITY" in cat["categories"]
    for sym in ("NVDA", "TSLA", "TENCENT", "SAMSUNG", "SMCI", "PLTR", "SQQQ", "XAU", "UNITREE", "HK0700"):
        assert _is_valid_crypto_base(sym) is False
    for crypto in ("BTC", "ETH", "SOL", "ARB", "SUI", "KAITO"):
        assert _is_valid_crypto_base(crypto) is True


def test_signal_scorecard_records_and_settles_horizons(monkeypatch, tmp_path):
    import app.binance_crypto.signal_scorecard as sc

    monkeypatch.setattr(sc, "SCORECARD_PATH", tmp_path / "scorecard.json")
    t0 = 1_700_000_000.0
    # Short ALT (-1.0) at $10 -> drops to $9 (+10% return!); BTC $50k -> $51k (+2%) -> Alpha +8%
    obs = sc.record_signal_observation(
        account_id="acct_short",
        preset_id="crypto_82694_qinyueyin",
        interval="1h",
        target_weights={"ALT-USDT": -1.0},
        entry_prices={"ALT-USDT": 10.0, "BTC-USDT": 50000.0},
        now_ts=t0,
    )
    assert obs is not None

    # After 2 hours: 1h horizon settles, 4h & 24h remain pending
    res_2h = sc.evaluate_signal_scorecard(
        account_id="acct_short",
        price_overrides={"ALT-USDT": 9.0, "BTC-USDT": 51000.0},
        now_ts=t0 + 2 * 3600.0,
    )
    assert res_2h["total_observations"] == 1
    h1 = res_2h["horizons"]["1h"]
    assert h1["settled_count"] == 1
    assert h1["win_rate_pct"] == 100.0
    assert abs(h1["avg_return_pct"] - 10.0) < 0.01
    assert abs(h1["avg_alpha_pct"] - 8.0) < 0.01
    assert res_2h["horizons"]["4h"]["settled_count"] == 0

    sc.clear_signal_scorecard("acct_short")
    after_clear = sc.evaluate_signal_scorecard(account_id="acct_short", now_ts=t0 + 3 * 3600.0)
    assert after_clear["total_observations"] == 0


def test_feed_health_and_position_review_route(monkeypatch, tmp_path):
    import pandas as pd
    import app.binance_crypto.crypto_paper as cp
    from app.api.binance_crypto import get_feeds_health_route, get_paper_position_review_route
    import app.api.binance_crypto as api_mod

    fh = get_feeds_health_route(probe=False)
    assert fh["total_count"] == 5
    ids = {f["id"] for f in fh["feeds"]}
    assert ids == {"binance", "gate", "okx", "defillama", "coingecko"}

    monkeypatch.setattr(cp, "LEDGER_PATH", tmp_path / "paper.json")
    monkeypatch.setattr(cp, "ACCOUNTS_DIR", tmp_path / "accounts")
    monkeypatch.setattr(cp, "ACCOUNTS_INDEX_PATH", tmp_path / "index.json")
    cp.create_crypto_paper_account("crypto_82694_qinyueyin", name="Test82694", account_id="t82694")
    cp.rebalance_crypto_paper_to_weights(
        target_weights={"ETH-USDT": -0.5},
        market_type="swap",
        leverage=2.0,
        source_strategy="scheduler:crypto_82694_qinyueyin",
        account_id="t82694",
        price_overrides={"ETH-USDT": 3000.0},
    )

    fake_df = pd.DataFrame({
        "candle_begin_time": pd.date_range("2026-12-18 00:00:00", periods=30, freq="1h"),
        "open": [3000.0] * 30,
        "high": [3050.0] * 30,
        "low": [2950.0] * 30,
        "close": [2980.0] * 30,
        "volume": [1000.0] * 30,
    })
    monkeypatch.setattr(
        api_mod,
        "fetch_crypto_ohlcv_bundle",
        lambda **kw: ({"ETH-USDT": fake_df}, {"sources": ["mock_ohlcv"]}),
    )
    rev = get_paper_position_review_route(symbol="ETH-USDT", account_id="t82694", interval="1h", bars=24)
    assert rev["symbol"] == "ETH-USDT"
    assert len(rev["bars"]) == 24
    assert rev["position"] is not None
    assert rev["position"]["side"] == "SHORT"
    assert len(rev["trades"]) == 1


def test_market_regime_classifier_trend_range_volatile():
    from app.binance_crypto.market_regime import classify_regime_from_ohlcv

    idx = pd.date_range("2026-01-01 00:00:00", periods=140, freq="1h")

    # 1. Strong uptrend -> state == "trend", direction == "long"
    base_up = np.linspace(100.0, 220.0, 140)
    df_up = pd.DataFrame({
        "candle_begin_time": idx,
        "open": base_up * 0.999,
        "high": base_up * 1.004,
        "low": base_up * 0.996,
        "close": base_up,
        "volume": 1000.0,
    })
    r_up = classify_regime_from_ohlcv(df_up)
    assert r_up["status"] == "ready"
    assert r_up["state"] == "trend"
    assert r_up["direction"] == "long"
    assert r_up["suggested_leverage_scale"] == 1.0
    assert r_up["adx"] >= 25.0

    # 2. Tight sideways range -> state == "range"
    osc = 100.0 + 0.15 * np.sin(np.arange(140) * 1.1)
    df_rng = pd.DataFrame({
        "candle_begin_time": idx,
        "open": osc,
        "high": osc + 0.25,
        "low": osc - 0.25,
        "close": osc,
        "volume": 1000.0,
    })
    r_rng = classify_regime_from_ohlcv(df_rng)
    assert r_rng["status"] == "ready"
    assert r_rng["state"] == "range"
    assert r_rng["adx"] < 20.0

    # 3. Extreme volatility spike (ATR% >= 5%) -> state == "volatile", suggested_leverage_scale == 0.5
    spike = np.full(140, 100.0)
    high_v = spike.copy()
    low_v = spike.copy()
    high_v[-20:] = 109.0
    low_v[-20:] = 91.0
    df_vol = pd.DataFrame({
        "candle_begin_time": idx,
        "open": spike,
        "high": high_v,
        "low": low_v,
        "close": spike,
        "volume": 1000.0,
    })
    r_vol = classify_regime_from_ohlcv(df_vol)
    assert r_vol["status"] == "ready"
    assert r_vol["state"] == "volatile"
    assert r_vol["suggested_leverage_scale"] == 0.5
    assert r_vol["atr_pct"] >= 5.0


def test_taker_buy_ratio_direct_and_clv_fallback():
    import app.binance_crypto.factor_runner as fr

    reg = fr.discover_all_factors(force_refresh=True)
    assert "TakerBuyRatio" in reg

    idx = pd.date_range("2026-12-01 00:00:00", periods=30, freq="1h")
    # 1. Direct taker_buy_base_asset_volume
    df_direct = pd.DataFrame({
        "candle_begin_time": idx,
        "symbol": "BTC-USDT",
        "open": 100.0, "high": 105.0, "low": 95.0, "close": 100.0,
        "volume": 200.0,
        "quote_volume": 20000.0,
        "taker_buy_base_asset_volume": 150.0,
    })
    mat_d, diag_d = fr.compute_factor_matrix({"BTC-USDT": df_direct}, ["BTC-USDT"], "TakerBuyRatio", 24)
    assert diag_d["valid_ratio_pct"] >= 70.0
    assert abs(float(mat_d.iloc[-1]["BTC-USDT"]) - 0.75) < 1e-6

    # 2. Honest CLV fallback when taker-buy columns are absent: (close - low)/(high - low) = (104-95)/(105-95) = 0.9
    df_clv = pd.DataFrame({
        "candle_begin_time": idx,
        "symbol": "ETH-USDT",
        "open": 100.0, "high": 105.0, "low": 95.0, "close": 104.0,
        "volume": 200.0,
        "quote_volume": 20000.0,
    })
    mat_c, diag_c = fr.compute_factor_matrix({"ETH-USDT": df_clv}, ["ETH-USDT"], "TakerBuyRatio", 24)
    assert diag_c["valid_ratio_pct"] >= 70.0
    assert abs(float(mat_c.iloc[-1]["ETH-USDT"]) - 0.9) < 1e-6


def test_kline_continuity_audit_detects_gaps_and_stale_symbols():
    from app.binance_crypto.kline_audit import audit_panel_continuity

    idx_clean = pd.date_range("2026-12-10 00:00:00", periods=48, freq="1h")
    # Drop 3 bars in the middle -> 1 gap event with 3 missing bars
    idx_gapped = idx_clean.delete([20, 21, 22])
    # End 5 hours earlier -> stale by 5 bars
    idx_stale = idx_clean[:-5]

    def _mk(ts):
        return pd.DataFrame({
            "candle_begin_time": ts,
            "open": 1.0, "high": 1.1, "low": 0.9, "close": 1.0, "volume": 10.0,
        })

    audit = audit_panel_continuity(
        {"BTC-USDT": _mk(idx_clean), "GAP-USDT": _mk(idx_gapped), "STALE-USDT": _mk(idx_stale)},
        interval="1h",
    )
    assert audit["checked_symbols"] == 3
    assert audit["clean_symbols"] == 1
    assert audit["gapped_count"] == 1
    assert audit["stale_count"] == 1
    assert audit["total_missing_bars"] == 3
    assert audit["gapped_symbols"][0]["symbol"] == "GAP-USDT"
    assert audit["stale_symbols"][0]["symbol"] == "STALE-USDT"
    assert audit["status"] == "degraded"


def test_proxy_detect_env_and_feed_health_integration(monkeypatch):
    from app.binance_crypto.proxy_detect import detect_system_proxy, _normalize_proxy_url
    from app.binance_crypto.feed_health import get_data_feed_health

    assert _normalize_proxy_url("http=127.0.0.1:7890;https=127.0.0.1:7891") == "http://127.0.0.1:7891"
    monkeypatch.setenv("HTTPS_PROXY", "127.0.0.1:7890")
    res = detect_system_proxy()
    assert res["detected"] is True
    assert res["source"] == "env:HTTPS_PROXY"
    assert res["proxy_url"] == "http://127.0.0.1:7890"
    assert res["localhost_bypassed"] is True

    fh = get_data_feed_health(active_probe=False)
    assert "proxy" in fh
    assert fh["proxy"]["detected"] is True


def test_crypto_monitor_bridge_emits_and_deduplicates_alerts(tmp_path):
    from app.binance_crypto.monitor_bridge import (
        emit_crypto_rebalance_events,
        check_and_emit_crypto_system_alerts,
        _LAST_EMIT_TS,
    )
    from app.services import alert_store

    _LAST_EMIT_TS.clear()

    # 1. Rebalance + degraded K-line continuity -> 2 events in alerts.jsonl
    ev1 = emit_crypto_rebalance_events(
        account_id="acct_82694",
        preset_id="crypto_82694_qinyueyin",
        mode="paper",
        selected_symbols=["SOL-USDT", "ARB-USDT"],
        orders_count=2,
        signal_audit={
            "kline_continuity": {
                "status": "degraded",
                "clean_ratio_pct": 75.0,
                "gapped_count": 2,
                "stale_count": 1,
                "total_missing_bars": 8,
            }
        },
        data_dir=tmp_path,
    )
    assert len(ev1) == 2
    assert {e["type"] for e in ev1} == {"crypto_rebalance", "crypto_kline_gap"}

    # 2. System sweep: BTC volatile + account mismatch -> 2 events, then deduplicated within cooldown
    ev2 = check_and_emit_crypto_system_alerts(
        regime={"symbol": "BTC-USDT", "interval": "1h", "state": "volatile", "atr_pct": 5.4, "volatility_percentile": 98.0},
        feed_health={"feeds": [{"id": "gate", "label": "Gate", "status": "ok"}]},
        accounts=[{"account_id": "crypto_94598_btc_surge", "name": "94598", "preset_mismatch": True, "expected_preset_id": "crypto_94598_btc_surge"}],
        cooldown_sec=3600.0,
        data_dir=tmp_path,
    )
    assert len(ev2) == 2
    assert {e["type"] for e in ev2} == {"crypto_regime_volatile", "crypto_account_mismatch"}

    ev2_dup = check_and_emit_crypto_system_alerts(
        regime={"symbol": "BTC-USDT", "interval": "1h", "state": "volatile", "atr_pct": 5.4, "volatility_percentile": 98.0},
        feed_health={"feeds": [{"id": "gate", "label": "Gate", "status": "ok"}]},
        accounts=[{"account_id": "crypto_94598_btc_surge", "name": "94598", "preset_mismatch": True, "expected_preset_id": "crypto_94598_btc_surge"}],
        cooldown_sec=3600.0,
        data_dir=tmp_path,
    )
    assert len(ev2_dup) == 0

    stored = alert_store.list_recent(tmp_path, source="crypto")
    assert len(stored) == 4
