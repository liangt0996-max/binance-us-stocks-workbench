"""Unified 3-in-1 Daily Brief (Paper Ledger + Shadow Comparison + Event Engine + Studio).

Replaces fragmented reviews across night_research, strategy_studio, and event_engine
with a single daily synthesis written to `data/governance/daily_briefs.json` and
mirrored to `data/governance/lessons.md`.
"""
from __future__ import annotations

import asyncio
import datetime
import json
import time
from pathlib import Path
from typing import Any

from app.services import ai_provider
from app.services.night_research import get_ai_provider_status


def _gov_dir(data_dir: Path) -> Path:
    d = data_dir / "governance"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _briefs_path(data_dir: Path) -> Path:
    return _gov_dir(data_dir) / "daily_briefs.json"


def _lessons_path(data_dir: Path) -> Path:
    return _gov_dir(data_dir) / "lessons.md"


def _atomic_write_json(path: Path, payload: Any) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def load_daily_briefs(data_dir: Path, limit: int = 14) -> list[dict[str, Any]]:
    path = _briefs_path(data_dir)
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return raw[-limit:]
    except Exception:
        pass
    return []



def _collect_native_quantclass_brief(data_dir: Path) -> dict[str, Any]:
    """Best-effort read-only snapshot of untouched position_mgmt_trading v2.4.1 & regime guard."""
    try:
        from app.binance_crypto.native_quantclass_runner import get_native_trading_status
        from app.binance_crypto.native_v241_adapter import (
            get_native_trading_ledger_summary,
            publish_regime_guard_state,
        )
        guard = publish_regime_guard_state(data_dir)
        st = get_native_trading_status()
        ledger = get_native_trading_ledger_summary(data_dir=data_dir)
        return {
            "framework_present": bool(st.get("framework_present")),
            "running": bool(st.get("running")),
            "mode": st.get("is_simulate") or "simulate",
            "latest_equity": ledger.get("latest_equity"),
            "total_orders": int(ledger.get("total_orders") or 0),
            "regime_guard_scale": guard.get("recommended_leverage_scale", 1.0),
            "regime_guard_reasons": guard.get("reasons") or [],
        }
    except Exception:
        return {"framework_present": False, "running": False, "mode": "unknown", "regime_guard_scale": 1.0}


def collect_unified_snapshot(data_dir: Path) -> dict[str, Any]:
    """Gather deterministic metrics from auto_trader, event_engine, and strategy_studio."""
    from app.services.auto_trader import build_state_summary
    from app.services.event_engine import load_event_state
    from app.services.strategy_studio import get_studio_state

    paper = build_state_summary(data_dir)
    ev = load_event_state(data_dir)
    studio = get_studio_state(data_dir)

    from app.services.workbench_db import connect_db, _get_kv
    with connect_db(data_dir) as _c:
        alpha_decay = _get_kv(_c, "last_alpha_decay", None)
    positions = list(paper.get("positions") or [])
    closed = list(paper.get("closed_trades") or [])
    shadows = list(ev.get("shadow_results") or [])
    settled = [s for s in shadows if s.get("outcome") in ("hit_tp", "hit_sl", "expired")]
    wins = [s for s in settled if float(s.get("pnl_pct") or 0.0) > 0]
    tracking = [s for s in shadows if s.get("outcome") == "tracking"]

    closed_wins = [c for c in closed if float(c.get("net_pnl") or 0.0) > 0]
    total_realized = round(sum(float(c.get("net_pnl") or 0.0) for c in closed), 2)

    return {
        "equity": paper["equity"],
        "total_return_pct": paper["total_return_pct"],
        "drawdown_pct": paper["drawdown_pct"],
        "brake_label": paper["brake_label"],
        "open_positions_count": len(positions),
        "open_positions": [
            {
                "symbol": p.get("symbol"),
                "side": p.get("side"),
                "source": p.get("source"),
                "entry": p.get("entry_price"),
                "sl": p.get("stop_loss"),
                "tp": p.get("take_profit"),
            }
            for p in positions[:10]
        ],
        "closed_trades_count": len(closed),
        "ai_review_sample_gate": {
            "closed_trades": len(closed),
            "min_required": 30,
            "tuning_locked": len(closed) < 30,
        },
        "closed_win_rate_pct": round(len(closed_wins) / len(closed) * 100.0, 1) if closed else 0.0,
        "total_realized_pnl": total_realized,
        "hot_events_count": len(ev.get("events") or {}),
        "macro_regimes_count": len(ev.get("macro_regimes") or {}),
        "armed_plans_count": len(ev.get("plans") or {}),
        "shadow_tracking_count": len(tracking),
        "shadow_settled_count": len(settled),
        "shadow_win_rate_pct": round(len(wins) / len(settled) * 100.0, 1) if settled else 0.0,
        "studio_strategies_count": len(studio.get("strategies") or []),
        "last_bias": ev.get("last_bias") or "",
        "native_quantclass": _collect_native_quantclass_brief(data_dir),
    }


async def run_unified_daily_brief(data_dir: Path) -> dict[str, Any]:
    """Generate one consolidated 3-in-1 daily review (AI + deterministic fallback)."""
    now = time.time()
    bjt = datetime.datetime.fromtimestamp(now, tz=datetime.timezone(datetime.timedelta(hours=8)))
    day_str = bjt.strftime("%Y-%m-%d")
    snap = collect_unified_snapshot(data_dir)
    ai_status = get_ai_provider_status()

    used_llm = False
    summary = (
        f"净值 ${snap['equity']:,.2f}（{snap['total_return_pct']:+.2f}% · 回撤 {snap['drawdown_pct']:.2f}% · {snap['brake_label']}）；"
        f"持仓 {snap['open_positions_count']} 笔，已平仓 {snap['closed_trades_count']} 笔（胜率 {snap['closed_win_rate_pct']}%，净盈亏 ${snap['total_realized_pnl']:+.2f}）；"
        f"影子对照追踪 {snap['shadow_tracking_count']} / 已结 {snap['shadow_settled_count']}（胜率 {snap['shadow_win_rate_pct']}%）。"
    )
    next_action = (
        "继续严格按止损/止盈执行现有事件单与规则单，样本不足前不调参。"
        if snap["closed_trades_count"] < 5
        else "复核近 5 笔平仓的 MAE/MFE 诊断，保留高胜率剧本并淘汰负期望规则。"
    )

    if ai_status.get("configured"):
        sys_msg = (
            "你是交易台统一每日复盘 Coach。根据模拟盘持仓/平仓、影子对照胜率与事件池快照，"
            "只输出合法 JSON：{\"summary\":\"80字内核心复盘结论\",\"next_action\":\"50字内明日唯一优先行动\"}。"
            "禁止空话，必须引用真实数字。"
        )
        try:
            raw = await asyncio.wait_for(
                ai_provider.generate_ai_text(
                    [
                        {"role": "system", "content": sys_msg},
                        {"role": "user", "content": json.dumps(snap, ensure_ascii=False)},
                    ],
                    temperature=0.2,
                    max_tokens=400,
                ),
                timeout=30.0,
            )
            start = raw.find("{")
            end = raw.rfind("}")
            if start != -1 and end > start:
                parsed = json.loads(raw[start : end + 1])
                if isinstance(parsed, dict):
                    if parsed.get("summary"):
                        summary = str(parsed["summary"])[:240]
                    if parsed.get("next_action"):
                        next_action = str(parsed["next_action"])[:180]
                    used_llm = True
        except Exception:
            pass

    brief = {
        "id": f"BRIEF_{day_str}_{int(now)}",
        "day_bjt": day_str,
        "created_at": now,
        "bjt_time": bjt.strftime("%Y-%m-%d %H:%M"),
        "used_llm": used_llm,
        "summary": summary,
        "next_action": next_action,
        "snapshot": snap,
    }

    briefs = load_daily_briefs(data_dir, limit=30)
    briefs.append(brief)
    _atomic_write_json(_briefs_path(data_dir), briefs[-30:])

    # Append 1-line digest to append-only lessons.md
    try:
        lp = _lessons_path(data_dir)
        line = f"[{bjt.strftime('%Y-%m-%dT%H:%M:%S+08:00')}] [统一每日复盘] {summary} -> 唯一行动：{next_action}\n"
        with lp.open("a", encoding="utf-8") as fh:
            fh.write(line)
    except Exception:
        pass

    return brief
