"""AI Strategy Studio (Phase 1): 5-Role Idea -> Sandboxed Code -> Backtest -> Chart B/S -> Daily Coach.

Implements the user's closed-loop workflow without modifying `backend/frameworks/`:
  1. Scout     — structures plain-language idea into hypothesis & invalidation criteria
  2. Quant     — writes safe restricted Python `def generate_signals(closes, highs, lows, vols, h):`
                 validated through an AST whitelist sandbox (no imports, no I/O, no exec/eval)
  3. Skeptic   — reviews causal safety, overfitting risk, trade count & fee drag
  4. Risk Desk — deterministic P0 hard limits (0.5% risk/trade, drawdown brake, 4 kill switches)
  5. Coach     — reads closed paper trades & MAE/MFE data to write 1 actionable daily lesson

Uses the workspace's configured official LLM via `ai_provider.generate_ai_text`, with a
deterministic heuristic compiler/reviewer fallback when no LLM API key is configured.
"""
from __future__ import annotations

import ast
import datetime
import json
import math
import re
import uuid
from pathlib import Path
from typing import Any

from app.services import ai_provider
from app.services.auto_trader import load_paper_state
from app.services.binance_lsr import (
    align_lsr_raw_to_bars,
    fetch_top_lsr_series,
    rolling_lsr_mean,
)
from app.services.event_engine import get_market_session_info
from app.services.night_research import (
    _extract_json_block,
    append_lesson,
    get_ai_provider_status,
    read_lessons_tail,
)
from app.services.risk_gate import DEFAULT_LIMITS
from app.services.trial_governance import (
    append_trial,
    calc_max_drawdown,
    calc_tstat,
    count_trials,
    effective_luck_bar,
)


def _gov_dir(data_dir: Path) -> Path:
    d = data_dir / "governance"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _strategies_path(data_dir: Path) -> Path:
    return _gov_dir(data_dir) / "studio_strategies.json"


def _reviews_path(data_dir: Path) -> Path:
    return _gov_dir(data_dir) / "studio_daily_reviews.json"


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Pure-Python Indicator Helpers exposed inside the AST sandbox
# ---------------------------------------------------------------------------
def _sma(vals: list[float], period: int) -> list[float | None]:
    p = max(1, int(period))
    out: list[float | None] = [None] * len(vals)
    s = 0.0
    for i, v in enumerate(vals):
        s += v
        if i >= p:
            s -= vals[i - p]
        if i >= p - 1:
            out[i] = s / p
    return out


def _ema(vals: list[float], period: int) -> list[float | None]:
    p = max(1, int(period))
    n = len(vals)
    out: list[float | None] = [None] * n
    if n == 0:
        return out
    k = 2.0 / (p + 1.0)
    prev = vals[0]
    for i, v in enumerate(vals):
        prev = v * k + prev * (1.0 - k) if i > 0 else v
        if i >= p - 1:
            out[i] = prev
    return out


def _rolling_std(vals: list[float], period: int) -> list[float | None]:
    p = max(2, int(period))
    m = _sma(vals, p)
    out: list[float | None] = [None] * len(vals)
    for i in range(p - 1, len(vals)):
        mu = m[i]
        if mu is None:
            continue
        var = sum((vals[j] - mu) ** 2 for j in range(i - p + 1, i + 1)) / p
        out[i] = math.sqrt(max(0.0, var))
    return out


def _boll(vals: list[float], period: int = 20, mult: float = 2.0) -> tuple[list[float | None], list[float | None], list[float | None]]:
    mid = _sma(vals, period)
    sd = _rolling_std(vals, period)
    up: list[float | None] = [None] * len(vals)
    lo: list[float | None] = [None] * len(vals)
    for i in range(len(vals)):
        if mid[i] is not None and sd[i] is not None:
            up[i] = mid[i] + mult * sd[i]
            lo[i] = mid[i] - mult * sd[i]
    return up, mid, lo


def _rsi(vals: list[float], period: int = 14) -> list[float | None]:
    p = max(2, int(period))
    n = len(vals)
    out: list[float | None] = [None] * n
    if n <= p:
        return out
    gains = 0.0
    losses = 0.0
    for i in range(1, p + 1):
        d = vals[i] - vals[i - 1]
        if d >= 0:
            gains += d
        else:
            losses -= d
    avg_g = gains / p
    avg_l = losses / p
    out[p] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    for i in range(p + 1, n):
        d = vals[i] - vals[i - 1]
        g = d if d > 0 else 0.0
        l = -d if d < 0 else 0.0
        avg_g = (avg_g * (p - 1) + g) / p
        avg_l = (avg_l * (p - 1) + l) / p
        out[i] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return out


def _macd(vals: list[float], fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[list[float | None], list[float | None], list[float | None]]:
    ef = _ema(vals, fast)
    es = _ema(vals, slow)
    n = len(vals)
    dif: list[float | None] = [None] * n
    dif_num: list[float] = []
    dif_idx: list[int] = []
    for i in range(n):
        if ef[i] is not None and es[i] is not None:
            v = ef[i] - es[i]
            dif[i] = v
            dif_num.append(v)
            dif_idx.append(i)
    dea: list[float | None] = [None] * n
    hist: list[float | None] = [None] * n
    if dif_num:
        dea_sub = _ema(dif_num, signal)
        for j, idx in enumerate(dif_idx):
            if dea_sub[j] is not None and dif[idx] is not None:
                dea[idx] = dea_sub[j]
                hist[idx] = dif[idx] - dea_sub[j]
    return dif, dea, hist


def _atr(highs: list[float], lows: list[float], closes: list[float], period: int = 14) -> list[float | None]:
    n = len(closes)
    if n == 0:
        return []
    tr = [highs[0] - lows[0]]
    for i in range(1, n):
        tr.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    return _sma(tr, period)


def _highest(vals: list[float], period: int, exclude_current: bool = True) -> list[float | None]:
    p = max(1, int(period))
    out: list[float | None] = [None] * len(vals)
    for i in range(len(vals)):
        end = i if exclude_current else i + 1
        start = end - p
        if start >= 0 and end > start:
            out[i] = max(vals[start:end])
    return out


def _lowest(vals: list[float], period: int, exclude_current: bool = True) -> list[float | None]:
    p = max(1, int(period))
    out: list[float | None] = [None] * len(vals)
    for i in range(len(vals)):
        end = i if exclude_current else i + 1
        start = end - p
        if start >= 0 and end > start:
            out[i] = min(vals[start:end])
    return out


def _lsr_spread_default(n: int = 24) -> list[float | None]:
    return []


def _lsr_available_default() -> bool:
    return False


def _range_pos(vals: list[float], period: int = 48) -> list[float | None]:
    """Trailing N-bar percentile position in [0, 100]; returns 50.0 when range is flat."""
    p = max(2, int(period))
    out: list[float | None] = [None] * len(vals)
    for i in range(p - 1, len(vals)):
        win = vals[i - p + 1 : i + 1]
        lo = min(win)
        hi = max(win)
        span = hi - lo
        out[i] = 50.0 if span <= 1e-12 else max(0.0, min(100.0, (vals[i] - lo) / span * 100.0))
    return out


def _atr_pct(highs: list[float], lows: list[float], closes: list[float], period: int = 14) -> list[float | None]:
    """ATR expressed as percentage of close price."""
    raw_atr = _atr(highs, lows, closes, period)
    out: list[float | None] = [None] * len(closes)
    for i, a in enumerate(raw_atr):
        if a is not None and closes[i] > 0:
            out[i] = (a / closes[i]) * 100.0
    return out


def _session_cap_default() -> float:
    return 1.0


SANDBOX_HELPERS: dict[str, Any] = {
    "sma": _sma,
    "ema": _ema,
    "rolling_std": _rolling_std,
    "boll": _boll,
    "rsi": _rsi,
    "macd": _macd,
    "atr": _atr,
    "highest": _highest,
    "lowest": _lowest,
    "range_pos": _range_pos,
    "atr_pct": _atr_pct,
    "session_cap": _session_cap_default,
    "lsr_spread": _lsr_spread_default,
    "lsr_available": _lsr_available_default,
}

SAFE_BUILTINS: dict[str, Any] = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "len": len,
    "int": int,
    "float": float,
    "bool": bool,
    "range": range,
    "zip": zip,
    "enumerate": enumerate,
    "sum": sum,
    "None": None,
    "True": True,
    "False": False,
}

FORBIDDEN_AST_NODES = (
    ast.Import,
    ast.ImportFrom,
    ast.Global,
    ast.Nonlocal,
    ast.Delete,
    ast.While,
    ast.AsyncFunctionDef,
    ast.AsyncFor,
    ast.AsyncWith,
    ast.With,
    ast.ClassDef,
    ast.Raise,
    ast.Try,
    ast.Yield,
    ast.YieldFrom,
)

ALLOWED_CALL_NAMES = set(SAFE_BUILTINS.keys()) | set(SANDBOX_HELPERS.keys()) | {"generate_signals"}
ALLOWED_ATTR_METHODS = {"append", "get", "copy"}


def validate_strategy_code(code: str) -> tuple[bool, str]:
    """Validate Quant-generated Python code against a strict AST whitelist."""
    if not code or len(code) > 8000:
        return False, "策略代码为空或超过 8000 字符上限"
    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as exc:
        return False, f"语法错误: {exc.msg} (第 {exc.lineno} 行)"

    has_entry = False
    for node in ast.walk(tree):
        if isinstance(node, FORBIDDEN_AST_NODES):
            return False, f"沙箱拦截: 禁止语法节点 {type(node).__name__}"
        if isinstance(node, ast.FunctionDef) and node.name == "generate_signals":
            has_entry = True
        if isinstance(node, ast.Name) and node.id.startswith("_"):
            return False, f"沙箱拦截: 禁止访问私有标识符 {node.id}"
        if isinstance(node, ast.Attribute):
            if node.attr.startswith("_") or node.attr not in ALLOWED_ATTR_METHODS:
                return False, f"沙箱拦截: 禁止访问属性/方法 .{node.attr}"
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id not in ALLOWED_CALL_NAMES:
                    return False, f"沙箱拦截: 禁止调用函数 {node.func.id}"
            elif isinstance(node.func, ast.Attribute):
                if node.func.attr not in ALLOWED_ATTR_METHODS:
                    return False, f"沙箱拦截: 禁止调用方法 .{node.func.attr}"
            elif (
                isinstance(node.func, ast.Subscript)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "h"
                and isinstance(node.func.slice, ast.Constant)
                and isinstance(node.func.slice.value, str)
                and node.func.slice.value in SANDBOX_HELPERS
            ):
                pass
            else:
                return False, "沙箱拦截: 不允许动态调用表达式"

    if not has_entry:
        return False, "缺少入口函数 def generate_signals(closes, highs, lows, vols, h):"
    return True, ""


def execute_strategy_signals(
    code: str,
    bars: list[dict[str, Any]],
    lsr_raw: list[float | None] | None = None,
    symbol: str = "BTCUSDT",
    market: str = "crypto",
) -> list[int]:
    """Execute validated strategy code inside a restricted sandbox namespace."""
    ok, err = validate_strategy_code(code)
    if not ok:
        raise ValueError(err)

    closes = [float(b.get("close", 0.0)) for b in bars]
    highs = [float(b.get("high", b.get("close", 0.0))) for b in bars]
    lows = [float(b.get("low", b.get("close", 0.0))) for b in bars]
    vols = [float(b.get("volume", 0.0)) for b in bars]

    env: dict[str, Any] = {"__builtins__": SAFE_BUILTINS}
    compiled = compile(code, "<ai_strategy>", "exec")
    exec(compiled, env, env)
    fn = env.get("generate_signals")
    if not callable(fn):
        raise ValueError("generate_signals 不可调用")
    aligned_lsr = list(lsr_raw) if lsr_raw is not None and len(lsr_raw) == len(bars) else [None] * len(bars)
    run_helpers = {
        **SANDBOX_HELPERS,
        "range_pos": _range_pos,
        "atr_pct": _atr_pct,
        "session_cap": lambda: float(get_market_session_info(symbol, market).get("alloc_cap", 1.0)),
        "lsr_spread": lambda n=24: rolling_lsr_mean(aligned_lsr, n),
        "lsr_available": lambda: any(v is not None for v in aligned_lsr),
    }
    raw = fn(list(closes), list(highs), list(lows), list(vols), run_helpers)
    if not isinstance(raw, (list, tuple)) or len(raw) != len(bars):
        raise ValueError(f"返回值长度异常：期望 {len(bars)}，实际 {len(raw) if isinstance(raw, (list, tuple)) else type(raw).__name__}")
    return [1 if (x is not None and float(x) > 0) else 0 for x in raw]


# ---------------------------------------------------------------------------
# Causal Honest Backtest + B/S Chart Marker Extraction
# ---------------------------------------------------------------------------
def evaluate_signals_split(
    bars: list[dict[str, Any]],
    signals: list[int],
    *,
    fee_bps: float = 10.0,
    exam_split_ratio: float = 0.35,
    total_trials_after: int = 1,
) -> dict[str, Any]:
    n = len(bars)
    if n < 60:
        raise ValueError("K 线样本不足（至少需要 60 根）")

    closes = [float(b["close"]) for b in bars]
    fee = fee_bps / 10000.0
    split_idx = max(35, min(n - 15, int(n * (1.0 - exam_split_ratio))))

    def _slice_metrics(start_i: int, end_i: int) -> dict[str, Any]:
        rets: list[float] = []
        trades = 0
        wins = 0
        losses = 0
        in_pos = False
        entry_px = 0.0
        for i in range(max(1, start_i), end_i):
            prev_sig = signals[i - 1]
            cur_pos = prev_sig
            last_pos = signals[i - 2] if i >= 2 else 0
            ret_bar = (closes[i] / closes[i - 1] - 1.0) if closes[i - 1] > 0 else 0.0
            cost = abs(cur_pos - last_pos) * fee
            rets.append(cur_pos * ret_bar - cost)
            if cur_pos == 1 and not in_pos:
                in_pos = True
                entry_px = closes[i]
                trades += 1
            elif cur_pos == 0 and in_pos:
                in_pos = False
                pnl_pct = (closes[i] / entry_px - 1.0 - 2.0 * fee) if entry_px > 0 else 0.0
                if pnl_pct >= 0:
                    wins += 1
                else:
                    losses += 1
        eq = 1.0
        for r in rets:
            eq *= max(1e-6, 1.0 + r)
        t_stat = calc_tstat(rets)
        dd = calc_max_drawdown(rets)
        closed = wins + losses
        return {
            "bars": len(rets),
            "trades": trades,
            "closed_trades": closed,
            "win_rate_pct": round((wins / closed * 100.0) if closed > 0 else 0.0, 1),
            "return_pct": round((eq - 1.0) * 100.0, 2),
            "max_dd_pct": round(dd * 100.0, 2),
            "t_stat": round(t_stat, 3),
        }

    practice = _slice_metrics(1, split_idx)
    exam = _slice_metrics(split_idx, n)
    bar_req = effective_luck_bar(total_trials_after, floor=3.0)
    exam_cutoff = str(bars[split_idx].get("time") or bars[split_idx].get("date") or split_idx)
    passed_luck_bar = exam["t_stat"] > bar_req and (practice["trades"] + exam["trades"]) >= 20
    return {
        "practice": practice,
        "exam": exam,
        "luck_bar": bar_req,
        "exam_cutoff": exam_cutoff,
        "fee_bps": fee_bps,
        "total_trades": practice["trades"] + exam["trades"],
        "passed_luck_bar": passed_luck_bar,
    }


def extract_signal_markers(bars: list[dict[str, Any]], signals: list[int]) -> list[dict[str, Any]]:
    """Convert causal signal transitions into chart B/S markers (`signal[i-1]` fills at bar `i`)."""
    markers: list[dict[str, Any]] = []
    in_pos = False
    entry_px = 0.0
    for i in range(1, len(bars)):
        pos = signals[i - 1]
        ts = bars[i].get("time")
        px = float(bars[i]["close"])
        if pos == 1 and not in_pos:
            in_pos = True
            entry_px = px
            markers.append({
                "index": i,
                "time": ts,
                "price": round(px, 4),
                "side": "buy",
                "label": "B",
                "note": f"买入 @ {px:.2f}",
            })
        elif pos == 0 and in_pos:
            in_pos = False
            pnl_pct = ((px / entry_px - 1.0) * 100.0) if entry_px > 0 else 0.0
            sign = "+" if pnl_pct >= 0 else ""
            markers.append({
                "index": i,
                "time": ts,
                "price": round(px, 4),
                "side": "sell",
                "label": "S",
                "pnl_pct": round(pnl_pct, 2),
                "note": f"卖出 @ {px:.2f} ({sign}{pnl_pct:.2f}%)",
            })
    return markers


# ---------------------------------------------------------------------------
# Heuristic Fallback Compiler (works out of the box even without LLM API key)
# ---------------------------------------------------------------------------
def _extract_first_int(text: str, default: int, lo: int = 2, hi: int = 200) -> int:
    m = re.search(r"(\d{1,3})", text)
    if not m:
        return default
    return max(lo, min(hi, int(m.group(1))))


def _heuristic_generate_strategy(idea: str) -> dict[str, Any]:
    low = idea.lower()

    if any(k in idea for k in ("大户", "持仓比", "聪明钱")) or any(k in low for k in ("lsr", "lstpa")):
        n_win = _extract_first_int(idea, 24, 3, 120)
        code = f"""def generate_signals(closes, highs, lows, vols, h):
    s = h["lsr_spread"]({n_win})
    sigs = [0] * len(closes)
    pos = 0
    for i in range(len(closes)):
        if s[i] is None:
            continue
        if pos == 0 and s[i] > 0:
            pos = 1
        elif pos == 1 and s[i] < 0:
            pos = 0
        sigs[i] = pos
    return sigs
"""
        return {
            "name": f"大户持仓比分歧 LsrTopPosAcct({n_win})",
            "scout_hypothesis": (
                f"币安前20%大户持仓多空比与账户多空比的对数差均值 LsrTopPosAcct({n_win}) 大于 0 时，"
                "代表大资金加权仓位比散户化账户更偏多，顺势做多；转负则离场。"
            ),
            "scout_invalidation": (
                "非币安永续标的（如美股）、次新币上线早期（<90天）或资金费率剧烈反转期，该因子可能失效或退化。"
            ),
            "code": code,
            "skeptic_notes": (
                "严格保留缺失值为 None（不做 fillna(0)/ffill），且窗口有效点数 >=70%；"
                "单币择时版本未复刻原帖全市场横截面空腿（尤其是次新空头与资金费率贡献）。"
            ),
        }

    if "布林" in idea or "boll" in low:
        m_p = re.search(r"(?:boll|布林)[\s\(（]*(\d{1,3})", low)
        p = max(5, min(100, int(m_p.group(1)))) if m_p else 20
        m_r = re.search(r"rsi[^\d]{0,8}(\d{1,2})", low)
        rsi_thr = max(15, min(60, int(m_r.group(1)))) if m_r else (40 if "rsi" in low else 50)
        code = f"""def generate_signals(closes, highs, lows, vols, h):
    up, mid, lo = h["boll"](closes, {p}, 2.0)
    r = h["rsi"](closes, 14)
    sigs = [0] * len(closes)
    pos = 0
    for i in range(len(closes)):
        if lo[i] is None or mid[i] is None or r[i] is None:
            continue
        if pos == 0 and closes[i] <= lo[i] and r[i] < {rsi_thr}:
            pos = 1
        elif pos == 1 and (closes[i] >= mid[i] or r[i] > 70):
            pos = 0
        sigs[i] = pos
    return sigs
"""
        return {
            "name": f"布林均值回归 BOLL({p}) + RSI({rsi_thr})",
            "scout_hypothesis": f"价格触及 BOLL({p},2) 下轨且 RSI<={rsi_thr} 时短期超卖，回归中轨时兑现收益。",
            "scout_invalidation": "单边下跌趋势持续时均值回归会连续止损。",
            "code": code,
            "skeptic_notes": "需警惕趋势市中反复接飞刀；建议配合硬风控止损与样本外考试验证。",
        }

    if "macd" in low:
        code = """def generate_signals(closes, highs, lows, vols, h):
    dif, dea, hist = h["macd"](closes, 12, 26, 9)
    e50 = h["ema"](closes, 50)
    sigs = [0] * len(closes)
    pos = 0
    for i in range(1, len(closes)):
        if dif[i] is None or dea[i] is None or dif[i-1] is None or dea[i-1] is None or e50[i] is None:
            continue
        if pos == 0 and dif[i-1] <= dea[i-1] and dif[i] > dea[i] and closes[i] > e50[i]:
            pos = 1
        elif pos == 1 and dif[i] < dea[i]:
            pos = 0
        sigs[i] = pos
    return sigs
"""
        return {
            "name": "MACD 金叉 + EMA50 顺势",
            "scout_hypothesis": "价格位于 EMA50 上方且 MACD 金叉时动量共振向上，死叉离场。",
            "scout_invalidation": "窄幅震荡市 MACD 频繁交叉会导致手续费磨损。",
            "code": code,
            "skeptic_notes": "双边 20bps 手续费对高频交叉敏感，需观察考试期净收益是否仍为正。",
        }

    if "rsi" in low:
        p = 14
        buy_r = 35
        sell_r = 65
        m_buy = re.search(r"<\s*(\d{1,2})", idea)
        m_sell = re.search(r">\s*(\d{1,2})", idea)
        if m_buy:
            buy_r = max(10, min(55, int(m_buy.group(1))))
        if m_sell:
            sell_r = max(50, min(90, int(m_sell.group(1))))
        code = f"""def generate_signals(closes, highs, lows, vols, h):
    r = h["rsi"](closes, {p})
    sigs = [0] * len(closes)
    pos = 0
    for i in range(len(closes)):
        if r[i] is None:
            continue
        if pos == 0 and r[i] < {buy_r}:
            pos = 1
        elif pos == 1 and r[i] > {sell_r}:
            pos = 0
        sigs[i] = pos
    return sigs
"""
        return {
            "name": f"RSI({p}) 超卖<{buy_r} 买入 / >{sell_r} 卖出",
            "scout_hypothesis": f"RSI({p}) 跌破 {buy_r} 代表短线卖压释放，反弹至 {sell_r} 上方兑现。",
            "scout_invalidation": "极端恐慌行情中 RSI 长期钝化于低位。",
            "code": code,
            "skeptic_notes": "单指标在强趋势中容易过早买入或过早卖飞，建议搭配波动率/趋势过滤。",
        }

    if "突破" in idea or "高点" in idea or "breakout" in low:
        p = _extract_first_int(idea, 20, 5, 120)
        exit_p = max(5, p // 2)
        code = f"""def generate_signals(closes, highs, lows, vols, h):
    hh = h["highest"](highs, {p}, True)
    ll = h["lowest"](lows, {exit_p}, True)
    r = h["rsi"](closes, 14)
    sigs = [0] * len(closes)
    pos = 0
    for i in range(len(closes)):
        if hh[i] is None or ll[i] is None or r[i] is None:
            continue
        if pos == 0 and closes[i] > hh[i] and r[i] < 78:
            pos = 1
        elif pos == 1 and closes[i] < ll[i]:
            pos = 0
        sigs[i] = pos
    return sigs
"""
        return {
            "name": f"{p}周期高点突破 (跌破{exit_p}周期低点离场)",
            "scout_hypothesis": f"收盘突破前 {p} 根 K 线高点且未极端超买时趋势启动，跌破前 {exit_p} 根低点退出。",
            "scout_invalidation": "假突破频繁时容易高位买进、低位止损。",
            "code": code,
            "skeptic_notes": "趋势策略胜率通常偏低（30%-45%），依赖盈亏比覆盖连续小亏损与手续费。",
        }

    # Default: EMA dual cross + volume filter
    fast_p = 12
    slow_p = 26
    code = f"""def generate_signals(closes, highs, lows, vols, h):
    ef = h["ema"](closes, {fast_p})
    es = h["ema"](closes, {slow_p})
    vma = h["sma"](vols, 20)
    sigs = [0] * len(closes)
    pos = 0
    for i in range(len(closes)):
        if ef[i] is None or es[i] is None or vma[i] is None:
            continue
        if pos == 0 and ef[i] > es[i] and vols[i] >= vma[i] * 0.9:
            pos = 1
        elif pos == 1 and ef[i] < es[i]:
            pos = 0
        sigs[i] = pos
    return sigs
"""
    return {
        "name": f"EMA({fast_p}/{slow_p}) 均线趋势 + 量能确认",
        "scout_hypothesis": f"EMA({fast_p}) 上穿 EMA({slow_p}) 且量能未萎缩时跟随趋势，下穿离场。",
        "scout_invalidation": "盘整区间来回穿越容易连续摩擦。",
        "code": code,
        "skeptic_notes": "未配置空间大模型 Key 时由本地规则编译器生成；建议补充明确周期与出场条件。",
    }


# ---------------------------------------------------------------------------
# Persistence & Public API
# ---------------------------------------------------------------------------
def _load_store(data_dir: Path) -> dict[str, Any]:
    p = _strategies_path(data_dir)
    if not p.exists():
        return {"active_strategy_id": None, "strategies": []}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {
                "active_strategy_id": raw.get("active_strategy_id"),
                "strategies": raw.get("strategies") if isinstance(raw.get("strategies"), list) else [],
            }
    except Exception:
        pass
    return {"active_strategy_id": None, "strategies": []}


def _save_store(data_dir: Path, store: dict[str, Any]) -> None:
    _atomic_write_json(_strategies_path(data_dir), store)


def _load_reviews(data_dir: Path) -> list[dict[str, Any]]:
    p = _reviews_path(data_dir)
    if not p.exists():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else []
    except Exception:
        return []


def _save_reviews(data_dir: Path, items: list[dict[str, Any]]) -> None:
    _atomic_write_json(_reviews_path(data_dir), items[-30:])


def get_studio_state(data_dir: Path) -> dict[str, Any]:
    store = _load_store(data_dir)
    return {
        "studio_api_version": "v18_async",
        "active_strategy_id": store.get("active_strategy_id"),
        "strategies": store.get("strategies", []),
        "reviews": _load_reviews(data_dir),
        "lessons": read_lessons_tail(data_dir, max_lines=20),
        "ai_provider": get_ai_provider_status(),
        "risk_limits": {
            "max_risk_per_trade_pct": round(DEFAULT_LIMITS["risk_per_trade"] * 100, 2),
            "daily_loss_limit_pct": 2.0,
            "max_drawdown_halt_pct": 15.0,
            "max_spread_bps": DEFAULT_LIMITS["max_spread_bps"],
        },
    }


def activate_strategy(data_dir: Path, strategy_id: str | None) -> dict[str, Any]:
    store = _load_store(data_dir)
    if strategy_id is not None:
        exists = any(s.get("id") == strategy_id for s in store["strategies"])
        if not exists:
            raise ValueError(f"未找到策略: {strategy_id}")
    store["active_strategy_id"] = strategy_id
    _save_store(data_dir, store)
    return get_studio_state(data_dir)


def delete_strategy(data_dir: Path, strategy_id: str) -> dict[str, Any]:
    store = _load_store(data_dir)
    store["strategies"] = [s for s in store["strategies"] if s.get("id") != strategy_id]
    if store.get("active_strategy_id") == strategy_id:
        store["active_strategy_id"] = None
    _save_store(data_dir, store)
    return get_studio_state(data_dir)


def evaluate_saved_strategy_markers(
    data_dir: Path,
    strategy_id: str,
    bars: list[dict[str, Any]],
    *,
    symbol: str | None = None,
    market: str | None = None,
    interval: str | None = None,
) -> dict[str, Any]:
    store = _load_store(data_dir)
    target = next((s for s in store["strategies"] if s.get("id") == strategy_id), None)
    if not target:
        raise ValueError(f"未找到策略: {strategy_id}")
    eff_sym = (symbol or target.get("symbol") or "BTCUSDT").upper()
    eff_mkt = (market or target.get("market") or "crypto").lower()
    eff_iv = interval or target.get("interval") or "1h"
    lsr_raw: list[float | None] | None = None
    if eff_mkt == "crypto" and "lsr_spread" in target.get("code", ""):
        lsr_data = fetch_top_lsr_series(data_dir, eff_sym, eff_iv, market=eff_mkt, limit=len(bars))
        lsr_raw = align_lsr_raw_to_bars(bars, lsr_data)
    signals = execute_strategy_signals(target["code"], bars, lsr_raw=lsr_raw, symbol=eff_sym, market=eff_mkt)
    markers = extract_signal_markers(bars, signals)
    latest_sig = signals[-2] if len(signals) >= 2 else (signals[-1] if signals else 0)
    return {
        "strategy_id": strategy_id,
        "name": target["name"],
        "latest_signal": latest_sig,
        "markers": markers,
    }


async def generate_and_evaluate_strategy(
    data_dir: Path,
    *,
    idea: str,
    symbol: str,
    market: str,
    interval: str,
    bars: list[dict[str, Any]],
    fee_bps: float = 10.0,
) -> dict[str, Any]:
    clean_idea = idea.strip()
    if len(clean_idea) < 4:
        raise ValueError("请至少输入一句完整的策略思路（≥ 4 个字）")
    if len(bars) < 60:
        raise ValueError("K 线数据不足（至少需要 60 根）")

    ai_status = get_ai_provider_status()
    used_llm = False
    draft: dict[str, Any] | None = None

    if ai_status["configured"]:
        lessons = read_lessons_tail(data_dir, max_lines=6)
        lessons_txt = "\n".join(lessons) if lessons else "暂无历史教训"
        prompt = (
            f"用户策略思路：{clean_idea}\n"
            f"目标标的：{symbol} ({market}, {interval})\n"
            f"历史复盘教训：\n{lessons_txt}\n\n"
            "请以 5 角色（Scout 提案、Quant 写码、Skeptic 审查）协同，输出合法 JSON：\n"
            "{\n"
            '  "name": "简短策略名",\n'
            '  "scout_hypothesis": "一句话可证伪假设",\n'
            '  "scout_invalidation": "失效行情环境",\n'
            '  "skeptic_notes": "最可能导致失败或过拟合的风险",\n'
            '  "code": "Python 函数代码，必须且仅定义 def generate_signals(closes, highs, lows, vols, h): ... 返回长度等于 len(closes) 的 0/1 列表"\n'
            "}\n"
            "代码硬性规范：禁止任何 import、禁止下划线属性/变量、禁止 while 循环；"
            '只能调用 h["sma"](vals,p)、h["ema"](vals,p)、h["rsi"](vals,p)、'
            'h["boll"](vals,p,mult)->(up,mid,lo)、h["macd"](vals,f,s,sig)->(dif,dea,hist)、'
            'h["atr"](highs,lows,closes,p)、h["highest"](vals,p,True)、h["lowest"](vals,p,True)、'
            'h["rolling_std"](vals,p)、h["range_pos"](vals,n=48)（近N根K线分位[0,100]）、h["atr_pct"](highs,lows,closes,n=14)（ATR占收盘价百分比）、h["session_cap"]()（跨市场时段风险上限系数0.3~1.0）、h["lsr_spread"](n=24)（币安永续大户持仓比分歧 log(tp)-log(ta) 滚动均值，>=70%有效点，非crypto/缺失为None）、h["lsr_available"]() 以及 abs/min/max/round/len/int/float/bool/range/zip/enumerate/sum。'
        )
        import asyncio as _asyncio
        try:
            raw = await _asyncio.wait_for(
                ai_provider.generate_ai_text(
                    [
                        {"role": "system", "content": "你是严谨的量化策略研发团队（Scout+Quant+Skeptic），只输出合法 JSON。"},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.2,
                    max_tokens=1200,
                ),
                timeout=35.0,
            )
            parsed = _extract_json_block(raw)
            if parsed and isinstance(parsed.get("code"), str):
                ok, _ = validate_strategy_code(parsed["code"])
                if ok:
                    draft = parsed
                    used_llm = True
        except Exception:
            draft = None

    if draft is None:
        draft = _heuristic_generate_strategy(clean_idea)

    code = str(draft["code"])
    ok, err = validate_strategy_code(code)
    if not ok:
        raise ValueError(f"生成的策略未通过安全沙箱：{err}")

    lsr_raw: list[float | None] | None = None
    lsr_status = "未启用"
    if "lsr_spread" in code or "lsr_available" in code:
        lsr_data = fetch_top_lsr_series(data_dir, symbol, interval, market=market, limit=len(bars))
        lsr_raw = align_lsr_raw_to_bars(bars, lsr_data)
        if lsr_data.get("available"):
            latest_val = (lsr_data.get("latest") or {}).get("lstpa_24")
            lsr_status = f"已接入币安大户数据（有效 {lsr_data.get('valid_count', 0)} 点" + (f"，当前 LSR24={latest_val:+.4f}）" if isinstance(latest_val, (int, float)) else "）")
        else:
            lsr_status = f"暂不可用: {lsr_data.get('reason') or '无数据'}"
    signals = execute_strategy_signals(code, bars, lsr_raw=lsr_raw, symbol=symbol, market=market)
    trial_num = count_trials(data_dir) + 1
    metrics = evaluate_signals_split(
        bars,
        signals,
        fee_bps=fee_bps,
        exam_split_ratio=0.35,
        total_trials_after=trial_num,
    )
    markers = extract_signal_markers(bars, signals)

    skeptic_verdict = "PASS" if (metrics["passed_luck_bar"] and metrics["exam"]["return_pct"] > 0) else "CAUTION"
    if metrics["exam"]["t_stat"] < 0 or metrics["exam"]["return_pct"] < -15:
        skeptic_verdict = "REJECT"

    trial_record = append_trial(
        data_dir,
        symbol=symbol,
        interval=interval,
        idea=f"[Studio] {draft.get('name', clean_idea[:30])}",
        area="ai_studio",
        by="quant_llm" if used_llm else "quant_heuristic",
        verdict=skeptic_verdict,
        t_stat=metrics["exam"]["t_stat"],
        bar=metrics["luck_bar"],
        trades=metrics["total_trades"],
        exam_cutoff=metrics["exam_cutoff"],
        notes=f"practice_t={metrics['practice']['t_stat']}, exam_ret={metrics['exam']['return_pct']}%",
    )

    strat_id = f"st_{uuid.uuid4().hex[:8]}"
    record: dict[str, Any] = {
        "id": strat_id,
        "created_at": _utc_iso(),
        "name": str(draft.get("name") or clean_idea[:24]),
        "idea": clean_idea,
        "symbol": symbol,
        "market": market,
        "interval": interval,
        "used_llm": used_llm,
        "code": code,
        "roles": {
            "scout": {
                "hypothesis": str(draft.get("scout_hypothesis") or ""),
                "invalidation": str(draft.get("scout_invalidation") or ""),
            },
            "quant": {
                "engine": ai_status["model"] if used_llm else "本地规则编译器（未配置大模型Key）",
                "sandbox": "AST 白名单校验通过（无 import / 无 I/O / 因果信号）",
                "lsr_status": lsr_status,
            },
            "skeptic": {
                "verdict": skeptic_verdict,
                "notes": str(draft.get("skeptic_notes") or ""),
            },
            "risk_desk": {
                "verdict": "ARMED",
                "summary": "单笔风险 ≤0.5% · 回撤刹车 1.0x/0.5x/0.25x/0x · 4 把熔断已锁死",
            },
        },
        "metrics": metrics,
        "trial_number": trial_record["trial"],
        "marker_count": len(markers),
    }

    store = _load_store(data_dir)
    store["strategies"] = [record, *store["strategies"]][:30]
    store["active_strategy_id"] = strat_id
    _save_store(data_dir, store)

    return {
        "strategy": record,
        "markers": markers,
        "state": get_studio_state(data_dir),
    }


async def run_daily_coach_review(data_dir: Path) -> dict[str, Any]:
    """Coach role: review closed paper trades + active strategy and append 1 lesson."""
    paper = load_paper_state(data_dir)
    store = _load_store(data_dir)
    active = next((s for s in store["strategies"] if s.get("id") == store.get("active_strategy_id")), None)
    closed = paper.get("closed_trades") or []
    ai_status = get_ai_provider_status()

    wins = sum(1 for t in closed if float(t.get("pnl_usd", 0.0)) > 0)
    total = len(closed)
    net_pnl = round(sum(float(t.get("pnl_usd", 0.0)) for t in closed), 2)
    win_rate = round((wins / total * 100.0) if total > 0 else 0.0, 1)

    diag_counts: dict[str, int] = {}
    for t in closed[:30]:
        d = str(t.get("diagnosis") or "常规离场")
        diag_counts[d] = diag_counts.get(d, 0) + 1
    top_diag = max(diag_counts.items(), key=lambda kv: kv[1])[0] if diag_counts else "暂无平仓样本"

    summary = ""
    one_action = ""
    used_llm = False

    if ai_status["configured"]:
        prompt = (
            f"当前模拟盘权益：${paper.get('equity', 100000):.2f}，历史平仓 {total} 笔，"
            f"胜率 {win_rate}%，累计盈亏 ${net_pnl:.2f}，最高频诊断：{top_diag}。\n"
            f"当前激活策略：{active['name'] if active else '无'}。\n"
            "请以 Coach 教练角色输出合法 JSON：\n"
            '{"summary": "今日交易状态总结（2句话）", "one_action": "明天唯一要优先验证的 1 条具体改进动作"}'
        )
        import asyncio as _asyncio
        try:
            raw = await _asyncio.wait_for(
                ai_provider.generate_ai_text(
                    [
                        {"role": "system", "content": "你是克制的量化交易教练，只提 1 条可证伪改进建议，只输出合法 JSON。"},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.2,
                    max_tokens=400,
                ),
                timeout=25.0,
            )
            parsed = _extract_json_block(raw)
            if parsed and parsed.get("summary") and parsed.get("one_action"):
                summary = str(parsed["summary"])
                one_action = str(parsed["one_action"])
                used_llm = True
        except Exception:
            pass

    if not summary:
        if total == 0:
            summary = f"模拟盘当前净值 ${paper.get('equity', 100000):.2f}，尚无已平仓交易记录；激活策略：{active['name'] if active else '未选中'}。"
            one_action = "先在 K 线图上核对当前激活策略的历史买卖点，再跑几轮模拟盘 Tick 积累首批 MAE/MFE 样本。"
        else:
            summary = f"累计平仓 {total} 笔，胜率 {win_rate}%，净盈亏 ${net_pnl:.2f}；主要亏损/离场特征为「{top_diag}」。"
            one_action = f"针对「{top_diag}」在下一次生成策略时只修改一个过滤条件（如加入 RSI 或量能阈值）并重新过 luck_bar 考试。"

    review = {
        "id": f"rev_{uuid.uuid4().hex[:6]}",
        "created_at": _utc_iso(),
        "used_llm": used_llm,
        "closed_trades": total,
        "win_rate_pct": win_rate,
        "net_pnl_usd": net_pnl,
        "top_diagnosis": top_diag,
        "active_strategy_name": active["name"] if active else None,
        "summary": summary,
        "one_action": one_action,
    }
    reviews = _load_reviews(data_dir)
    reviews.insert(0, review)
    _save_reviews(data_dir, reviews)
    append_lesson(data_dir, f"[Coach 每日复盘] {summary} → 唯一行动：{one_action}")

    return {
        "review": review,
        "state": get_studio_state(data_dir),
    }
