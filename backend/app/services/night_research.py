"""Mode A Night Research Engine (Muse Official LLM via ai_provider + P1 3-Gate Referee).

Implements the separated 3-role research loop without Claude Code CLI:
  1. Coach  — inspects recent auto-paper MAE/MFE closed trades & lessons.md
  2. Scout  — proposes 1 structured challenger from the whitelisted rule DSL (never evals code)
  3. Skeptic + Math Referee — runs zero-warmup-loss causal Practice/Exam split, appends
     permanently to trials.csv, checks all 3 gates + COACH_LOCK (<=1 promotion/week).
     Promotes atomically to playbook.json only on full pass; otherwise logs to lessons.md.
"""
from __future__ import annotations

import datetime
import json
import re
from pathlib import Path
from typing import Any

from app.services import ai_provider
from app.services.auto_trader import (
    ALLOWED_RULES,
    load_paper_state,
    load_playbook,
    save_playbook,
)
from app.services.trial_governance import (
    append_trial,
    calc_tstat,
    count_trials,
    evaluate_promotion_gate,
    MIN_TRADES_FOR_AI_TUNING,
    run_honest_backtest_split,
)


def _gov_dir(data_dir: Path) -> Path:
    d = data_dir / "governance"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _lessons_path(data_dir: Path) -> Path:
    return _gov_dir(data_dir) / "lessons.md"


def _last_research_path(data_dir: Path) -> Path:
    return _gov_dir(data_dir) / "last_research.json"


def _utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_lessons_tail(data_dir: Path, max_lines: int = 24) -> list[str]:
    p = _lessons_path(data_dir)
    if not p.exists():
        return []
    lines = [ln.strip() for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.strip().startswith("#")]
    return lines[-max_lines:]


def append_lesson(data_dir: Path, entry: str) -> None:
    p = _lessons_path(data_dir)
    if not p.exists():
        p.write_text("# 策略证伪与复盘教训 (lessons.md)\n\n", encoding="utf-8")
    with p.open("a", encoding="utf-8") as fh:
        fh.write(f"- [{_utc_iso()}] {entry}\n")


def load_last_research(data_dir: Path) -> dict[str, Any] | None:
    p = _last_research_path(data_dir)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def get_ai_provider_status() -> dict[str, Any]:
    configured = ai_provider.ai_configured()
    return {
        "configured": configured,
        "provider": ai_provider.current_ai_provider(),
        "model": ai_provider.current_ai_model() if configured else "未配置（将自动使用启发式降级）",
    }


def _extract_json_block(text: str) -> dict[str, Any] | None:
    raw = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, flags=re.S)
    cand = m.group(1) if m else raw
    start = cand.find("{")
    end = cand.rfind("}")
    if start >= 0 and end > start:
        try:
            obj = json.loads(cand[start : end + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            return None
    return None


def _heuristic_coach_scout(
    champion_rule: str,
    closed_trades: list[dict[str, Any]],
) -> dict[str, Any]:
    candidates = [r for r in ALLOWED_RULES if r != champion_rule]
    if not closed_trades:
        chosen = "trend50_vol_filter" if champion_rule == "trend50" else candidates[0]
        return {
            "coach_summary": "模拟盘尚无平仓样本，优先测试在基准趋势规则上叠加量能过滤以降低震荡假突破。",
            "challenger_rule": chosen,
            "hypothesis": f"在未见过的样本外考试期检验 {chosen} 是否能以更低回撤击败当前冠军 {champion_rule}。",
            "skeptic_risk": "样本外交易笔数可能偏少，且单边 10bps 费用会压缩微弱超额收益。",
        }
    diag_counts: dict[str, int] = {}
    for t in closed_trades[:20]:
        d = str(t.get("diagnosis") or "未知")
        diag_counts[d] = diag_counts.get(d, 0) + 1
    top_diag = max(diag_counts.items(), key=lambda kv: kv[1])[0]
    if top_diag in ("方向失效", "止损过窄被扫"):
        chosen = "trend50_vol_filter" if "trend50_vol_filter" in candidates else candidates[0]
    elif top_diag == "浮盈回吐未锁利":
        chosen = "ema_cross" if "ema_cross" in candidates else candidates[0]
    else:
        chosen = candidates[0]
    return {
        "coach_summary": f"最近 {len(closed_trades[:20])} 笔平仓中最高频问题为「{top_diag}」（{diag_counts[top_diag]} 笔）。",
        "challenger_rule": chosen,
        "hypothesis": f"针对「{top_diag}」，提出挑战者 {chosen} 对比冠军 {champion_rule} 进行样本外三关验证。",
        "skeptic_risk": "需防范参数在近期行情偶然拟合，必须以动态 luck_bar(N) 为硬门槛。",
    }


async def run_night_research_cycle(
    data_dir: Path,
    bars: list[dict[str, Any]],
    *,
    exam_split_ratio: float = 0.35,
) -> dict[str, Any]:
    """Run one complete Muse AI Night Research + P1 3-Gate Promotion cycle."""
    pb = load_playbook(data_dir)
    st = load_paper_state(data_dir)
    closed_trades = list(st.get("closed_trades") or [])
    lessons = read_lessons_tail(data_dir, max_lines=10)
    champion_rule = str(pb.get("champion_rule") or "trend50")
    candidates = [r for r in ALLOWED_RULES if r != champion_rule]

    if len(bars) < 80:
        raise ValueError(f"可用 K 线不足（仅 {len(bars)} 根，至少需要 80 根切分训练/考试期）")

    # Stage 1 & 2: Coach + Scout via Muse Official LLM (or deterministic fallback if unconfigured)
    ai_status = get_ai_provider_status()
    ai_used = False
    ai_error: str | None = None
    proposal: dict[str, Any] | None = None

    ai_tuning_locked = len(closed_trades) < MIN_TRADES_FOR_AI_TUNING
    if ai_tuning_locked:
        ai_error = f"实盘/模拟盘平仓样本不足（{len(closed_trades)}/{MIN_TRADES_FOR_AI_TUNING} 笔），已锁定 AI 调参，仅执行纯代码样本外证伪"
    if ai_status["configured"] and not ai_tuning_locked:
        prompt = (
            "你是量化交易台的夜间研究团队（依次扮演 Coach 复盘官、Scout 策略研究员、Skeptic 证伪裁判）。\n"
            "你只能从以下白名单挑战者规则中选择 1 个（不能修改风控参数，不能编造规则名）：\n"
            f"可选挑战者：{candidates}\n"
            f"当前冠军规则：{champion_rule}（标的 {pb['symbol']} · 周期 {pb['interval']}）\n"
            f"最近平仓 MAE/MFE 记录（最多 8 笔）：{json.dumps(closed_trades[:8], ensure_ascii=False)}\n"
            f"历史证伪教训 lessons.md：{json.dumps(lessons[-6:], ensure_ascii=False)}\n\n"
            "请严格只输出一个 JSON 对象，包含 4 个字段：\n"
            '{"coach_summary": "一句话总结当前最大问题", '
            '"challenger_rule": "必须严格等于上述可选挑战者之一", '
            '"hypothesis": "为什么该挑战者可能在样本外击败冠军", '
            '"skeptic_risk": "最可能导致该挑战者失败的风险点"}'
        )
        try:
            raw = await ai_provider.generate_ai_text(
                [
                    {"role": "system", "content": "你是严谨的量化研究员，只输出合法 JSON，不输出多余解释。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
                max_tokens=800,
                timeout=45.0,
            )
            parsed = _extract_json_block(raw)
            if parsed and str(parsed.get("challenger_rule", "")).strip() in candidates:
                proposal = {
                    "coach_summary": str(parsed.get("coach_summary") or "").strip() or "已完成复盘",
                    "challenger_rule": str(parsed["challenger_rule"]).strip(),
                    "hypothesis": str(parsed.get("hypothesis") or "").strip() or "样本外三关验证",
                    "skeptic_risk": str(parsed.get("skeptic_risk") or "").strip() or "样本外过拟合风险",
                }
                ai_used = True
            else:
                ai_error = "模型输出未命中白名单 JSON，已自动切换启发式降级"
        except Exception as exc:
            ai_error = f"模型调用失败({type(exc).__name__})，已自动切换启发式降级"

    if proposal is None:
        proposal = _heuristic_coach_scout(champion_rule, closed_trades)

    challenger_rule = proposal["challenger_rule"]

    # Stage 3: Skeptic + Deterministic Math Referee (Zero-Warmup-Loss Causal Split + P1 3-Gate)
    split_idx = max(55, int(len(bars) * (1.0 - exam_split_ratio)))
    exam_cutoff_str = datetime.datetime.fromtimestamp(
        int(bars[split_idx].get("time") or bars[split_idx].get("ts") or 0), tz=datetime.timezone.utc
    ).strftime("%Y-%m-%d")

    fee_bps = float(pb.get("fee_bps", 10.0))
    _, _, exam_champ, _ = run_honest_backtest_split(bars, champion_rule, split_idx, fee_bps=fee_bps)
    prac_chall, prac_trades, exam_chall, exam_trades = run_honest_backtest_split(
        bars, challenger_rule, split_idx, fee_bps=fee_bps
    )

    next_trial_n = count_trials(data_dir) + 1
    gate_res = evaluate_promotion_gate(
        champion_returns=exam_champ,
        challenger_returns=exam_chall,
        total_trials=next_trial_n,
        challenger_trades=exam_trades,
    )
    practice_t = round(calc_tstat(prac_chall), 2)

    coach_locked = int(pb.get("promotions_this_week") or 0) >= 1
    promoted_to_playbook = False
    final_action = "REJECTED"

    if gate_res["promoted"] and not coach_locked:
        save_playbook(
            data_dir,
            {
                "champion_rule": challenger_rule,
                "promotions_this_week": int(pb.get("promotions_this_week") or 0) + 1,
                "last_promotion_at": _utc_iso(),
            },
        )
        promoted_to_playbook = True
        final_action = "PROMOTED"
        append_lesson(
            data_dir,
            f"PROMOTED {pb['symbol']} {pb['interval']}: {challenger_rule} 击败 {champion_rule} "
            f"(exam_t={gate_res['t_challenger']}, gain_t={gate_res['t_gain_vs_champion']}, bar={gate_res['luck_bar']})",
        )
    elif gate_res["promoted"] and coach_locked:
        final_action = "BLOCKED_BY_COACH_LOCK"
        append_lesson(
            data_dir,
            f"COACH_LOCK {pb['symbol']} {pb['interval']}: {challenger_rule} 通过三关但本周已晋升 1 次，延后至下周",
        )
    else:
        append_lesson(
            data_dir,
            f"REJECTED {pb['symbol']} {pb['interval']}: {challenger_rule} vs {champion_rule} 未过三关 "
            f"(exam_t={gate_res['t_challenger']}/{gate_res['luck_bar']}, gain_t={gate_res['t_gain_vs_champion']}) — {proposal['skeptic_risk']}",
        )

    logged_trial = append_trial(
        data_dir,
        symbol=pb["symbol"],
        interval=pb["interval"],
        idea=f"[NightResearch] {challenger_rule} vs {champion_rule}",
        area="night_research",
        by="muse_ai" if ai_used else "heuristic_fallback",
        verdict=final_action,
        t_stat=gate_res["t_challenger"],
        bar=gate_res["luck_bar"],
        trades=exam_trades,
        exam_cutoff=exam_cutoff_str,
        notes=f"practice_t={practice_t}, gain_t={gate_res['t_gain_vs_champion']}",
    )

    report = {
        "run_at": _utc_iso(),
        "ai_used": ai_used,
        "ai_tuning_locked": ai_tuning_locked,
        "min_trades_required": MIN_TRADES_FOR_AI_TUNING,
        "model": ai_status["model"] if ai_used else (ai_error or ai_status["model"]),
        "symbol": pb["symbol"],
        "market": pb["market"],
        "interval": pb["interval"],
        "champion_before": champion_rule,
        "challenger_proposed": challenger_rule,
        "coach_summary": proposal["coach_summary"],
        "hypothesis": proposal["hypothesis"],
        "skeptic_risk": proposal["skeptic_risk"],
        "practice_bars": split_idx,
        "exam_bars": len(bars) - split_idx,
        "exam_cutoff": exam_cutoff_str,
        "practice_t_challenger": practice_t,
        "practice_trades": prac_trades,
        "gate": gate_res,
        "final_action": final_action,
        "promoted_to_playbook": promoted_to_playbook,
        "logged_trial": logged_trial,
    }
    _last_research_path(data_dir).write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report
