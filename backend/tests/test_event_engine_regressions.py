"""Regression test suite for Event State Machine (v19-v25) & P0 Risk Gate.

Runs with stdlib unittest (no pytest required):
    cd backend && .venv/bin/python -m unittest tests/test_event_engine_regressions.py -v
"""
from __future__ import annotations

import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.api import equity_audit
from app.services import event_engine as ee
from app.services import risk_gate as rg
from app.services.auto_trader import _atomic_write_json, _state_path


def _make_bars(symbol: str = "BTCUSDT", base: float = 95000.0, n: int = 30) -> list[dict]:
    return [
        {
            "time": 1700000000 + i * 3600,
            "open": base + i * 10.0,
            "high": base + i * 10.0 + 400.0,
            "low": base + i * 10.0 - 400.0,
            "close": base + i * 10.0 + 50.0,
            "volume": 1000.0,
            "closed": True,
        }
        for i in range(n)
    ]


class TestEventEnginePastBugRegressions(unittest.TestCase):
    """Turn every bug fixed in v20-v25 into a deterministic automated test."""

    def test_v20_save_config_preserves_key_and_never_leaks_plaintext(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            secret = "jin10_secret_token_xyz_12345"
            saved = ee.save_event_config(d, {"jin10_api_key": secret, "channels": "main,binance", "max_daily_calls": 40})
            self.assertTrue(saved["jin10_configured"])
            self.assertNotIn(secret, json.dumps(saved))

            # Updating unrelated fields with __KEEP__ must preserve the stored key
            saved2 = ee.save_event_config(d, {"jin10_api_key": "__KEEP__", "channels": "main,macro", "max_daily_calls": 56})
            self.assertTrue(saved2["jin10_configured"])
            raw_cfg = ee.load_event_config(d)
            self.assertEqual(raw_cfg["jin10_api_key"], secret)

            pub = ee.get_public_event_state(d, symbol="NVDA", market="US")
            self.assertTrue(pub["config"]["jin10_configured"])
            self.assertNotIn(secret, json.dumps(pub))
            # news_sources must expose available + reason keys
            for src in ("eqn", "jin10"):
                self.assertIn("available", pub["news_sources"][src])
                self.assertIn("reason", pub["news_sources"][src])

    def test_v21_coalesce_dedups_and_keeps_higher_tier(self) -> None:
        now = time.time()
        batch = [
            {"no": "1", "channel": "main", "title": "Fed cuts rates by 50bps emergency", "signal_tier": "T2_CONTEXT", "published_at": now - 10},
            {"no": "2", "channel": "main", "title": "Fed cuts rates by 25bps emergency", "signal_tier": "T0_EMERGENCY", "published_at": now},
        ]
        out = ee.coalesce_digest_batch(batch)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["signal_tier"], "T0_EMERGENCY")

    def test_v22_ashare_noise_blocked_and_us_catalyst_accepted(self) -> None:
        now = time.time()
        allowed = {"main", "binance", "jin10_flash"}

        ok_cn, reason_cn, _, _ = ee.classify_news_item(
            {
                "channel": "jin10_flash",
                "title": "【湖南黄金：披露发行股份购买资产并募集关联交易草案】",
                "description": "金十数据12月23日讯，A股公司公告",
                "published_at": now,
            },
            allowed,
            now,
        )
        self.assertFalse(ok_cn)
        self.assertEqual(reason_cn, "A股公司公告噪音")

        ok_nvda, _, tier_nvda, syms_nvda = ee.classify_news_item(
            {
                "channel": "jin10_flash",
                "title": "美媒：英伟达打折加插队供货，锁定SpaceX巨额订单",
                "description": "英伟达(NVDA.O)向SpaceX提供芯片折扣",
                "published_at": now,
            },
            allowed,
            now,
        )
        self.assertTrue(ok_nvda)
        self.assertIn("NVDA", syms_nvda)
        self.assertIn(tier_nvda, ("T0_EMERGENCY", "T1_DIRECT"))

    def test_v23_arm_plan_logs_reject_and_shadow_tracking(self) -> None:
        now = time.time()
        state = ee._initial_state()
        struct = {"available": True, "symbol": "NVDA", "last_close": 135.0, "atr1h_pct": 1.2}

        # Too-narrow stop must be rejected and recorded in rejected_plans
        bad = {
            "symbol": "NVDA",
            "side": "long",
            "confidence": 0.75,
            "entry_low": 134.0,
            "entry_high": 135.0,
            "structure_price": 133.5,
            "stop_price": 133.0,  # ~1.1% < swing ATR floor
            "take_profit_price": 150.0,
        }
        self.assertFalse(ee._arm_plan(state, bad, struct, now))
        self.assertTrue(len(state["rejected_plans"]) >= 1)

        # Valid plan arms AND appends a tracking row to shadow_results
        good = {
            "symbol": "NVDA",
            "side": "long",
            "confidence": 0.75,
            "entry_low": 134.0,
            "entry_high": 135.0,
            "structure_price": 130.5,
            "stop_price": 124.5,
            "take_profit_price": 156.0,
            "reason": "SpaceX order catalyst",
        }
        self.assertTrue(ee._arm_plan(state, good, struct, now))
        self.assertEqual(state["plans"]["NVDA"]["status"], "armed")
        self.assertEqual(state["shadow_results"][-1]["outcome"], "tracking")
        self.assertEqual(state["shadow_results"][-1]["symbol"], "NVDA")

    def test_v24_apply_paper_uses_correct_risk_gate_sig_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            st = ee.load_event_state(d)
            st["plans"] = {
                "BTCUSDT": {
                    "id": "P_BTC_1",
                    "symbol": "BTCUSDT",
                    "side": "long",
                    "entry_zone": [94800.0, 95200.0],
                    "stop_price": 92500.0,
                    "take_profit_price": 101000.0,
                    "status": "armed",
                    "reason": "regression test",
                }
            }
            ee.save_event_state(d, st)

            with patch.object(equity_audit._app_settings, "data_dir", str(d)):
                req = equity_audit.EventApplyPaperRequest(
                    plan_id="P_BTC_1",
                    symbol="BTCUSDT",
                    equity_usd=100000.0,
                )
                r1 = equity_audit.equity_audit_events_apply_paper(req)
                json.dumps(r1)  # Must be JSON-serializable (no raw dataclass!)
                self.assertTrue(r1["ok"])
                self.assertTrue(r1["allowed"])
                self.assertFalse(r1["duplicate"])
                self.assertGreater(r1["order"]["qty"], 0)

                r2 = equity_audit.equity_audit_events_apply_paper(req)
                json.dumps(r2)
                self.assertTrue(r2["ok"])
                self.assertTrue(r2["duplicate"])

    def test_v25_arm_plan_rejects_stale_hallucinated_price_and_cross_symbol_atr(self) -> None:
        now = time.time()
        state = ee._initial_state()
        btc_struct = {"available": True, "symbol": "BTCUSDT", "last_close": 95000.0, "atr1h_pct": 1.0}

        # Stale price (47280 vs 95000 -> ~50% deviation) must be rejected
        stale = {
            "symbol": "BTCUSDT",
            "side": "long",
            "confidence": 0.72,
            "entry_low": 47280.0,
            "entry_high": 47360.0,
            "structure_price": 47200.0,
            "stop_price": 46200.0,
            "take_profit_price": 49500.0,
        }
        self.assertFalse(ee._arm_plan(state, stale, btc_struct, now))
        self.assertIn("偏离现价", state["rejected_plans"][-1]["reason"])

        # Cross-symbol ATR: NVDA chart (atr=5.0%) must NOT contaminate BTCUSDT stop floor
        nvda_struct = {"available": True, "symbol": "NVDA", "last_close": 135.0, "atr1h_pct": 5.0}
        btc_plan = {
            "symbol": "BTCUSDT",
            "side": "long",
            "confidence": 0.75,
            "entry_low": 94800.0,
            "entry_high": 95200.0,
            "structure_price": 94000.0,
            "stop_price": 93500.0,  # ~1.58% > BTC tier-1 floor 0.8%, would fail if NVDA 5% ATR leaked
            "take_profit_price": 99000.0,
        }
        self.assertTrue(ee._arm_plan(state, btc_plan, nvda_struct, now))

    def test_v25_apply_paper_blocks_wrong_side_stop_max_positions_and_kill_switch(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            # 1) Wrong-side stop on long (stop > entry)
            st = ee.load_event_state(d)
            st["plans"] = {
                "NVDA": {
                    "id": "P_BAD_STOP",
                    "symbol": "NVDA",
                    "side": "long",
                    "entry_zone": [134.0, 135.0],
                    "stop_price": 140.0,
                    "take_profit_price": 155.0,
                    "status": "armed",
                }
            }
            ee.save_event_state(d, st)
            with patch.object(equity_audit._app_settings, "data_dir", str(d)):
                res = equity_audit.equity_audit_events_apply_paper(
                    equity_audit.EventApplyPaperRequest(plan_id="P_BAD_STOP", symbol="NVDA")
                )
                self.assertFalse(res["allowed"])
                self.assertIn("方向错误", res["gate"]["reason"])

            # 2) Max positions guard
            st["plans"] = {
                "NVDA": {
                    "id": "P_MAX_POS",
                    "symbol": "NVDA",
                    "side": "long",
                    "entry_zone": [134.0, 135.0],
                    "stop_price": 124.5,
                    "take_profit_price": 155.0,
                    "status": "armed",
                }
            }
            ee.save_event_state(d, st)
            from app.services.workbench_db import save_full_paper_state_db
            save_full_paper_state_db(
                d,
                {"equity": 100000.0, "peak_equity": 100000.0, "daily_pnl_pct": 0.0, "positions": [{"id": f"X{i}", "symbol": f"S{i}", "units": 1.0, "entry_price": 100.0} for i in range(5)], "orders": []},
            )
            with patch.object(equity_audit._app_settings, "data_dir", str(d)):
                res = equity_audit.equity_audit_events_apply_paper(
                    equity_audit.EventApplyPaperRequest(plan_id="P_MAX_POS", symbol="NVDA")
                )
                self.assertFalse(res["allowed"])
                self.assertIn("MaxPositions", res["gate"]["reason"])

            # 3) DAILY_LOSS kill switch guard (-2.5% <= -2%)
            save_full_paper_state_db(
                d,
                {"equity": 97500.0, "peak_equity": 100000.0, "daily_pnl_pct": -0.025, "positions": [], "orders": []},
            )
            with patch.object(equity_audit._app_settings, "data_dir", str(d)):
                res = equity_audit.equity_audit_events_apply_paper(
                    equity_audit.EventApplyPaperRequest(plan_id="P_MAX_POS", symbol="NVDA")
                )
                self.assertFalse(res["allowed"])
                self.assertIn("KillSwitch", res["gate"]["reason"])

    def test_v25_future_timestamp_guard_and_global_gold_protection(self) -> None:
        now = time.time()
        allowed = {"jin10_flash"}
        ok_fut, reason_fut, _, _ = ee.classify_news_item(
            {"channel": "jin10_flash", "title": "BTC breakout", "published_at": now + 3600},
            allowed,
            now,
        )
        self.assertFalse(ok_fut)
        self.assertIn("未来时间戳", reason_fut)

    def test_v25_run_event_cycle_logs_audit_ok_false_on_llm_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            ee.ingest_manual_headline(d, title="NVDA announces major new AI chip order", symbol="NVDA")
            with (
                patch.object(ee, "_fetch_eqn_news_sync", return_value={"available": True, "reason": "ok", "items": []}),
                patch.object(ee, "_fetch_jin10_mcp_sync", return_value={"available": True, "reason": "ok", "items": [], "calendar": []}),
                patch.object(ee, "get_ai_provider_status", return_value={"configured": True, "provider": "test"}),
                patch.object(ee.ai_provider, "generate_ai_text", new=AsyncMock(side_effect=RuntimeError("mock LLM failure"))),
            ):
                asyncio.run(
                    ee.run_event_cycle(
                        d,
                        symbol="NVDA",
                        market="US",
                        interval="1h",
                        bars=_make_bars("NVDA", 135.0),
                        force=True,
                    )
                )
            st = ee.load_event_state(d)
            self.assertFalse(st["audit"][-1]["ok"])
            self.assertEqual(st["daily_usage"]["failed"], 1)

    def test_hot_path_latency_budgets(self) -> None:
        t0 = time.perf_counter()
        for _ in range(1000):
            rg.evaluate_pre_trade(equity=100000, peak=102000, entry=47320, stop=46200, spread_bps=2.0, data_age_ms=100)
        per_gate_us = (time.perf_counter() - t0) * 1e6 / 1000
        self.assertLess(per_gate_us, 50.0, f"evaluate_pre_trade too slow: {per_gate_us:.2f}us")

        bars = _make_bars("BTCUSDT", 95000.0, 120)
        t1 = time.perf_counter()
        ee.compute_bar_structure(bars, symbol="BTCUSDT", market="crypto")
        struct_ms = (time.perf_counter() - t1) * 1000
        self.assertLess(struct_ms, 5.0, f"compute_bar_structure too slow: {struct_ms:.3f}ms")


    def test_v26_evaluate_ai_schedule_respects_user_max_daily_calls(self) -> None:
        now = time.time()
        state = ee._initial_state()
        ee._prune_buckets(state, now)
        state["daily_usage"]["digest"] = 10
        batch = [{"signal_tier": "T1_DIRECT", "published_at": now}]

        # User set max_daily_calls=10 -> must block instead of ignoring it and using hardcoded 56
        res = ee.evaluate_ai_schedule(state, batch, now, force=False, max_daily_calls=10)
        self.assertFalse(res["fire"])
        self.assertEqual(res["mode"], "bucket_full")
        self.assertIn("10", res["reason"])

        # Raising user cap to 100 must allow firing (when cooldown satisfied)
        state["last_ai_at"] = 0.0
        res2 = ee.evaluate_ai_schedule(state, batch, now, force=False, max_daily_calls=100)
        self.assertTrue(res2["fire"])

    def test_v26_prune_buckets_rolls_over_daily_usage_at_bjt_midnight(self) -> None:
        # 2026-12-23 23:59:50 BJT -> 2026-12-24 00:00:10 BJT
        t_before = 1798041590.0
        t_after = t_before + 20.0
        state = ee._initial_state()
        ee._prune_buckets(state, t_before)
        state["daily_usage"] = {"calls": 12, "digest": 10, "tier0": 2, "failed": 1}
        ee._prune_buckets(state, t_after)
        self.assertEqual(state["daily_usage"], {"calls": 0, "digest": 0, "tier0": 0, "failed": 0})

    def test_v26_market_session_info_covers_all_states(self) -> None:
        # Crypto 24/7
        s_btc = ee.get_market_session_info("BTCUSDT", "crypto", utc_ts=1766275200.0)
        self.assertEqual(s_btc["state"], "crypto_24_7")
        self.assertEqual(s_btc["alloc_cap"], 1.0)
        # Saturday 12:00 UTC (2026-12-19) -> weekend_closed for US equity
        s_wk = ee.get_market_session_info("NVDA", "us", utc_ts=1797681600.0)
        self.assertEqual(s_wk["state"], "weekend_closed")
        self.assertEqual(s_wk["alloc_cap"], 0.35)
        # Wednesday 15:00 UTC (2026-12-23) -> regular_active for US equity
        s_us = ee.get_market_session_info("NVDA", "us", utc_ts=1798038000.0)
        self.assertEqual(s_us["state"], "regular_active")
        self.assertEqual(s_us["alloc_cap"], 1.0)
        # Wednesday 04:00 UTC (2026-12-23) -> off_hours_thin for US equity
        s_off = ee.get_market_session_info("NVDA", "us", utc_ts=1797998400.0)
        self.assertEqual(s_off["state"], "off_hours_thin")
        self.assertEqual(s_off["alloc_cap"], 0.55)

    def test_p1_unified_drawdown_brake_single_source_of_truth(self) -> None:
        # P1 unified: event_engine.drawdown_brake_scale delegates directly to risk_gate.drawdown_brake
        for dd in (0.0, 0.04, 0.05, 0.08, 0.10, 0.14, 0.15, 0.25):
            self.assertEqual(ee.drawdown_brake_scale(dd), rg.drawdown_brake(dd)[0])
        # Consecutive losses >= 3 halves the unified scale
        self.assertEqual(ee.drawdown_brake_scale(0.08, consecutive_losses=3), 0.25)
        self.assertEqual(ee.drawdown_brake_scale(0.15, consecutive_losses=3), 0.0)

    def test_v26_run_event_cycle_skips_redundant_disk_reread(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            ee.ingest_manual_headline(d, title="BTC institutional inflow accelerates", symbol="BTCUSDT")
            with (
                patch.object(ee, "_fetch_eqn_news_sync", return_value={"available": True, "reason": "ok", "items": []}),
                patch.object(ee, "_fetch_jin10_mcp_sync", return_value={"available": True, "reason": "ok", "items": [], "calendar": []}),
                patch.object(ee, "get_ai_provider_status", return_value={"configured": False}),
                patch.object(ee, "load_event_state", wraps=ee.load_event_state) as spy_load,
            ):
                asyncio.run(
                    ee.run_event_cycle(
                        d, symbol="BTCUSDT", market="crypto", interval="1h",
                        bars=_make_bars("BTCUSDT", 95000.0), force=True,
                    )
                )
            # Only 1 load at start of run_event_cycle, zero redundant reload at end
            self.assertEqual(spy_load.call_count, 1)


    def test_p0_e2e_event_apply_paper_settled_by_auto_trader_tick(self) -> None:
        from app.services import auto_trader as at

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            st = ee.load_event_state(d)
            st["plans"] = {
                "BTCUSDT": {
                    "id": "P_E2E_BTC_TP",
                    "symbol": "BTCUSDT",
                    "side": "long",
                    "entry_zone": [94900.0, 95100.0],
                    "stop_price": 92500.0,
                    "take_profit_price": 98000.0,
                    "status": "armed",
                    "reason": "E2E TP test",
                }
            }
            ee.save_event_state(d, st)

            with patch.object(equity_audit._app_settings, "data_dir", str(d)):
                res = equity_audit.equity_audit_events_apply_paper(
                    equity_audit.EventApplyPaperRequest(plan_id="P_E2E_BTC_TP", symbol="BTCUSDT")
                )
                self.assertTrue(res["ok"] and res["allowed"])

            # Verify unified ledger immediately sees the event position in both `positions` and `position`
            summary = at.build_state_summary(d)
            self.assertEqual(len(summary["positions"]), 1)
            self.assertIsNotNone(summary["position"])
            self.assertEqual(summary["positions"][0]["source"], "event_state_machine")

            # Feed 65 bars where final bar hits TP (98500 >= 98000) -> must auto-close & credit cash!
            bars = _make_bars("BTCUSDT", 95000.0, 65)
            bars[-1]["high"] = 98500.0
            bars[-1]["close"] = 98200.0
            tick_res = at.run_auto_paper_tick(d, bars, symbol="BTCUSDT")
            self.assertEqual(tick_res["action"], "CLOSED_TP")
            after = tick_res["state"]
            self.assertEqual(len(after["positions"]), 0)
            self.assertGreater(len(after["closed_trades"]), 0)
            self.assertEqual(after["closed_trades"][0]["exit_reason"], "TAKE_PROFIT")
            self.assertGreater(after["closed_trades"][0]["net_pnl"], 0.0)
            self.assertGreater(after["equity"], 100000.0)

    def test_p0_shadow_results_auto_settle_tp_sl_and_expiry(self) -> None:
        now = time.time()
        state = ee._initial_state()
        state["shadow_results"] = [
            {
                "ts": now - 600, "symbol": "BTCUSDT", "plan_id": "P1", "ai_side": "long",
                "baseline_side": "flat", "entry_price": 95000.0, "stop_price": 93000.0,
                "take_profit_price": 99000.0, "expires_at": now + 3600, "outcome": "tracking", "pnl_pct": 0.0,
            },
            {
                "ts": now - 600, "symbol": "ETHUSDT", "plan_id": "P2", "ai_side": "long",
                "baseline_side": "flat", "entry_price": 3500.0, "stop_price": 3400.0,
                "take_profit_price": 3800.0, "expires_at": now + 3600, "outcome": "tracking", "pnl_pct": 0.0,
            },
            {
                "ts": now - 7200, "symbol": "NVDA", "plan_id": "P3", "ai_side": "short",
                "baseline_side": "flat", "entry_price": 140.0, "stop_price": 148.0,
                "take_profit_price": 125.0, "expires_at": now - 60, "outcome": "tracking", "pnl_pct": 0.0,
            },
        ]
        # BTC hits TP
        c1 = ee.settle_shadow_results(state, symbol="BTCUSDT", bars=[{"high": 99500.0, "low": 94800.0, "close": 99200.0}], now=now)
        self.assertEqual(c1, 1)
        self.assertEqual(state["shadow_results"][0]["outcome"], "hit_tp")
        self.assertGreater(state["shadow_results"][0]["pnl_pct"], 4.0)

        # ETH hits SL
        c2 = ee.settle_shadow_results(state, symbol="ETHUSDT", bars=[{"high": 3510.0, "low": 3380.0, "close": 3390.0}], now=now)
        self.assertEqual(c2, 1)
        self.assertEqual(state["shadow_results"][1]["outcome"], "hit_sl")
        self.assertLess(state["shadow_results"][1]["pnl_pct"], -2.5)

        # NVDA expires in profit for short (close 135 < entry 140)
        c3 = ee.settle_shadow_results(state, symbol="NVDA", bars=[{"high": 137.0, "low": 134.0, "close": 135.0}], now=now)
        self.assertEqual(c3, 1)
        self.assertEqual(state["shadow_results"][2]["outcome"], "expired")
        self.assertGreater(state["shadow_results"][2]["pnl_pct"], 3.0)

    def test_p0_job_runner_and_unified_audit_schema(self) -> None:
        from app.services import job_runner

        async def _exercise() -> dict:
            job = job_runner.start_job("test_kind", lambda: asyncio.sleep(0.01, result={"ok": True, "val": 42}))
            self.assertEqual(job["status"], "running")
            for _ in range(20):
                await asyncio.sleep(0.01)
                cur = job_runner.get_job(job["job_id"])
                if cur and cur["status"] == "done":
                    return cur
            raise AssertionError("job did not finish")

        done = asyncio.run(_exercise())
        self.assertEqual(done["status"], "done")
        self.assertEqual(done["result"], {"ok": True, "val": 42})

        # Audit normalization preserves canonical keys from both old & new formats
        norm_old = ee.normalize_audit_entry({"at": 1700000000.0, "mode": "manual", "reason": "手动触发", "ok": False, "ms": 120})
        self.assertEqual(norm_old["ts"], 1700000000.0)
        self.assertEqual(norm_old["detail"], "手动触发")
        self.assertFalse(norm_old["ok"])


    def test_p1_unified_daily_brief_and_workbench_summary(self) -> None:
        from app.services import auto_trader as at
        from app.services import daily_brief as db

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            at.open_event_paper_position(
                d, plan_id="P_BR_1", symbol="BTCUSDT", side="long",
                entry_price=95000.0, stop_loss=92500.0, take_profit=101000.0, units=0.2, note="brief test",
            )
            with patch.object(db, "get_ai_provider_status", return_value={"configured": False}):
                brief = asyncio.run(db.run_unified_daily_brief(d))
            self.assertIn("持仓 1 笔", brief["summary"])
            self.assertFalse(brief["used_llm"])
            self.assertEqual(len(db.load_daily_briefs(d)), 1)
            self.assertTrue((d / "governance" / "lessons.md").exists())

            with patch.object(equity_audit._app_settings, "data_dir", d):
                t0 = time.perf_counter()
                wb = equity_audit.equity_audit_workbench_summary()
                dt_ms = (time.perf_counter() - t0) * 1000.0
                self.assertEqual(wb["open_positions_count"], 1)
                self.assertIsNotNone(wb["last_brief"])
                self.assertLess(dt_ms, 50.0)

                pol = equity_audit.equity_audit_risk_gate_policy()
                self.assertEqual(len(pol["drawdown_tiers"]), 4)
                self.assertIn("limits", pol)

    def test_p2_event_routes_mounted_on_equity_audit_router(self) -> None:
        paths = {getattr(r, "path", "") for r in equity_audit.router.routes}
        for required in (
            "/api/equity-audit/events/state",
            "/api/equity-audit/events/apply-paper",
            "/api/equity-audit/events/tick",
            "/api/equity-audit/risk-gate/policy",
            "/api/equity-audit/workbench/summary",
            "/api/equity-audit/daily-brief",
            "/api/equity-audit/daily-brief/run",
            "/api/equity-audit/jobs/{job_id}",
        ):
            self.assertIn(required, paths, f"Missing route: {required}")


    def test_phase1_gap_through_stop_pessimistic_tiebreak_and_real_telemetry(self) -> None:
        """Phase 1: Gap-through fills at bar_open - slip, SL beats TP on same-bar tie, real telemetry detects stale data."""
        from app.services.execution_core import (
            FrictionModel,
            compute_bar_exit,
            compute_funding_cost,
            estimate_telemetry,
            run_unified_backtest,
        )
        from app.services.trial_governance import calc_trade_stats

        # 1. Gap down past SL (open=92 < sl=95) MUST fill below 92, never magical 95
        exited, reason, px = compute_bar_exit(
            side="long",
            bar_open=92.0,
            bar_high=96.0,
            bar_low=90.0,
            bar_close=94.0,
            stop_loss=95.0,
            take_profit=110.0,
            signal_exit=False,
            slip_bps=10.0,
        )
        self.assertTrue(exited)
        self.assertEqual(reason, "STOP_LOSS")
        self.assertLess(px, 92.0)

        # 2. Both SL and TP touched in same bar -> conservative SL wins
        exited2, reason2, _ = compute_bar_exit(
            side="long",
            bar_open=100.0,
            bar_high=115.0,
            bar_low=90.0,
            bar_close=112.0,
            stop_loss=95.0,
            take_profit=110.0,
            signal_exit=False,
            slip_bps=5.0,
        )
        self.assertTrue(exited2)
        self.assertEqual(reason2, "STOP_LOSS")

        # 3. Real telemetry detects stale bar timestamp (> 5000ms overdue)
        old_ts = time.time() - 7200.0  # 2h ago for 1h bar -> 1h overdue
        tel = estimate_telemetry(
            [{"ts": old_ts, "open": 100, "high": 104, "low": 98, "close": 102}],
            interval="1h",
        )
        self.assertGreater(tel["data_age_ms"], 5000.0)
        self.assertEqual(tel["age_source"], "bar_timestamp")
        self.assertEqual(tel["spread_source"], "ohlcv_proxy")
        self.assertGreater(tel["spread_bps"], 1.0)

        # 4. Funding accrual > 0 for crypto, 0 for US equities
        self.assertGreater(compute_funding_cost(notional=50000.0, side="long", elapsed_hours=24.0, market="crypto"), 0.0)
        self.assertEqual(compute_funding_cost(notional=50000.0, side="long", elapsed_hours=24.0, market="us"), 0.0)

        # 5. Unified backtest runs with real slippage + fees + funding + independent trade stats
        now = time.time()
        bars = []
        px_c = 100.0
        for i in range(90):
            px_c *= 1.004 if i < 65 else 0.985
            bars.append({
                "ts": now - (90 - i) * 3600,
                "open": px_c * 0.999,
                "high": px_c * 1.006,
                "low": px_c * 0.994,
                "close": px_c,
            })
        signals = [0] * 10 + [1] * 55 + [0] * 25
        res = run_unified_backtest(
            bars,
            signals,
            friction=FrictionModel(fee_bps=10.0, base_slippage_bps=4.0, funding_rate_8h_bps=1.0),
            market="crypto",
            interval="1h",
        )
        self.assertGreaterEqual(res["trade_count"], 1)
        tr = res["trades"][0]
        self.assertGreater(tr["slippage_bps"], 0.0)
        self.assertGreater(tr["funding_usd"], 0.0)
        stats = calc_trade_stats(res["trades"])
        self.assertEqual(stats["trade_count"], res["trade_count"])

    def test_phase2_sqlite_wal_migration_and_portfolio_mtm_fault_injection(self) -> None:
        """Phase 2: Legacy JSON auto-migrates to SQLite WAL; multi-symbol crash triggers MTM drawdown & portfolio caps."""
        import json
        from unittest.mock import patch
        from app.api import equity_audit, event_routes
        from app.services.auto_trader import load_paper_state, open_event_paper_position, run_auto_paper_tick
        from app.services.risk_gate import compute_portfolio_mtm, evaluate_portfolio_risk
        from app.services.workbench_db import db_path, get_ledger_stats

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            gov = d / "governance"
            gov.mkdir(parents=True, exist_ok=True)

            # Seed legacy auto_paper_state.json to verify zero-loss auto-migration to SQLite
            legacy = {
                "initial_equity": 100000.0,
                "cash": 80000.0,
                "equity": 100000.0,
                "peak_equity": 100000.0,
                "positions": [
                    {
                        "id": "LEG_BTC",
                        "source": "event_state_machine",
                        "plan_id": "P_LEG_1",
                        "symbol": "BTCUSDT",
                        "side": "long",
                        "entry_price": 50000.0,
                        "stop_loss": 47000.0,
                        "take_profit": 58000.0,
                        "units": 0.4,
                        "notional": 20000.0,
                    }
                ],
                "orders": [{"id": "LEG_BTC", "plan_id": "P_LEG_1", "symbol": "BTCUSDT", "side": "long", "entry_price": 50000.0, "units": 0.4, "notional": 20000.0}],
                "closed_trades": [],
            }
            (gov / "auto_paper_state.json").write_text(json.dumps(legacy), encoding="utf-8")

            st = load_paper_state(d)
            self.assertTrue(db_path(d).exists())
            self.assertEqual(len(st["positions"]), 1)
            self.assertEqual(st["positions"][0]["symbol"], "BTCUSDT")

            # Add 2 more correlated crypto longs (ETHUSDT & SOLUSDT)
            open_event_paper_position(
                d, plan_id="P_ETH", symbol="ETHUSDT", side="long",
                entry_price=3000.0, stop_loss=2800.0, take_profit=3600.0, units=10.0,
            )
            open_event_paper_position(
                d, plan_id="P_SOL", symbol="SOLUSDT", side="long",
                entry_price=200.0, stop_loss=185.0, take_profit=245.0, units=150.0,
            )

            st_after = load_paper_state(d)
            self.assertEqual(len(st_after["positions"]), 3)

            # Fault injection: -10% synchronized crypto crash across all 3 positions
            mtm_crash = compute_portfolio_mtm(
                cash=float(st_after["cash"]),
                positions=st_after["positions"],
                mark_prices={"BTCUSDT": 45000.0, "ETHUSDT": 2700.0, "SOLUSDT": 180.0},
            )
            self.assertLess(mtm_crash["unrealized_pnl"], -7000.0)
            self.assertLess(mtm_crash["equity"], 93000.0)  # >7% drawdown immediately visible across all 3!

            # Portfolio risk gate must block a 4th correlated CRYPTO_BETA long pushing open risk > 2.5% or bucket > 80%
            port_block = evaluate_portfolio_risk(
                equity=100000.0,
                positions=st_after["positions"],
                candidate_symbol="DOGEUSDT",
                candidate_side="long",
                candidate_notional=15000.0,
                candidate_risk_usd=1000.0,
            )
            self.assertFalse(port_block["allowed"])
            self.assertTrue(
                "PortfolioRiskCap" in str(port_block["reason"]) or "CorrelatedBucketCap" in str(port_block["reason"])
            )

            # Verify /workbench/ledger endpoint returns SQLite WAL stats & portfolio risk
            with patch.object(equity_audit._app_settings, "data_dir", d):
                ledger_res = event_routes.equity_audit_workbench_ledger()
                self.assertEqual(ledger_res["ledger"]["backend"], "sqlite_wal")
                self.assertEqual(ledger_res["ledger"]["counts"]["positions"], 3)
                self.assertGreater(ledger_res["portfolio"]["open_risk_pct"], 0.0)
                self.assertEqual(get_ledger_stats(d)["counts"]["positions"], 3)

    def test_phase3_llm_regime_bias_only_pure_code_structural_pricing(self) -> None:
        """Phase 3: LLM supplies Regime Bias without prices -> pure code computes valid ATR-anchored entry/SL/TP1/TP2."""
        now = time.time()
        st = ee._initial_state(now)
        structure = {
            "available": True,
            "symbol": "BTCUSDT",
            "last_close": 90000.0,
            "atr1h_pct": 1.2,
        }
        # LLM outputs ONLY directional bias + invalidation, ZERO price fields!
        decision = {
            "symbol": "BTCUSDT",
            "action": "open_short",
            "playbook": "macro_headwind",
            "horizon": "swing",
            "confidence": 0.78,
            "invalidation_condition": "突破48h高点则逻辑失效",
            "reason": "宏观利率鹰派+资金费率极端拥挤",
        }
        ok = ee._arm_plan(st, decision, structure, now)
        self.assertTrue(ok)
        plan = st["plans"]["BTCUSDT"]
        self.assertEqual(plan["pricing_source"], "code_structural")
        self.assertEqual(plan["side"], "short")
        self.assertGreater(plan["stop_price"], plan["structure_price"])
        self.assertGreater(plan["structure_price"], plan["entry_zone"][1])
        self.assertLess(plan["take_profit_price"], plan["tp1_price"])
        self.assertLess(plan["tp1_price"], plan["entry_zone"][0])
        self.assertGreaterEqual(plan["rr_net"], 1.5)

    def test_phase3_bidirectional_rules_walk_forward_and_30_trade_ai_lock(self) -> None:
        """Phase 3: Bidirectional rules generate -1 shorts, 3-fold Walk-Forward ranks all 8 rules, <30 trades locks AI tuning."""
        import asyncio
        from app.services.night_research import run_night_research_cycle
        from app.services.trial_governance import (
            ALL_STRATEGY_RULES,
            compare_rules_walk_forward,
            generate_rule_signals,
        )

        # Build a 220-bar dataset with clear uptrend -> sharp downtrend -> rebound
        now = time.time()
        bars = []
        px = 100.0
        for i in range(220):
            if i < 75:
                px *= 1.005
            elif i < 150:
                px *= 0.992
            else:
                px *= 1.006
            bars.append({
                "ts": now - (220 - i) * 3600,
                "open": px * 0.999,
                "high": px * 1.007,
                "low": px * 0.993,
                "close": px,
            })

        # Bidirectional rules must emit -1 (short) during the downtrend phase
        for bi_rule in ("donchian_20_10_bi", "trend50_bi"):
            sigs = generate_rule_signals(bars, bi_rule)
            self.assertIn(-1, sigs, f"{bi_rule} must generate short (-1) signals")
            self.assertIn(1, sigs, f"{bi_rule} must generate long (+1) signals")

        # 3-fold Walk-Forward across all 8 rules runs cleanly and returns ranked OOS metrics
        wf = compare_rules_walk_forward(bars, rules=list(ALL_STRATEGY_RULES), folds=3, fee_bps=10.0)
        self.assertEqual(len(wf["results"]), len(ALL_STRATEGY_RULES))
        self.assertIsNotNone(wf["best_rule"])
        for row in wf["results"]:
            self.assertEqual(row["total_folds"], 3)
            self.assertIn(row["verdict"], ("PASS_OOS", "INSUFFICIENT_SAMPLES", "REJECT_NEGATIVE_EDGE"))

        # < 30 closed trades must lock AI parameter tuning in night_research
        with tempfile.TemporaryDirectory() as tmp:
            res = asyncio.run(run_night_research_cycle(Path(tmp), bars))
            self.assertTrue(res["ai_tuning_locked"])
            self.assertEqual(res["min_trades_required"], 30)
            self.assertFalse(res["ai_used"])

    def test_phase4_tp1_partial_profit_breakeven_stop_and_atr_trailing(self) -> None:
        """Phase 4: Reaching 1.5R takes 50% partial profit and moves stop to breakeven+fee so pullback stays net profitable."""
        from app.services.execution_core import apply_tp1_breakeven_and_trailing, compute_bar_exit

        pos = {
            "side": "long",
            "entry_price": 100.0,
            "stop_loss": 95.0,
            "take_profit": 115.0,
            "units": 10.0,
            "notional": 1000.0,
            "tp1_hit": False,
        }
        # Bar 1 hits 1.5R (107.5)
        part = apply_tp1_breakeven_and_trailing(
            pos=pos, bar_high=108.0, bar_low=101.0, bar_close=106.0, atr=1.5, fee_bps=10.0
        )
        self.assertIsNotNone(part)
        self.assertTrue(pos["tp1_hit"])
        self.assertAlmostEqual(pos["units"], 5.0, places=4)
        self.assertGreater(pos["stop_loss"], 100.0)  # breakeven + fee buffer
        self.assertGreater(part["net_pnl"], 35.0)

        # Bar 2 reverses sharply back to 98.0 -> hits breakeven stop on remaining 50%
        exited, reason, exit_px = compute_bar_exit(
            side="long",
            bar_open=105.0,
            bar_high=105.5,
            bar_low=98.0,
            bar_close=99.0,
            stop_loss=pos["stop_loss"],
            take_profit=pos["take_profit"],
            signal_exit=False,
            slip_bps=3.0,
        )
        self.assertTrue(exited)
        self.assertEqual(reason, "STOP_LOSS")
        rem_pnl = (exit_px - 100.0) * pos["units"]
        self.assertGreater(part["net_pnl"] + rem_pnl, 30.0)

    def test_phase4_order_router_live_bracket_and_reconcile_drift_lock(self) -> None:
        """Phase 4: Live requires confirm_live=True & emits server-side Bracket/OCO; reconcile drift locks new orders."""
        from app.services.order_router import reconcile_positions, route_order

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            # 1. Live without confirm_live -> blocked
            r_no_conf = route_order(
                d, symbol="BTCUSDT", market="crypto", side="long",
                entry_price=90000.0, stop_loss=87000.0, take_profit=96000.0, units=0.1,
                mode_override="live", confirm_live=False,
            )
            self.assertFalse(r_no_conf["allowed"])
            self.assertIn("LiveConfirmRequired", r_no_conf["reason"])

            # 2. Live with confirm_live + mock adapter -> emits server-side SL & TP1/TP2 bracket
            captured = {}
            def _mock_broker(payload):
                captured["payload"] = payload
                return {"order_id": "EXCH_123", "status": "NEW"}

            r_live = route_order(
                d, symbol="BTCUSDT", market="crypto", side="long",
                entry_price=90000.0, stop_loss=87000.0, take_profit=96000.0, units=0.1,
                mode_override="live", confirm_live=True, live_adapter=_mock_broker,
            )
            self.assertTrue(r_live["allowed"])
            self.assertEqual(captured["payload"]["server_side_stop_loss"]["type"], "STOP_MARKET")
            self.assertEqual(len(captured["payload"]["server_side_take_profit"]), 2)

            # 3. Seed 1 local paper position, inject empty exchange snapshot -> ReconcileLocked blocks new entries!
            route_order(
                d, symbol="BTCUSDT", market="crypto", side="long",
                entry_price=90000.0, stop_loss=87000.0, take_profit=96000.0, units=0.1,
                plan_id="P_REC_1", mode_override="paper",
            )
            rec = reconcile_positions(d, exchange_positions=[])
            self.assertFalse(rec["ok"])
            self.assertTrue(rec["locked"])
            self.assertEqual(rec["mismatches"][0]["kind"], "missing_on_exchange")

            r_blocked = route_order(
                d, symbol="NVDA", market="us", side="long",
                entry_price=140.0, stop_loss=130.0, take_profit=160.0, units=10.0,
                plan_id="P_REC_2", mode_override="paper",
            )
            self.assertFalse(r_blocked["allowed"])
            self.assertIn("ReconcileLocked", r_blocked["reason"])

            # Manual unlock restores trading
            rec_unlock = reconcile_positions(d, force_unlock=True)
            self.assertTrue(rec_unlock["ok"])
            self.assertFalse(rec_unlock["locked"])

    def test_phase5_event_regime_gate_and_multi_symbol_tick(self) -> None:
        """Phase 5: Active short Event Regime blocks counter-trend BTC long while neutral NVDA opens in multi-symbol tick."""
        from app.services.auto_trader import run_multi_symbol_paper_tick

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            now = time.time()
            # Seed active short Event Regime for BTCUSDT
            ev_st = ee._initial_state(now)
            ev_st["plans"]["BTCUSDT"] = {
                "id": "P_SHORT_BTC",
                "symbol": "BTCUSDT",
                "side": "short",
                "playbook": "macro_headwind",
                "status": "armed",
                "expires_at": now + 7200.0,
            }
            ee.save_event_state(d, ev_st)

            # Build bullish uptrend bars for both BTCUSDT and NVDA (trend50 signal = +1)
            def _bull_bars(start_px: float):
                out = []
                px = start_px
                for i in range(70):
                    px *= 1.004
                    out.append({
                        "ts": now - (70 - i) * 3600,
                        "open": px * 0.999,
                        "high": px * 1.004,
                        "low": px * 0.996,
                        "close": px,
                    })
                return out

            res = run_multi_symbol_paper_tick(d, {"BTCUSDT": _bull_bars(80000.0), "NVDA": _bull_bars(120.0)})
            self.assertEqual(res["symbols_processed"], 2)
            by_sym = {r["symbol"]: r for r in res["results"]}
            self.assertEqual(by_sym["BTCUSDT"]["action"], "BLOCKED_BY_RISK_GATE")
            self.assertIn("RegimeConflict", by_sym["BTCUSDT"]["note"])
            self.assertEqual(by_sym["NVDA"]["action"], "OPENED_LONG")


    def test_phase6_auto_trader_routes_through_order_router_and_crypto_margin(self) -> None:
        """Phase 6: auto_trader obeys OrderRouter shadow mode, opens via router in paper mode with 1.5x crypto margin."""
        from app.services.auto_trader import load_paper_state, run_auto_paper_tick, save_playbook
        from app.services.order_router import set_execution_mode

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            save_playbook(d, {"symbol": "BTCUSDT", "symbols": ["BTCUSDT"], "market": "crypto", "champion_rule": "trend50", "crypto_leverage": 1.5})
            now = int(time.time())
            bars = []
            px = 80000.0
            for i in range(90):
                px = px * (1.004 if i >= 50 else 1.0002)
                bars.append({"time": now - (90 - i) * 3600, "open": px * 0.999, "high": px * 1.006, "low": px * 0.994, "close": px, "volume": 5000.0})

            # 1) SHADOW mode: auto_trader routes through OrderRouter -> SHADOW_SIGNAL, zero cash mutation
            set_execution_mode(d, "shadow")
            res_shd = run_auto_paper_tick(d, bars, symbol="BTCUSDT")
            self.assertEqual(res_shd["action"], "SHADOW_SIGNAL")
            st_shd = load_paper_state(d)
            self.assertEqual(len(st_shd["positions"]), 0)
            self.assertEqual(st_shd["cash"], 100000.0)

            # 2) PAPER mode: auto_trader opens via OrderRouter with 1.5x crypto margin accounting
            set_execution_mode(d, "paper")
            res_pap = run_auto_paper_tick(d, bars, symbol="BTCUSDT")
            self.assertEqual(res_pap["action"], "OPENED_LONG")
            self.assertIn("BTCUSDT", res_pap["note"])
            st_pap = load_paper_state(d)
            self.assertEqual(len(st_pap["positions"]), 1)
            pos = st_pap["positions"][0]
            self.assertEqual(pos["leverage"], 1.5)
            self.assertAlmostEqual(pos["margin_used"], round(pos["notional"] / 1.5, 2), delta=0.05)
            # Equity conservation: cash + margin_used + entry_fee ~= 100000
            self.assertAlmostEqual(st_pap["cash"] + pos["margin_used"] + pos["entry_fee"], 100000.0, delta=1.0)

    def test_phase6_us_equity_short_blocked_by_default(self) -> None:
        """Phase 6: Bidirectional short signal on US equity is blocked unless allow_us_short=True."""
        from app.services.auto_trader import run_auto_paper_tick, save_playbook

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            save_playbook(d, {"symbol": "NVDA", "symbols": ["NVDA"], "market": "us", "champion_rule": "donchian_20_10_bi", "allow_us_short": False})
            now = int(time.time())
            bars = []
            px = 140.0
            for i in range(90):
                px = px * (0.992 if i >= 55 else 1.0005)
                bars.append({"time": now - (90 - i) * 3600, "open": px * 1.001, "high": px * 1.005, "low": px * 0.993, "close": px, "volume": 20000.0})

            res = run_auto_paper_tick(d, bars, symbol="NVDA")
            self.assertEqual(res["action"], "BLOCKED_BY_RISK_GATE")
            self.assertIn("UsEquityShortBlocked", res["note"])

    def test_phase6_live_reconcile_fail_closed_and_bg_heartbeat(self) -> None:
        """Phase 6: LIVE reconcile auto-fetches and fails closed on error; bg_heartbeat persists in execution status."""
        from app.services.order_router import (
            get_execution_status,
            reconcile_positions,
            record_bg_heartbeat,
            set_execution_mode,
        )

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            set_execution_mode(d, "live")
            rec = reconcile_positions(
                d,
                exchange_fetcher=lambda: (False, [], "BinanceCredentialsNotConfigured"),
            )
            self.assertFalse(rec["ok"])
            self.assertTrue(rec["locked"])
            self.assertEqual(rec["mismatches"][0]["kind"], "exchange_fetch_failed")

            hb = record_bg_heartbeat(d, running=True, last_tick_at="2026-12-25T10:00:00Z", tick_count=7, interval_sec=300)
            self.assertTrue(hb["running"])
            st = get_execution_status(d)
            self.assertTrue(st["reconcile_locked"])
            self.assertEqual(st["bg_heartbeat"]["tick_count"], 7)



    def test_phase7_walk_forward_3arm_ablation(self) -> None:
        """Phase 7: 3-arm OOS Ablation compares Baseline vs +1.5R TP1/Trailing vs +Regime Gate on identical folds."""
        from app.services.trial_governance import run_walk_forward_ablation

        now = int(time.time())
        bars = []
        px = 100.0
        for i in range(210):
            # Trending waves with pullbacks so all 3 arms generate trades
            step = 1.006 if (i % 45) < 30 else 0.992
            px = px * step
            bars.append({
                "time": now - (210 - i) * 3600,
                "open": px * 0.999,
                "high": px * 1.012,
                "low": px * 0.991,
                "close": px,
                "volume": 8000.0,
            })

        res = run_walk_forward_ablation(bars, "trend50", folds=3, fee_bps=10.0)
        self.assertEqual(len(res["arms"]), 3)
        self.assertEqual([a["arm"] for a in res["arms"]], ["baseline", "with_tp1_trailing", "with_regime_gate"])
        self.assertIn("tp1_helped", res["deltas"])
        self.assertIn("regime_helped", res["deltas"])
        self.assertIn(res["best_arm"], {"baseline", "with_tp1_trailing", "with_regime_gate"})
        self.assertTrue(res["recommendation"])

    def test_phase7_microstructure_crypto_crowding_and_us_earnings_blackout(self) -> None:
        """Phase 7: Extreme crypto funding blocks chasing; US earnings within 24h blocks swing entry."""
        from app.services.auto_trader import run_auto_paper_tick, save_playbook
        from app.services.microstructure_gates import set_earnings_calendar

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            now = int(time.time())
            def _bull(base: float) -> list[dict]:
                out = []
                p = base
                for i in range(90):
                    p = p * (1.004 if i >= 50 else 1.0002)
                    out.append({"time": now - (90 - i) * 3600, "open": p * 0.999, "high": p * 1.006, "low": p * 0.994, "close": p, "volume": 6000.0})
                return out

            # 1) Crypto extreme funding blocks chasing long
            save_playbook(d, {"symbol": "BTCUSDT", "symbols": ["BTCUSDT"], "market": "crypto", "champion_rule": "trend50"})
            res_crowd = run_auto_paper_tick(d, _bull(80000.0), symbol="BTCUSDT", funding_rate=0.001, oi_change_pct=15.0)
            self.assertEqual(res_crowd["action"], "BLOCKED_BY_RISK_GATE")
            self.assertIn("CryptoLongCrowded", res_crowd["note"])

            # 2) US equity earnings in +12h blocks NVDA swing entry
            save_playbook(d, {"symbol": "NVDA", "symbols": ["NVDA"], "market": "us", "champion_rule": "trend50"})
            earn_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + 12 * 3600))
            set_earnings_calendar(d, {"NVDA": earn_iso})
            res_earn = run_auto_paper_tick(d, _bull(130.0), symbol="NVDA")
            self.assertEqual(res_earn["action"], "BLOCKED_BY_RISK_GATE")
            self.assertIn("UsEarningsBlackout", res_earn["note"])

    def test_phase7_alpha_decay_auto_demote_to_shadow(self) -> None:
        """Phase 7: 20 degraded live/paper trades auto-demote execution mode to SHADOW."""
        from app.services.auto_trader import load_paper_state
        from app.services.microstructure_gates import evaluate_alpha_decay_and_demote
        from app.services.order_router import get_execution_status, set_execution_mode
        from app.services.workbench_db import save_full_paper_state_db

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            set_execution_mode(d, "live")
            # Warmup check (<20 trades)
            w = evaluate_alpha_decay_and_demote(d, min_trades=20)
            self.assertEqual(w["status"], "warming_up")
            self.assertFalse(w["demoted"])

            # Inject 20 losing high-slippage trades
            st = load_paper_state(d)
            st["closed_trades"] = [
                {
                    "id": f"decay-{i}",
                    "symbol": "BTCUSDT",
                    "side": "long",
                    "entry_price": 80000.0,
                    "exit_price": 79000.0,
                    "units": 0.1,
                    "gross_pnl": -100.0,
                    "fee_usd": 10.0,
                    "funding_usd": 2.0,
                    "net_pnl": -112.0,
                    "pnl_r": -0.8,
                    "slippage_bps": 18.0,
                    "exit_reason": "STOP_LOSS",
                    "closed_at": f"2026-12-25T00:{i:02d}:00Z",
                }
                for i in range(20)
            ]
            save_full_paper_state_db(d, st)

            res = evaluate_alpha_decay_and_demote(d, min_trades=20, oos_baseline_r=0.20, oos_baseline_slip_bps=6.0, auto_demote=True)
            self.assertTrue(res["decay_detected"])
            self.assertTrue(res["demoted"])
            self.assertEqual(res["mode_after"], "shadow")
            self.assertEqual(get_execution_status(d)["mode"], "shadow")



    def test_phase8_friction_gate_and_weighted_tp1_r(self) -> None:
        """Phase 8: Narrow low-volatility stop triggers FrictionTooHigh; PARTIAL_TP1 records risk-weighted ~0.73R not 1.5R."""
        from app.services.execution_core import FrictionModel, run_unified_backtest
        from app.services.risk_gate import evaluate_pre_trade

        # 1) Friction-to-Risk gate blocks narrow 80bps stop when round-trip friction is 30bps (ratio 2.67 < 4.0)
        pre_narrow = evaluate_pre_trade(
            equity=100000.0, peak=100000.0, entry=100.0, stop=99.2,
            spread_bps=5.0, data_age_ms=100.0, round_trip_cost_bps=30.0, min_stop_to_cost_ratio=4.0,
        )
        self.assertFalse(pre_narrow.allowed)
        self.assertIn("FrictionTooHigh", pre_narrow.reason)

        # Wide 200bps stop passes cleanly (ratio 6.67 >= 4.0)
        pre_wide = evaluate_pre_trade(
            equity=100000.0, peak=100000.0, entry=100.0, stop=98.0,
            spread_bps=5.0, data_age_ms=100.0, round_trip_cost_bps=30.0, min_stop_to_cost_ratio=4.0,
        )
        self.assertTrue(pre_wide.allowed)

        # 2) PARTIAL_TP1 records true account-risk-weighted pnl_r (~0.65-0.78R), NOT inflated 1.5R
        now = int(time.time())
        bars = []
        px = 100.0
        for i in range(60):
            if i < 20:
                px = 100.0 + (i % 2) * 0.5
            elif i < 40:
                px += 1.5
            else:
                px -= 0.8
            bars.append({"time": now - (60 - i) * 3600, "open": px - 0.5, "high": px + 1.5, "low": px - 1.5, "close": px, "volume": 5000.0})
        sigs = [0] * 18 + [1] * 42
        bt = run_unified_backtest(bars, sigs, friction=FrictionModel(fee_bps=10.0), enable_tp1_trailing=True)
        tp1_legs = [t for t in bt["trades"] if t.get("exit_reason") == "PARTIAL_TP1"]
        self.assertGreaterEqual(len(tp1_legs), 1)
        self.assertLess(tp1_legs[0]["pnl_r"], 0.85)
        self.assertGreater(tp1_legs[0]["pnl_r"], 0.4)

    def test_phase8_ablation_real_max_dd_trade_count_and_no_viable_edge(self) -> None:
        """Phase 8: Ablation reports real max_dd_pct & trade_count, and rejects all-negative arms as NO_VIABLE_EDGE."""
        from app.services.trial_governance import run_walk_forward_ablation

        now = int(time.time())
        bars = []
        px = 100.0
        # Choppy sideways market where momentum rules lose money -> must produce real max_dd > 0 and NO_VIABLE_EDGE
        for i in range(210):
            px = 100.0 + (4.0 if (i % 10) < 5 else -4.0) + (i % 3 - 1) * 0.8
            bars.append({
                "time": now - (210 - i) * 3600,
                "open": px - 0.5,
                "high": px + 2.5,
                "low": px - 2.5,
                "close": px,
                "volume": 5000.0,
            })
        res = run_walk_forward_ablation(bars, "trend50", folds=3, fee_bps=15.0)
        self.assertEqual(res["best_arm"], "NO_VIABLE_EDGE")
        self.assertIn("NO_VIABLE_EDGE", res["recommendation"])
        # At least one arm must report non-zero trade_count and non-zero max_dd_pct
        self.assertTrue(any(a["trade_count"] > 0 for a in res["arms"]))
        self.assertTrue(any(a["oos_max_dd_pct"] > 0.0 for a in res["arms"]))



    def test_phase9_v241_p0_sitecustomize_and_live_mutex(self):
        """P0: sitecustomize isolates config.json/accounts/data/logs + subprocess PYTHONPATH; bidirectional LIVE mutex."""
        import importlib.util
        import os
        import subprocess
        import sys
        from unittest.mock import patch

        from app.binance_crypto.native_v241_adapter import build_sitecustomize_code
        from app.binance_crypto.native_quantclass_runner import start_native_trading
        from app.services.order_router import set_execution_mode

        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            rt_dir = troot / "runtime"
            fw_dir = troot / "fake_fw"
            (fw_dir / "core" / "utils").mkdir(parents=True)
            (fw_dir / "core" / "__init__.py").write_text("", encoding="utf-8")
            (fw_dir / "core" / "utils" / "__init__.py").write_text("", encoding="utf-8")
            (fw_dir / "core" / "utils" / "path_kit.py").write_text(
                "from pathlib import Path\n"
                "def get_folder_path(*p, auto_create=True, as_path_type=False): return Path('/orig').joinpath(*p) if as_path_type else str(Path('/orig').joinpath(*p))\n"
                "def get_file_path(*p, auto_create=True, as_path_type=False): return Path('/orig').joinpath(*p) if as_path_type else str(Path('/orig').joinpath(*p))\n",
                encoding="utf-8",
            )
            rt_dir.mkdir(parents=True)
            (rt_dir / "sitecustomize.py").write_text(
                build_sitecustomize_code(rt_dir, fw_dir), encoding="utf-8"
            )

            # Verify child process automatically redirects data/accounts/config.json AND keeps runtime_dir in subprocess PYTHONPATH
            probe = (
                "import os, subprocess, sys; "
                "import core.utils.path_kit as pk; "
                "assert str(pk.get_file_path('config.json')).startswith(os.environ['EXP_RT']); "
                "assert str(pk.get_folder_path('data', 'snapshot')).startswith(os.environ['EXP_RT']); "
                "assert str(pk.get_folder_path('accounts')).startswith(os.environ['EXP_RT']); "
                "out = subprocess.run([sys.executable, '-c', 'import os; print(os.environ.get(\"PYTHONPATH\", \"\"))'], "
                "capture_output=True, text=True, env={'PYTHONPATH': os.environ['EXP_FW']}).stdout.strip(); "
                "assert out.startswith(os.environ['EXP_RT']), f'bad pp: {out}'; "
                "print('P0_OK')"
            )
            env = {
                **os.environ,
                "PYTHONPATH": os.pathsep.join([str(rt_dir), str(fw_dir)]),
                "EXP_RT": str(rt_dir),
                "EXP_FW": str(fw_dir),
            }
            res = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, env=env)
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            self.assertIn("P0_OK", res.stdout)

            # Verify bidirectional LIVE mutual-exclusion lock
            bmac_dir = troot / "bmac"
            (bmac_dir / "preprocess_1h_resample").mkdir(parents=True)
            (bmac_dir / "exginfo").mkdir(parents=True)
            data_dir = troot / "wb_data"
            data_dir.mkdir()
            set_execution_mode(data_dir, "live")
            with patch(
                "app.binance_crypto.native_quantclass_runner._load_binance_credentials",
                return_value={"api_key": "k", "api_secret": "s"},
            ):
                with self.assertRaises(ValueError) as ctx:
                    start_native_trading(
                        realtime_data_path=str(bmac_dir),
                        is_simulate="none",
                        confirm_real_trading=True,
                        data_dir=data_dir,
                    )
                self.assertIn("LiveConflict", str(ctx.exception))

            set_execution_mode(data_dir, "paper")
            with patch("app.binance_crypto.native_quantclass_runner.is_native_live_running", return_value=True):
                with self.assertRaises(ValueError) as ctx2:
                    set_execution_mode(data_dir, "live")
                self.assertIn("LiveConflict", str(ctx2.exception))

    def test_phase9_v241_p1_multi_preset_and_account_group_mount(self):
        """P1: multi-preset pool, RotationStrategy single-strategy fallback, and v2.4.1 _manage.py group mounting."""
        from app.binance_crypto.multi_factor_backtest import CRYPTO_PRESETS
        from app.binance_crypto.native_quantclass_runner import _presets_to_native_strategy_pool
        from app.binance_crypto.native_v241_adapter import mount_custom_accounts_dir

        keys = list(CRYPTO_PRESETS.keys())
        self.assertGreaterEqual(len(keys), 2)

        # Single preset with RotationStrategy safely falls back to FixedRatioStrategy with warning
        _, scfg1, spool1, warns1 = _presets_to_native_strategy_pool(
            [keys[0]], position_strategy="RotationStrategy", enable_regime_guard=True
        )
        self.assertEqual(scfg1["name"], "FixedRatioStrategy")
        self.assertEqual(len(warns1), 1)
        self.assertEqual(spool1[0]["re_timing"]["name"], "WorkbenchRegimeGuard")

        # Multi-preset pool enables genuine RotationStrategy
        _, scfg2, spool2, warns2 = _presets_to_native_strategy_pool(
            [keys[0], keys[1]], position_strategy="RotationStrategy", enable_regime_guard=True
        )
        self.assertEqual(scfg2["name"], "RotationStrategy")
        self.assertEqual(len(spool2), 2)
        self.assertEqual(len(warns2), 0)

        # Mount v2.4.1 custom single account + multi-account group (_manage.py with relative threshold)
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src_accounts"
            dst = Path(tmp) / "dst_accounts"
            (src / "alpha_group").mkdir(parents=True)
            (src / "_ignored.py").write_text("# ignored\n", encoding="utf-8")
            (src / "solo_acct.py").write_text("account_config = {'hour_offset': '0m'}\n", encoding="utf-8")
            (src / "alpha_group" / "_manage.py").write_text(
                "members = {'acct_a': 0.6, 'acct_b': 0.4}\n"
                "rebalance_threshold = 0.2\n"
                "rebalance_threshold_mode = 'relative'\n"
                "max_scale = 1.5\n",
                encoding="utf-8",
            )
            (src / "alpha_group" / "acct_a.py").write_text("account_config = {'hour_offset': '0m'}\n", encoding="utf-8")
            (src / "alpha_group" / "acct_b.py").write_text("account_config = {'hour_offset': '0m'}\n", encoding="utf-8")

            res = mount_custom_accounts_dir(str(src), dst)
            self.assertEqual(res["single_accounts"], ["solo_acct"])
            self.assertEqual(len(res["account_groups"]), 1)
            self.assertEqual(res["account_groups"][0]["rebalance_threshold_mode"], "relative")
            self.assertTrue((dst / "alpha_group" / "_manage.py").is_file())
            self.assertFalse((dst / "_ignored.py").exists())

    def test_phase9_v241_p2_regime_guard_plugin_and_ledger_readback(self):
        """P2: WorkbenchRegimeGuard.py modulates leverage on crowding/reconcile_locked and ledger reads isolated CSVs."""
        import importlib.util
        import pandas as pd
        from app.binance_crypto.native_v241_adapter import (
            build_regime_guard_signal_code,
            get_native_trading_ledger_summary,
            publish_regime_guard_state,
            regime_guard_state_path,
        )

        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "wb_data"
            data_dir.mkdir()
            pub = publish_regime_guard_state(data_dir, crowding_blocked=True, crowding_scale=0.3)
            self.assertAlmostEqual(pub["recommended_leverage_scale"], 0.3, places=4)

            sig_file = Path(tmp) / "WorkbenchRegimeGuard.py"
            sig_file.write_text(build_regime_guard_signal_code(regime_guard_state_path(data_dir)), encoding="utf-8")
            spec = importlib.util.spec_from_file_location("wb_guard_test", sig_file)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)

            eq = pd.Series([1.0, 1.05, 1.10, 1.15])
            lev = mod.dynamic_leverage(eq, 0)
            self.assertAlmostEqual(float(lev.iloc[0]), 1.0, places=4)
            self.assertAlmostEqual(float(lev.iloc[-1]), 0.3, places=4)

            # Verify read-only ledger summary reads isolated runtime_dir/data CSVs
            rt_dir = Path(tmp) / "runtime"
            eq_dir = rt_dir / "data" / "仓位管理回测结果" / "demo"
            ord_dir = rt_dir / "data" / "wb_active_account" / "订单记录"
            eq_dir.mkdir(parents=True)
            ord_dir.mkdir(parents=True)
            (eq_dir / "资金曲线.csv").write_text(
                "candle_begin_time,equity\n2026-12-24 00:00:00,10000\n2026-12-25 00:00:00,10425.5\n",
                encoding="utf-8-sig",
            )
            (ord_dir / "order_history_202612.csv").write_text(
                "symbol,side,amount\nBTCUSDT,buy,0.1\nETHUSDT,sell,1.5\n",
                encoding="utf-8-sig",
            )
            summary = get_native_trading_ledger_summary(runtime_dir=rt_dir, data_dir=data_dir)
            self.assertTrue(summary["isolated_data_dir_exists"])
            self.assertAlmostEqual(summary["latest_equity"], 10425.5, places=2)
            self.assertEqual(summary["total_orders"], 2)
            self.assertAlmostEqual(summary["regime_guard"]["recommended_leverage_scale"], 0.3, places=4)


    def test_phase10_crypto_abnormal_scanner(self):
        """Phase 10 (v36): crypto abnormal movers normalization, filtering, tags, sort modes, and preset routing."""
        from unittest.mock import patch
        from app.services.us_scanner import scan_crypto_movers, scan_us_movers

        sample_tickers = [
            {
                "symbol": "BTCUSDT", "last_price": 95000.0, "open": 90000.0,
                "high": 96500.0, "low": 89000.0, "change_pct": 5.56,
                "volume": 30000.0, "dollar_volume": 2_850_000_000.0, "source": "binance_fapi",
            },
            {
                "symbol": "SOLUSDT", "last_price": 240.0, "open": 205.0,
                "high": 248.0, "low": 200.0, "change_pct": 17.07,
                "volume": 2_500_000.0, "dollar_volume": 600_000_000.0, "source": "binance_fapi",
            },
            {
                "symbol": "DOGEUSDT", "last_price": 0.28, "open": 0.34,
                "high": 0.35, "low": 0.27, "change_pct": -17.65,
                "volume": 400_000_000.0, "dollar_volume": 112_000_000.0, "source": "binance_fapi",
            },
            {
                "symbol": "PEPEUSDT", "last_price": 0.000021, "open": 0.000019,
                "high": 0.000024, "low": 0.000018, "change_pct": 10.53,
                "volume": 1e12, "dollar_volume": 80_000_000.0, "source": "binance_fapi",
            },
            # Stablecoin and leveraged token should be filtered out
            {
                "symbol": "USDCUSDT", "last_price": 1.0, "open": 1.0,
                "high": 1.001, "low": 0.999, "change_pct": 0.0,
                "volume": 1e8, "dollar_volume": 100_000_000.0, "source": "binance_fapi",
            },
            {
                "symbol": "BTCUPUSDT", "last_price": 12.0, "open": 10.0,
                "high": 13.0, "low": 9.0, "change_pct": 20.0,
                "volume": 1e6, "dollar_volume": 12_000_000.0, "source": "binance_fapi",
            },
        ]

        # 1. Gainers sort + filtering + abnormal tags
        res_g = scan_crypto_movers(universe="top60", sort_by="gainers", limit=10, raw_tickers=sample_tickers)
        self.assertEqual(res_g["market"], "crypto")
        self.assertEqual(res_g["session"], "CRYPTO_24_7")
        syms = [r["symbol"] for r in res_g["rows"]]
        self.assertNotIn("USDCUSDT", syms)
        self.assertNotIn("BTCUPUSDT", syms)
        self.assertEqual(syms[0], "SOLUSDT")
        sol_tags = res_g["rows"][0]["tags"]
        self.assertIn("暴涨异动", sol_tags)
        self.assertIn("高振幅", sol_tags)
        self.assertIn("巨量活跃", sol_tags)

        # 2. Losers sort
        res_l = scan_crypto_movers(universe="top60", sort_by="losers", limit=10, raw_tickers=sample_tickers)
        self.assertEqual(res_l["rows"][0]["symbol"], "DOGEUSDT")
        self.assertIn("暴跌异动", res_l["rows"][0]["tags"])

        # 3. Volatility (alias gap_up) and abs_move (alias gap_down) and active
        res_v = scan_crypto_movers(universe="top60", sort_by="gap_up", limit=10, raw_tickers=sample_tickers)
        self.assertEqual(res_v["rows"][0]["symbol"], "PEPEUSDT")  # (24-18)/18 = 33.33%
        res_a = scan_crypto_movers(universe="top60", sort_by="active", limit=10, raw_tickers=sample_tickers)
        self.assertEqual(res_a["rows"][0]["symbol"], "BTCUSDT")

        # 4. scan_us_movers(preset="crypto") seamlessly delegates to scan_crypto_movers
        with patch("app.services.us_scanner.scan_crypto_movers", return_value=res_g) as mock_fn:
            routed = scan_us_movers(preset="crypto", sort_by="gainers", limit=20)
            mock_fn.assert_called_once_with(universe="top60", sort_by="gainers", limit=20)
            self.assertEqual(routed["preset"], "crypto")
            self.assertEqual(routed["market"], "crypto")


    def test_phase11_bubble_water_97067_reproduction(self):
        """Phase 11 (v37): #97067 BubbleWaterFixed (4% timing gate), BubbleWaterDynamic (Z-Score), RecentMaxBarGain, and 5% single-coin cap."""
        import numpy as np
        import pandas as pd
        from app.binance_crypto.factor_runner import compute_factor_matrix, discover_all_factors
        from app.binance_crypto.multi_factor_backtest import CRYPTO_PRESETS, run_crypto_multi_factor_backtest

        reg = discover_all_factors(force_refresh=True)
        for fname in ("BubbleWaterFixed", "BubbleWaterDynamic", "RecentMaxBarGain"):
            self.assertIn(fname, reg)
        self.assertIn("crypto_97067_bubble_fixed", CRYPTO_PRESETS)
        self.assertIn("crypto_97067_bubble_dynamic", CRYPTO_PRESETS)

        # Build synthetic 30-symbol x 60-hour panel:
        # - COIN0 drops 30% at bar 30 (only 1/30 = 3.33% <= 4% -> triggers Fixed & Dynamic!)
        # - At bar 45, 5 coins drop 30% (5/30 = 16.7% > 4% -> Fixed timing gate forces 0/cash!)
        # - COIN1 surges +8% in a single bar at bar 50 -> RecentMaxBarGain(3) > 0.05 blocks it
        idx = pd.date_range("2026-10-01 00:00:00", periods=60, freq="1h", tz="UTC")
        syms = [f"COIN{i}-USDT" for i in range(30)]
        panel = {}
        for j, sym in enumerate(syms):
            px = np.full(60, 100.0, dtype=float)
            op = np.full(60, 100.0, dtype=float)
            if j == 0:
                px[25:40] = 70.0   # -30% drawdown alone (1/30 = 3.33% <= 4%)
                op[25:40] = 70.0
            if j in (0, 1, 2, 3, 4):
                px[45:] = 68.0     # 5/30 = 16.7% > 4% -> market-wide crash
                op[45:] = 68.0
            if j == 1:
                op[50] = 68.0
                px[50] = 74.0      # +8.82% single-bar V-reversal spike
            panel[sym] = pd.DataFrame({
                "candle_begin_time": idx,
                "open": op,
                "high": np.maximum(op, px) * 1.01,
                "low": np.minimum(op, px) * 0.99,
                "close": px,
                "volume": np.full(60, 1000.0),
                "quote_volume": px * 1000.0,
            })

        # 1. Fixed threshold with 4% trigger cap
        fixed_mat, _ = compute_factor_matrix(panel, syms, "BubbleWaterFixed", [24, -0.20, 0.04])
        self.assertEqual(float(fixed_mat.iloc[30]["COIN0-USDT"]), 1.0)
        self.assertEqual(float(fixed_mat.iloc[30]["COIN1-USDT"]), 0.0)
        # At bar 46, 5/30 = 16.7% > 4% -> entire cross-section gated to 0.0 (empty cash)
        self.assertEqual(float(fixed_mat.iloc[46].max()), 0.0)

        # 2. Dynamic Z-Score: COIN0 alone at bar 30 is deeply negative (< -3 sigma)
        dyn_mat, _ = compute_factor_matrix(panel, syms, "BubbleWaterDynamic", [24, -3.0])
        self.assertLess(float(dyn_mat.iloc[30]["COIN0-USDT"]), -3.0)

        # 3. Anti-V-reversal RecentMaxBarGain(3) catches COIN1's +8.82% bar at bar 50..52
        gain_mat, _ = compute_factor_matrix(panel, syms, "RecentMaxBarGain", 3)
        self.assertGreater(float(gain_mat.iloc[51]["COIN1-USDT"]), 0.05)
        self.assertLessEqual(float(gain_mat.iloc[51]["COIN0-USDT"]), 0.05)

        # 4. End-to-end backtest with max_single_weight=0.05 caps single-coin exposure at 5%
        from unittest.mock import patch
        with patch("app.binance_crypto.multi_factor_backtest.fetch_crypto_ohlcv_bundle", return_value=(panel, {"source": "test"})):
            res = run_crypto_multi_factor_backtest(
                preset_id="crypto_97067_bubble_fixed",
                symbols=syms,
                hold_period_bars=4,
                offset_count=1,
                enable_funding_rate=False,
                filter_list=[{"name": "BubbleWaterFixed", "param": [24, -0.20, 0.04], "expr": "val:==1", "ascending": False}],
                factor_list=[{"name": "BubbleWaterFixed", "param": [24, -0.20, 0.04], "is_sort_asc": False, "weight": 1.0}],
                max_single_weight=0.05,
            )
            max_exp = max(pt["gross_exposure"] for pt in res["equity_curve"])
            self.assertGreater(max_exp, 0.0)
            self.assertLessEqual(max_exp, 0.051)


    def test_phase12_btc_crash_four_dragons_97340(self):
        """Phase 12 (v38): #97340 BtcCrashExtendHold renew vs fixed-window semantics and Four Dragons dip preset."""
        import numpy as np
        import pandas as pd
        from app.binance_crypto.factor_runner import compute_factor_matrix, discover_all_factors
        from app.binance_crypto.multi_factor_backtest import CRYPTO_PRESETS, run_crypto_multi_factor_backtest
        from unittest.mock import patch

        reg = discover_all_factors(force_refresh=True)
        self.assertIn("BtcCrashExtendHold", reg)
        self.assertIn("crypto_97340_four_dragons_dip", CRYPTO_PRESETS)
        self.assertIn("crypto_97340_sol_pyramid_dip", CRYPTO_PRESETS)

        # Synthetic 100-hour BTC + SOL series:
        # - bar 0..29: 100.0
        # - bar 30: drops to 84.0 (-16% vs bar 6 -> triggers <= -15%!)
        # - bar 40: drops further to 82.0 (-18% vs bar 16 -> re-triggers!)
        # - bar 41..99: rebounds to 98.0
        idx = pd.date_range("2026-11-01 00:00:00", periods=100, freq="1h", tz="UTC")
        btc_px = np.full(100, 100.0, dtype=float)
        btc_px[30:40] = 84.0
        btc_px[40] = 82.0
        btc_px[41:] = 98.0
        panel = {}
        for sym in ("BTC-USDT", "ETH-USDT", "BNB-USDT", "SOL-USDT"):
            panel[sym] = pd.DataFrame({
                "candle_begin_time": idx,
                "open": btc_px,
                "high": btc_px * 1.01,
                "low": btc_px * 0.99,
                "close": btc_px,
                "volume": np.full(100, 1000.0),
                "quote_volume": btc_px * 1000.0,
            })

        # 1. Fixed window (renew=False): triggers at bar 30, holds 24 bars (30..53), ends at bar 54
        mat_fixed, _ = compute_factor_matrix(panel, ["BTC-USDT", "SOL-USDT"], "BtcCrashExtendHold", [24, -15.0, 24, False])
        self.assertEqual(float(mat_fixed.iloc[29]["SOL-USDT"]), 0.0)
        self.assertEqual(float(mat_fixed.iloc[30]["SOL-USDT"]), 1.0)
        self.assertEqual(float(mat_fixed.iloc[53]["SOL-USDT"]), 1.0)
        self.assertEqual(float(mat_fixed.iloc[54]["SOL-USDT"]), 0.0)

        # 2. Renew on retrigger (renew=True): re-triggers at bar 40 -> extends to bar 63, ends at bar 64
        mat_renew, _ = compute_factor_matrix(panel, ["BTC-USDT", "SOL-USDT"], "BtcCrashExtendHold", [24, -15.0, 24, True])
        self.assertEqual(float(mat_renew.iloc[54]["SOL-USDT"]), 1.0)
        self.assertEqual(float(mat_renew.iloc[63]["SOL-USDT"]), 1.0)
        self.assertEqual(float(mat_renew.iloc[64]["SOL-USDT"]), 0.0)

        # 3. End-to-end backtest earns positive rebound profit and stays 0 exposure outside window
        with patch("app.binance_crypto.multi_factor_backtest.fetch_crypto_ohlcv_bundle", return_value=(panel, {"source": "test"})):
            res = run_crypto_multi_factor_backtest(
                preset_id="crypto_97340_four_dragons_dip",
                enable_funding_rate=False,
            )
            self.assertGreater(res["metrics"]["total_return_pct"], 10.0)
            self.assertEqual(res["equity_curve"][0]["gross_exposure"], 0.0)
            self.assertEqual(res["equity_curve"][-1]["gross_exposure"], 0.0)


    def test_phase13_btc_lead_market_follow_90204(self):
        """Phase 13 (v39): #90204 BtcExcessQuantileGate causal expanding quantile, 144H hold, and std5/std20<0.8 sideways gate."""
        import numpy as np
        import pandas as pd
        from app.binance_crypto.factor_runner import compute_factor_matrix, discover_all_factors
        from app.binance_crypto.multi_factor_backtest import CRYPTO_PRESETS, run_crypto_multi_factor_backtest
        from unittest.mock import patch

        reg = discover_all_factors(force_refresh=True)
        self.assertIn("BtcExcessQuantileGate", reg)
        self.assertIn("crypto_90204_btc_lead_follow", CRYPTO_PRESETS)
        self.assertIn("crypto_90204_btc_lead_sideways", CRYPTO_PRESETS)

        # Synthetic 140-hour panel: BTC + 3 alts
        # Bars 0..69: calm alternating noise, BTC and alts move together (excess ~ 0)
        # Bar 70: BTC spikes +18% while alts stay flat -> excess jumps above causal 95% quantile!
        # Bars 71..74: BTC whipsaws (high std5 vs std20 -> shrink_ok False)
        # Bars 75..85: BTC goes flat/sideways (std5 drops sharply -> shrink_ok True!) while alts catch up +15%
        idx = pd.date_range("2026-10-01 00:00:00", periods=140, freq="1h", tz="UTC")
        rng = np.random.default_rng(90204)
        btc_px = np.full(140, 100.0, dtype=float)
        for i in range(1, 70):
            btc_px[i] = 100.0 * (1.0 + 0.005 * np.sin(i * 0.7))
        btc_px[70] = 118.0
        btc_px[71] = 111.0
        btc_px[72] = 121.0
        btc_px[73] = 112.0
        btc_px[74] = 120.0
        btc_px[75:] = 118.0  # flat sideways -> std5 collapses to 0

        alt_px = np.full(140, 100.0, dtype=float)
        for i in range(1, 70):
            alt_px[i] = 100.0 * (1.0 + 0.005 * np.sin(i * 0.7))
        alt_px[70:76] = 100.0
        alt_px[76:90] = np.linspace(102.0, 118.0, 14)
        alt_px[90:] = 118.0

        panel = {}
        for sym, arr in [("BTC-USDT", btc_px), ("ETH-USDT", alt_px), ("SOL-USDT", alt_px * 0.99), ("DOGE-USDT", alt_px * 1.01)]:
            panel[sym] = pd.DataFrame({
                "candle_begin_time": idx,
                "open": arr,
                "high": arr * 1.01,
                "low": arr * 0.99,
                "close": arr,
                "volume": np.full(140, 1000.0),
                "quote_volume": arr * 1000.0,
            })

        syms = ["BTC-USDT", "ETH-USDT", "SOL-USDT", "DOGE-USDT"]

        # 1. Causal expanding quantile gate (4.2): triggers at bar 70, holds 12 bars
        mat_42, meta_42 = compute_factor_matrix(panel, syms, "BtcExcessQuantileGate", [12, 12, 0.95, 0.0, 30])
        self.assertEqual(float(mat_42.iloc[69]["ETH-USDT"]), 0.0)
        self.assertEqual(float(mat_42.iloc[70]["ETH-USDT"]), 1.0)
        self.assertGreaterEqual(meta_42["trigger_events"], 1)

        # 2. Causality check: modifying future bars (>75) MUST NOT change gate at bars <= 75
        panel_future_shock = {k: v.copy() for k, v in panel.items()}
        panel_future_shock["BTC-USDT"].loc[panel_future_shock["BTC-USDT"].index >= 90, "close"] = 500.0
        mat_42_shock, _ = compute_factor_matrix(panel_future_shock, syms, "BtcExcessQuantileGate", [12, 12, 0.95, 0.0, 30])
        self.assertTrue(np.allclose(mat_42.iloc[:76]["ETH-USDT"].to_numpy(), mat_42_shock.iloc[:76]["ETH-USDT"].to_numpy()))

        # 3. Sideways volatility-shrink gate (4.3): armed at bar 70, waits past high-vol bars 71..74, triggers when BTC goes flat
        mat_43, meta_43 = compute_factor_matrix(panel, syms, "BtcExcessQuantileGate", [12, 12, 0.95, 0.8, 30])
        self.assertEqual(float(mat_43.iloc[70]["ETH-USDT"]), 0.0)  # spike bar itself has high std5/std20
        self.assertGreater(float(mat_43.iloc[75:82]["ETH-USDT"].max()), 0.5)
        self.assertGreaterEqual(meta_43["trigger_events"], 1)

        # 4. End-to-end backtest runs cleanly and captures alt catch-up return
        with patch("app.binance_crypto.multi_factor_backtest.fetch_crypto_ohlcv_bundle", return_value=(panel, {"source": "test"})):
            res = run_crypto_multi_factor_backtest(
                preset_id="crypto_90204_btc_lead_sideways",
                symbols=syms,
                hold_period_bars=4,
                offset_count=4,
                enable_funding_rate=False,
                factor_list=[{"name": "BtcExcessQuantileGate", "param": [12, 12, 0.95, 0.8, 30], "is_sort_asc": False, "weight": 1.0}],
                filter_list=[{"name": "BtcExcessQuantileGate", "param": [12, 12, 0.95, 0.8, 30], "expr": "val:==1", "ascending": False}],
            )
            self.assertGreater(res["metrics"]["total_return_pct"], 0.0)
            self.assertEqual(res["equity_curve"][0]["gross_exposure"], 0.0)


    def test_phase14_btc_solo_rally_89921(self):
        """Phase 14 (v40): #89921 BtcSoloRallyEvent ZB+ZS dual-gate, SIDE=1/-1 routing, C4 12h flat confirm, and causality."""
        import numpy as np
        import pandas as pd
        from app.binance_crypto.factor_runner import compute_factor_matrix, discover_all_factors
        from app.binance_crypto.multi_factor_backtest import CRYPTO_PRESETS, run_crypto_multi_factor_backtest
        from unittest.mock import patch

        reg = discover_all_factors(force_refresh=True)
        self.assertIn("QuoteVolumeMean", reg)
        self.assertIn("BtcSoloRallyEvent", reg)
        self.assertIn("crypto_89921_btc_solo_rally_c1", CRYPTO_PRESETS)
        self.assertIn("crypto_89921_btc_solo_rally_c4", CRYPTO_PRESETS)

        # Synthetic 140-hour panel: BTC + 4 alts (2 high-liq, 2 low-liq)
        # Bars 0..59: calm small oscillation (~0.3% hourly std)
        # Bars 60..71 (L=12): BTC rallies +10%, alts stay flat (+0.5%) -> triggers C1 at bar 71!
        # Bars 72..77 (F=6): BTC stays flat (+0.1%) -> triggers C4 at bar 77!
        # Bars 78..95: alts catch up +12% while BTC stays flat
        idx = pd.date_range("2026-08-01 00:00:00", periods=140, freq="1h", tz="UTC")
        btc_px = np.full(140, 100.0, dtype=float)
        for i in range(1, 60):
            btc_px[i] = 100.0 * (1.0 + 0.004 * np.sin(i * 0.9))
        btc_px[60:72] = np.linspace(100.5, 110.5, 12)
        btc_px[72:] = 110.5

        alt_px = np.full(140, 100.0, dtype=float)
        for i in range(1, 60):
            alt_px[i] = 100.0 * (1.0 + 0.004 * np.sin(i * 0.9))
        alt_px[60:78] = 100.5
        alt_px[78:96] = np.linspace(101.0, 113.0, 18)
        alt_px[96:] = 113.0

        panel = {}
        for sym, arr, qv in [
            ("BTC-USDT", btc_px, 1e8),
            ("ETH-USDT", alt_px, 5e7),
            ("SOL-USDT", alt_px * 1.01, 4e7),
            ("DOGE-USDT", alt_px * 0.99, 5e6),
            ("XRP-USDT", alt_px * 1.00, 4e6),
        ]:
            panel[sym] = pd.DataFrame({
                "candle_begin_time": idx,
                "open": arr,
                "high": arr * 1.005,
                "low": arr * 0.995,
                "close": arr,
                "volume": np.full(140, qv / 100.0),
                "quote_volume": np.full(140, qv),
            })

        syms = ["BTC-USDT", "ETH-USDT", "SOL-USDT", "DOGE-USDT", "XRP-USDT"]

        # 1. C1 (L=12, F=0, ZB=1.5, ZS=1.0, ZF=0, HOLD=18, SIDE=1, VOL=40): triggers on alts, BTC stays 0
        mat_c1, meta_c1 = compute_factor_matrix(panel, syms, "BtcSoloRallyEvent", [12, 0, 1.5, 1.0, 0.0, 18, 1, 40])
        self.assertGreaterEqual(meta_c1["trigger_events"], 1)
        self.assertEqual(float(mat_c1["BTC-USDT"].max()), 0.0)
        self.assertEqual(float(mat_c1["ETH-USDT"].max()), 2.0)  # event start bar = 2

        # 2. SIDE=-1 routes signal ONLY to BTC-USDT (for C2 hedge short leg)
        mat_hedge, _ = compute_factor_matrix(panel, syms, "BtcSoloRallyEvent", [12, 0, 1.5, 1.0, 0.0, 18, -1, 40])
        self.assertEqual(float(mat_hedge["BTC-USDT"].max()), 2.0)
        self.assertEqual(float(mat_hedge["ETH-USDT"].max()), 0.0)

        # 3. C4 (F=6, ZF=0.5): triggers after 6h flat BTC confirmation
        mat_c4, meta_c4 = compute_factor_matrix(panel, syms, "BtcSoloRallyEvent", [12, 6, 1.5, 1.0, 0.5, 18, 1, 40])
        self.assertGreaterEqual(meta_c4["trigger_events"], 1)
        first_c1 = int(np.flatnonzero(mat_c1["ETH-USDT"].to_numpy() == 2.0)[0])
        first_c4 = int(np.flatnonzero(mat_c4["ETH-USDT"].to_numpy() == 2.0)[0])
        self.assertGreater(first_c4, first_c1)

        # 4. Strict causality check: modifying future bars after bar 85 MUST NOT change signal <= 85
        panel_shock = {k: v.copy() for k, v in panel.items()}
        panel_shock["BTC-USDT"].loc[panel_shock["BTC-USDT"].index >= 90, "close"] = 500.0
        mat_c4_shock, _ = compute_factor_matrix(panel_shock, syms, "BtcSoloRallyEvent", [12, 6, 1.5, 1.0, 0.5, 18, 1, 40])
        self.assertTrue(np.allclose(mat_c4.iloc[:86]["ETH-USDT"].to_numpy(), mat_c4_shock.iloc[:86]["ETH-USDT"].to_numpy()))

        # 5. End-to-end backtest runs cleanly and captures alt catch-up return
        with patch("app.binance_crypto.multi_factor_backtest.fetch_crypto_ohlcv_bundle", return_value=(panel, {"source": "test"})):
            res = run_crypto_multi_factor_backtest(
                preset_id="crypto_89921_btc_solo_rally_c1",
                symbols=syms,
                enable_funding_rate=False,
                factor_list=[{"name": "QuoteVolumeMean", "param": 24, "is_sort_asc": False, "weight": 1.0}],
                filter_list=[{"name": "BtcSoloRallyEvent", "param": [12, 0, 1.5, 1.0, 0.0, 24, 1, 40], "expr": "val:>=1", "ascending": False}],
            )
            self.assertGreater(res["metrics"]["total_return_pct"], 0.0)
            self.assertEqual(res["equity_curve"][0]["gross_exposure"], 0.0)


    def test_phase15_shared_margin_trifecta_v241_combo(self):
        """Phase 15 (v41): 3-leg event long trifecta (#89921+#90204_q95+#97340), shared_margin <=1x overlay, and v2.4.1 export."""
        import ast
        from unittest.mock import patch
        from app.binance_crypto.multi_factor_backtest import CRYPTO_PRESETS
        from app.binance_crypto.portfolio_combiner import (
            PORTFOLIO_COMBO_TEMPLATES,
            export_v241_portfolio_config,
            run_crypto_portfolio_backtest,
        )

        self.assertIn("crypto_90204_btc_lead_follow_q95", CRYPTO_PRESETS)
        tpl_ids = {t["id"] for t in PORTFOLIO_COMBO_TEMPLATES}
        self.assertIn("event_long_trifecta_c1", tpl_ids)
        self.assertIn("event_long_trifecta_c4", tpl_ids)

        trifecta = [
            "crypto_89921_btc_solo_rally_c1",
            "crypto_90204_btc_lead_follow_q95",
            "crypto_97340_four_dragons_dip",
        ]

        # 1. v2.4.1 multi-strategy pool export produces valid Python with all 3 legs & cap_ratios=[1.0, 1.0, 1.0]
        exp = export_v241_portfolio_config(
            preset_ids=trifecta,
            allocation_mode="shared_margin",
            leverage=1.0,
            hold_period="1H",
            combo_name="event_long_trifecta_c1",
            max_gross_leverage=1.0,
        )
        self.assertEqual(exp["cap_ratios"], [1.0, 1.0, 1.0])
        self.assertIn("BtcSoloRallyEvent", exp["code"])
        self.assertIn("BtcExcessQuantileGate", exp["code"])
        self.assertIn("BtcCrashExtendHold", exp["code"])
        ast.parse(exp["code"])  # must be valid Python syntax

        # 2. shared_margin mode gives full 1x return when legs don't overlap, and caps at 1.0x when they overlap
        def _fake_sub(preset_id, **kwargs):
            # Bar 0: flat; Bar 1: only C1 active (+10%); Bar 2: only 90204 active (+10%); Bar 3: both overlap (+10% each -> capped to +10%)
            if preset_id == "crypto_89921_btc_solo_rally_c1":
                ec = [
                    {"date": "2026-01-01", "nav": 1.00, "benchmark_nav": 1.0, "gross_exposure": 0.0},
                    {"date": "2026-01-02", "nav": 1.10, "benchmark_nav": 1.0, "gross_exposure": 1.0},
                    {"date": "2026-01-03", "nav": 1.10, "benchmark_nav": 1.0, "gross_exposure": 0.0},
                    {"date": "2026-01-04", "nav": 1.21, "benchmark_nav": 1.0, "gross_exposure": 1.0},
                ]
            else:
                ec = [
                    {"date": "2026-01-01", "nav": 1.00, "benchmark_nav": 1.0, "gross_exposure": 0.0},
                    {"date": "2026-01-02", "nav": 1.00, "benchmark_nav": 1.0, "gross_exposure": 0.0},
                    {"date": "2026-01-03", "nav": 1.10, "benchmark_nav": 1.0, "gross_exposure": 1.0},
                    {"date": "2026-01-04", "nav": 1.21, "benchmark_nav": 1.0, "gross_exposure": 1.0},
                ]
            return {
                "preset_id": preset_id,
                "equity_curve": ec,
                "latest_positions": [],
                "metrics": {"total_return_pct": 21.0, "max_drawdown_pct": 0.0, "sharpe": 2.0},
            }

        with patch("app.binance_crypto.portfolio_combiner.run_crypto_multi_factor_backtest", side_effect=_fake_sub):
            res = run_crypto_portfolio_backtest(
                preset_ids=["crypto_89921_btc_solo_rally_c1", "crypto_90204_btc_lead_follow_q95"],
                allocation_mode="shared_margin",
                max_gross_leverage=1.0,
                interval="1d",
            )
            # 1.0 * 1.10 * 1.10 * 1.10 = 1.331 -> +33.10% (whereas 50/50 fixed_ratio would only be +21.0%)
            self.assertAlmostEqual(res["metrics"]["total_return_pct"], 33.10, places=1)


if __name__ == "__main__":
    unittest.main()
