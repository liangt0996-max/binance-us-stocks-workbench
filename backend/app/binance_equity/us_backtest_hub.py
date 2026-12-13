"""自研 Python 美股回测框架插件管理与执行中心。

允许用户在「回测」栏导入自己的 Python 回测框架（.py），
按统一的 `run_backtest(strategy_module, market_data, config) -> dict` 契约，
对接币安 24×7 美股代币策略、历史数据与 SPY 基准，输出标准化净值曲线与逐笔成交报告。
"""
from __future__ import annotations

import ast
import json
import logging
import re
import threading
import time
import types
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.services.fs_utils import atomic_write_text

from .tokenized_universe import get_tokenized_universe, resolve_token_symbol
from .us_strategy_hub import (
    fetch_us_ohlcv_bundle,
    get_us_strategy,
    load_strategy_module,
)

logger = logging.getLogger(__name__)

_LOCK = threading.RLock()
_ID_RE = re.compile(r"^[a-zA-Z0-9_\-]{2,64}$")

_FORBIDDEN_IMPORTS = {
    "subprocess",
    "shutil",
    "socket",
    "ctypes",
    "multiprocessing",
    "pty",
    "resource",
}
_FORBIDDEN_CALLS = {"eval", "exec", "compile", "__import__", "open"}

DEFAULT_US_BACKTEST_TEMPLATE = '''"""自定义币安 24×7 美股代币 Python 回测框架模板。"""
import math

FRAMEWORK_META = {
    "id": "us_tokenized_24x7_bt",
    "name": "币安美股代币 24×7 回测框架",
    "version": "1.0.0",
    "description": "支持 USDC 碎股、T+0、零佣金、可配盘口滑点与 SPY 基准对比",
    "supports_24x7": True,
    "supports_fractional": True,
}


def run_backtest(strategy_module, market_data: dict, config: dict) -> dict:
    """
    参数:
      strategy_module: 已加载的 Python 策略模块（包含 META 和 generate_signals）
      market_data: {symbol: [{"date", "open", "high", "low", "close", "volume"}, ...]}
      config: {
        "initial_cash_usd": 10000.0,
        "slippage_bps": 5.0,
        "commission_pct": 0.0,
        "benchmark": "SPY",
        "max_positions": 5,
        "hold_days": 5,
        "params": {...},
      }
    返回标准回测报告 dict: {"metrics", "equity_curve", "trades"}
    """
    initial_cash = float(config.get("initial_cash_usd", 10000.0))
    slippage = float(config.get("slippage_bps", 5.0)) / 10000.0
    max_positions = max(1, int(config.get("max_positions", 5)))
    hold_days = max(1, int(config.get("hold_days", 5)))
    benchmark_sym = str(config.get("benchmark", "SPY")).upper()
    params = config.get("params") or {}

    # 汇总所有交易日
    all_dates = sorted({b["date"] for bars in market_data.values() for b in bars})
    if len(all_dates) < 12:
        raise ValueError("历史数据天数不足，至少需要 12 个交易日")

    # 建索引: symbol -> {date: bar}
    price_map = {
        sym: {b["date"]: b for b in bars}
        for sym, bars in market_data.items()
    }
    bench_bars = price_map.get(benchmark_sym, {})
    bench_start = None

    cash = initial_cash
    positions = {}  # sym -> {"qty", "entry_price", "entry_idx"}
    equity_curve = []
    trades = []
    fn = getattr(strategy_module, "generate_signals", None) or getattr(strategy_module, "screen")

    warmup = min(15, len(all_dates) // 3)
    for idx, d in enumerate(all_dates):
        # 1. 到期平仓 (T+0 / 持有 N 日)
        for sym in list(positions.keys()):
            pos = positions[sym]
            bar = price_map.get(sym, {}).get(d)
            if bar and (idx - pos["entry_idx"]) >= hold_days:
                sell_px = float(bar["close"]) * (1.0 - slippage)
                proceeds = pos["qty"] * sell_px
                pnl = proceeds - pos["cost"]
                cash += proceeds
                trades.append({
                    "date": d,
                    "symbol": sym,
                    "side": "SELL",
                    "price": round(sell_px, 4),
                    "quantity": round(pos["qty"], 6),
                    "notional_usd": round(proceeds, 2),
                    "pnl_usd": round(pnl, 2),
                    "reason": f"持有满 {hold_days} 日平仓",
                })
                del positions[sym]

        # 2. 预热期后调用策略生成新信号
        if idx >= warmup and len(positions) < max_positions:
            sliced = {
                sym: [b for b in bars if b["date"] <= d]
                for sym, bars in market_data.items()
            }
            ctx = {"trading_hours": "24x7", "quote_asset": "USDC", "as_of": d}
            sigs = fn(sliced, params, ctx) or []
            for sig in sigs:
                if len(positions) >= max_positions:
                    break
                sym = str(sig.get("symbol", "")).upper()
                if not sym or sym in positions or str(sig.get("side", "BUY")).upper() != "BUY":
                    continue
                bar = price_map.get(sym, {}).get(d)
                if not bar:
                    continue
                alloc = min(cash, float(sig.get("notional_usd") or (initial_cash / max_positions)))
                if alloc < 1.0:
                    continue
                buy_px = float(bar["close"]) * (1.0 + slippage)
                qty = alloc / buy_px
                cash -= alloc
                positions[sym] = {"qty": qty, "entry_price": buy_px, "cost": alloc, "entry_idx": idx}
                trades.append({
                    "date": d,
                    "symbol": sym,
                    "side": "BUY",
                    "price": round(buy_px, 4),
                    "quantity": round(qty, 6),
                    "notional_usd": round(alloc, 2),
                    "pnl_usd": 0.0,
                    "reason": str(sig.get("reason", "策略买入")),
                })

        # 3. 当日市值净值
        mkt_val = 0.0
        for sym, pos in positions.items():
            bar = price_map.get(sym, {}).get(d)
            px = float(bar["close"]) if bar else pos["entry_price"]
            mkt_val += pos["qty"] * px
        total_eq = cash + mkt_val

        bench_bar = bench_bars.get(d)
        if bench_bar:
            if bench_start is None:
                bench_start = float(bench_bar["close"])
            bench_eq = initial_cash * (float(bench_bar["close"]) / bench_start)
        else:
            bench_eq = equity_curve[-1]["benchmark"] if equity_curve else initial_cash

        equity_curve.append({
            "date": d,
            "equity": round(total_eq, 2),
            "benchmark": round(bench_eq, 2),
        })

    # 绩效统计
    final_eq = equity_curve[-1]["equity"]
    final_bench = equity_curve[-1]["benchmark"]
    total_ret = (final_eq - initial_cash) / initial_cash * 100.0
    bench_ret = (final_bench - initial_cash) / initial_cash * 100.0

    peak = initial_cash
    max_dd = 0.0
    daily_rets = []
    for i, pt in enumerate(equity_curve):
        eq = pt["equity"]
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
        if i > 0 and equity_curve[i - 1]["equity"] > 0:
            daily_rets.append((eq - equity_curve[i - 1]["equity"]) / equity_curve[i - 1]["equity"])

    if len(daily_rets) >= 2:
        mean_r = sum(daily_rets) / len(daily_rets)
        var_r = sum((r - mean_r) ** 2 for r in daily_rets) / (len(daily_rets) - 1)
        std_r = math.sqrt(var_r)
        sharpe = (mean_r / std_r * math.sqrt(252)) if std_r > 1e-12 else 0.0
    else:
        sharpe = 0.0

    sells = [t for t in trades if t["side"] == "SELL"]
    wins = [t for t in sells if t["pnl_usd"] > 0]
    win_rate = (len(wins) / len(sells) * 100.0) if sells else 0.0

    return {
        "metrics": {
            "initial_cash_usd": round(initial_cash, 2),
            "final_equity_usd": round(final_eq, 2),
            "total_return_pct": round(total_ret, 2),
            "benchmark_return_pct": round(bench_ret, 2),
            "excess_return_pct": round(total_ret - bench_ret, 2),
            "sharpe": round(sharpe, 2),
            "max_drawdown_pct": round(max_dd, 2),
            "win_rate_pct": round(win_rate, 2),
            "trade_count": len(trades),
        },
        "equity_curve": equity_curve,
        "trades": trades,
    }
'''


def _frameworks_dir(data_dir: Path | None = None) -> Path:
    if data_dir is None:
        from app.config import settings
        data_dir = settings.data_dir
    d = Path(data_dir) / "user_data" / "us_backtest_frameworks"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _index_path(data_dir: Path | None = None) -> Path:
    return _frameworks_dir(data_dir) / "index.json"


def _load_index(data_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    p = _index_path(data_dir)
    if not p.exists():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _save_index(idx: dict[str, dict[str, Any]], data_dir: Path | None = None) -> None:
    atomic_write_text(_index_path(data_dir), json.dumps(idx, indent=2, ensure_ascii=False))


def _load_framework_module(code: str, *, module_name: str = "custom_us_backtest") -> types.ModuleType:
    mod = types.ModuleType(module_name)
    exec(compile(code, f"<{module_name}>", "exec"), mod.__dict__)  # noqa: S102
    return mod


def validate_framework_source(code: str) -> dict[str, Any]:
    src = (code or "").strip()
    if not src:
        raise ValueError("回测框架代码不能为空")
    if len(src) > 300_000:
        raise ValueError("回测框架代码体积超过 300KB 限制")

    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        raise ValueError(f"Python 语法错误 (第 {exc.lineno} 行): {exc.msg}") from exc

    has_meta = False
    has_run = False

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in _FORBIDDEN_IMPORTS:
                    raise ValueError(f"安全拦截: 不允许导入受限模块 `{root}`")
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root in _FORBIDDEN_IMPORTS:
                raise ValueError(f"安全拦截: 不允许从受限模块 `{root}` 导入")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_CALLS:
                raise ValueError(f"安全拦截: 不允许直接调用 `{node.func.id}()`")

    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "FRAMEWORK_META":
                    has_meta = True
        elif isinstance(node, ast.FunctionDef) and node.name == "run_backtest":
            has_run = True

    if not has_meta:
        raise ValueError("回测框架必须定义顶层字典 `FRAMEWORK_META = {...}`")
    if not has_run:
        raise ValueError("回测框架必须定义 `def run_backtest(strategy_module, market_data, config) -> dict`")

    mod = _load_framework_module(src, module_name="_validate_us_framework")
    meta = getattr(mod, "FRAMEWORK_META", None)
    if not isinstance(meta, dict):
        raise ValueError("`FRAMEWORK_META` 必须是一个 Python dict")

    fid = str(meta.get("id") or "").strip()
    if not _ID_RE.match(fid):
        raise ValueError("`FRAMEWORK_META['id']` 须为 2-64 位字母、数字、下划线或短横线")

    return {
        "id": fid,
        "name": str(meta.get("name") or fid).strip(),
        "version": str(meta.get("version") or "1.0.0"),
        "description": str(meta.get("description") or ""),
        "supports_24x7": bool(meta.get("supports_24x7", True)),
        "supports_fractional": bool(meta.get("supports_fractional", True)),
    }


def list_us_frameworks(data_dir: Path | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        idx = _load_index(data_dir)
        return sorted(idx.values(), key=lambda x: x.get("updated_at", ""), reverse=True)


def get_us_framework(framework_id: str, data_dir: Path | None = None) -> dict[str, Any] | None:
    with _LOCK:
        idx = _load_index(data_dir)
        meta = idx.get(framework_id)
        if not meta:
            return None
        code_path = _frameworks_dir(data_dir) / f"{framework_id}.py"
        code = code_path.read_text(encoding="utf-8") if code_path.exists() else ""
        return {**meta, "code": code}


def import_us_framework(
    code: str,
    *,
    filename: str | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    meta = validate_framework_source(code)
    fid = meta["id"]
    now_iso = datetime.now(timezone.utc).isoformat()
    with _LOCK:
        idx = _load_index(data_dir)
        created_at = idx.get(fid, {}).get("created_at") or now_iso
        record = {
            **meta,
            "filename": filename or f"{fid}.py",
            "created_at": created_at,
            "updated_at": now_iso,
        }
        code_path = _frameworks_dir(data_dir) / f"{fid}.py"
        atomic_write_text(code_path, code)
        idx[fid] = record
        _save_index(idx, data_dir)
        return record


def delete_us_framework(framework_id: str, data_dir: Path | None = None) -> bool:
    with _LOCK:
        idx = _load_index(data_dir)
        if framework_id not in idx:
            return False
        idx.pop(framework_id, None)
        _save_index(idx, data_dir)
        code_path = _frameworks_dir(data_dir) / f"{framework_id}.py"
        if code_path.exists():
            code_path.unlink()
        return True


def run_us_framework_backtest(
    *,
    framework_id: str,
    strategy_id: str,
    config: dict[str, Any] | None = None,
    symbols: list[str] | None = None,
    days: int = 90,
    market_data: dict[str, list[dict[str, Any]]] | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """用指定的自研 Python 回测框架回测指定的自研 Python 美股策略。"""
    t0 = time.perf_counter()
    fw = get_us_framework(framework_id, data_dir=data_dir)
    if not fw:
        raise ValueError(f"未找到回测框架: {framework_id}")
    st = get_us_strategy(strategy_id, data_dir=data_dir)
    if not st:
        raise ValueError(f"未找到美股策略: {strategy_id}")

    uni_items = get_tokenized_universe(only_tradable=True)["items"]
    target_symbols = list(symbols) if symbols else [item["symbol"] for item in uni_items[:20]]
    benchmark = str((config or {}).get("benchmark") or "SPY").upper()
    if benchmark not in target_symbols:
        target_symbols.insert(0, benchmark)

    data = market_data if market_data is not None else fetch_us_ohlcv_bundle(target_symbols, days=days)
    if not data:
        raise ValueError("未能获取到美股历史行情数据，请检查网络或标的列表")

    fw_mod = _load_framework_module(fw["code"], module_name=f"us_bt_fw_{framework_id}")
    st_mod = load_strategy_module(st["code"], module_name=f"us_bt_st_{strategy_id}")

    run_fn = getattr(fw_mod, "run_backtest", None)
    if not callable(run_fn):
        raise ValueError("回测框架缺少可调用的 `run_backtest` 函数")

    full_cfg = {
        "initial_cash_usd": 10000.0,
        "slippage_bps": 5.0,
        "commission_pct": 0.0,
        "benchmark": benchmark,
        "max_positions": 5,
        "hold_days": 5,
        "trading_hours": "24x7",
        "quote_asset": "USDC",
        **(config or {}),
    }

    report = run_fn(st_mod, data, full_cfg)
    if not isinstance(report, dict) or "metrics" not in report or "equity_curve" not in report:
        raise ValueError("回测框架返回格式不合法，必须包含 `metrics` 和 `equity_curve`")

    # 为每笔交易补齐币安美股代币代码
    trades = report.get("trades") or []
    enriched_trades: list[dict[str, Any]] = []
    for t in trades:
        if isinstance(t, dict):
            sym = str(t.get("symbol", "")).upper()
            tok = resolve_token_symbol(sym) if sym else {}
            enriched_trades.append(
                {
                    **t,
                    "token_symbol": t.get("token_symbol") or tok.get("token_symbol", ""),
                }
            )

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    return {
        "framework_id": framework_id,
        "framework_name": fw["name"],
        "strategy_id": strategy_id,
        "strategy_name": st["name"],
        "trading_hours": "24x7",
        "universe_count": len(data),
        "elapsed_ms": elapsed_ms,
        "metrics": report["metrics"],
        "equity_curve": report["equity_curve"],
        "trades": enriched_trades,
    }
