"""自研 Python 美股代币交易策略管理、AST 校验与执行引擎。

支持用户在「策略」栏导入自己的 Python 美股策略文件（.py），
自动做 AST 安全检查与协议校验、持久化保存、按美股代币 24×7 标的池运行选股，
并将选股信号标准化输出，供模拟盘或币安美股代币实盘直接下单。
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

from tivelo_market_us.rules import normalize_us_symbol

from app.services.fs_utils import atomic_write_text

from .tokenized_universe import get_tokenized_universe, resolve_token_symbol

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

DEFAULT_US_STRATEGY_TEMPLATE = '''"""自定义币安 24×7 美股代币选股与交易策略模板。"""

META = {
    "id": "us_momentum_breakout",
    "name": "美股代币动量突破策略",
    "version": "1.0.0",
    "description": "筛选近期强势上涨且成交活跃的币安 24×7 美股代币",
    "market": "BINANCE_US_TOKENIZED_24X7",
    "timeframe": "1d",
    "params": [
        {"key": "lookback_days", "label": "回看天数", "type": "int", "default": 10},
        {"key": "min_return_pct", "label": "区间最小涨幅(%)", "type": "float", "default": 2.0},
        {"key": "notional_usd", "label": "建议单笔(USDC)", "type": "float", "default": 200.0},
    ],
}


def generate_signals(market_data: dict, params: dict, context: dict) -> list[dict]:
    """
    参数:
      market_data: {symbol: [{"date", "open", "high", "low", "close", "volume"}, ...]}
      params: 用户在界面中调整的参数字典
      context: {"tokenized_universe": [...], "trading_hours": "24x7", "quote_asset": "USDC"}
    返回:
      标准化信号列表，支持一键转模拟盘或币安美股代币实盘下单。
    """
    lookback = max(2, int(params.get("lookback_days", 10)))
    min_ret = float(params.get("min_return_pct", 2.0))
    notional = float(params.get("notional_usd", 200.0))

    signals = []
    for symbol, bars in market_data.items():
        if not bars or len(bars) < lookback:
            continue
        window = bars[-lookback:]
        first_close = float(window[0]["close"] or 0)
        last_close = float(window[-1]["close"] or 0)
        if first_close <= 0 or last_close <= 0:
            continue
        ret_pct = (last_close - first_close) / first_close * 100.0
        if ret_pct >= min_ret:
            signals.append({
                "symbol": symbol,
                "side": "BUY",
                "score": round(ret_pct, 2),
                "price": round(last_close, 2),
                "notional_usd": notional,
                "order_type": "MARKET",
                "trading_session": "24H",
                "reason": f"近 {lookback} 日动量 +{ret_pct:.2f}% (24×7 美股代币)",
            })

    signals.sort(key=lambda x: x["score"], reverse=True)
    return signals
'''


def _strategies_dir(data_dir: Path | None = None) -> Path:
    if data_dir is None:
        from app.config import settings
        data_dir = settings.data_dir
    d = Path(data_dir) / "user_data" / "us_strategies"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _index_path(data_dir: Path | None = None) -> Path:
    return _strategies_dir(data_dir) / "index.json"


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


def validate_strategy_source(code: str) -> dict[str, Any]:
    """对导入的 Python 美股策略源码执行 AST 安全校验与协议检查。"""
    src = (code or "").strip()
    if not src:
        raise ValueError("策略代码不能为空")
    if len(src) > 200_000:
        raise ValueError("策略代码体积超过 200KB 限制")

    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        raise ValueError(f"Python 语法错误 (第 {exc.lineno} 行): {exc.msg}") from exc

    has_meta = False
    entry_fn: str | None = None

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
            if isinstance(node.func, ast.Attribute) and node.func.attr in ("system", "popen", "remove", "unlink", "rmdir"):
                raise ValueError(f"安全拦截: 不允许调用危险方法 `.{node.func.attr}()`")

    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "META":
                    has_meta = True
        elif isinstance(node, ast.FunctionDef):
            if node.name in ("generate_signals", "screen"):
                entry_fn = node.name

    if not has_meta:
        raise ValueError("策略文件必须定义顶层字典 `META = {...}`")
    if not entry_fn:
        raise ValueError("策略文件必须定义 `def generate_signals(market_data, params, context)` 或 `def screen(...)`")

    mod = load_strategy_module(src, module_name="_validate_us_strategy")
    meta = getattr(mod, "META", None)
    if not isinstance(meta, dict):
        raise ValueError("`META` 必须是一个 Python dict")

    sid = str(meta.get("id") or "").strip()
    if not _ID_RE.match(sid):
        raise ValueError("`META['id']` 须为 2-64 位字母、数字、下划线或短横线")

    name = str(meta.get("name") or sid).strip()
    params = meta.get("params") if isinstance(meta.get("params"), list) else []

    return {
        "id": sid,
        "name": name,
        "version": str(meta.get("version") or "1.0.0"),
        "description": str(meta.get("description") or ""),
        "market": str(meta.get("market") or "BINANCE_US_TOKENIZED_24X7"),
        "timeframe": str(meta.get("timeframe") or "1d"),
        "entry_fn": entry_fn,
        "params": params,
    }


def load_strategy_module(code: str, *, module_name: str = "custom_us_strategy") -> types.ModuleType:
    mod = types.ModuleType(module_name)
    exec(compile(code, f"<{module_name}>", "exec"), mod.__dict__)  # noqa: S102
    return mod


def list_us_strategies(data_dir: Path | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        idx = _load_index(data_dir)
        items = sorted(idx.values(), key=lambda x: x.get("updated_at", ""), reverse=True)
        return items


def get_us_strategy(strategy_id: str, data_dir: Path | None = None) -> dict[str, Any] | None:
    with _LOCK:
        idx = _load_index(data_dir)
        meta = idx.get(strategy_id)
        if not meta:
            return None
        code_path = _strategies_dir(data_dir) / f"{strategy_id}.py"
        code = code_path.read_text(encoding="utf-8") if code_path.exists() else ""
        return {**meta, "code": code}


def import_us_strategy(
    code: str,
    *,
    filename: str | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    meta = validate_strategy_source(code)
    sid = meta["id"]
    now_iso = datetime.now(timezone.utc).isoformat()
    with _LOCK:
        idx = _load_index(data_dir)
        created_at = idx.get(sid, {}).get("created_at") or now_iso
        record = {
            **meta,
            "filename": filename or f"{sid}.py",
            "created_at": created_at,
            "updated_at": now_iso,
        }
        code_path = _strategies_dir(data_dir) / f"{sid}.py"
        atomic_write_text(code_path, code)
        idx[sid] = record
        _save_index(idx, data_dir)
        return record


def delete_us_strategy(strategy_id: str, data_dir: Path | None = None) -> bool:
    with _LOCK:
        idx = _load_index(data_dir)
        if strategy_id not in idx:
            return False
        idx.pop(strategy_id, None)
        _save_index(idx, data_dir)
        code_path = _strategies_dir(data_dir) / f"{strategy_id}.py"
        if code_path.exists():
            code_path.unlink()
        return True


def fetch_us_ohlcv_bundle(
    symbols: list[str],
    *,
    days: int = 60,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """批量拉取美股前复权历史日 K 数据（支持自定义起止日期与多年回测，不截断 1y）。"""
    from datetime import timedelta
    import yfinance as yf

    clean_syms = [normalize_us_symbol(s) for s in symbols if s and s.strip()]
    if not clean_syms:
        return {}

    yf_map = {s.replace(".", "-"): s for s in clean_syms}
    dl_kwargs: dict[str, Any] = {
        "tickers": list(yf_map.keys()),
        "interval": "1d",
        "group_by": "ticker",
        "auto_adjust": True,
        "progress": False,
        "threads": True,
    }
    if start_date or end_date:
        if start_date:
            dl_kwargs["start"] = start_date
        else:
            end_dt = datetime.strptime(end_date, "%Y-%m-%d") if end_date else datetime.now(timezone.utc)
            dl_kwargs["start"] = (end_dt - timedelta(days=max(days, 60) + 20)).strftime("%Y-%m-%d")
        if end_date:
            # yfinance end is exclusive; include end_date bar
            dl_kwargs["end"] = (datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    else:
        start_dt = datetime.now(timezone.utc) - timedelta(days=max(int(days), 30) + 20)
        dl_kwargs["start"] = start_dt.strftime("%Y-%m-%d")

    bundle: dict[str, list[dict[str, Any]]] = {}
    try:
        df = yf.download(**dl_kwargs)
    except Exception as exc:  # noqa: BLE001
        logger.warning("yfinance batch download failed: %s", exc)
        return {}

    if df is None or df.empty:
        return {}

    multi = hasattr(df.columns, "levels") and len(df.columns.levels) > 1
    for yf_sym, orig_sym in yf_map.items():
        try:
            sub = df[yf_sym] if multi else df
            if sub is None or sub.empty:
                continue
            sub = sub.dropna(subset=["Close"])
            bars: list[dict[str, Any]] = []
            sub_slice = sub if (start_date or end_date) else sub.tail(days)
            for ts, row in sub_slice.iterrows():
                bars.append(
                    {
                        "date": str(ts.date()) if hasattr(ts, "date") else str(ts)[:10],
                        "open": round(float(row["Open"]), 4),
                        "high": round(float(row["High"]), 4),
                        "low": round(float(row["Low"]), 4),
                        "close": round(float(row["Close"]), 4),
                        "volume": float(row.get("Volume", 0) or 0),
                    }
                )
            if bars:
                bundle[orig_sym] = bars
        except Exception:  # noqa: BLE001
            continue
    return bundle


def run_us_strategy(
    strategy_id: str,
    *,
    params: dict[str, Any] | None = None,
    symbols: list[str] | None = None,
    days: int = 60,
    market_data: dict[str, list[dict[str, Any]]] | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """运行已导入的 Python 美股策略，返回带币安美股代币映射的标准信号。"""
    t0 = time.perf_counter()
    rec = get_us_strategy(strategy_id, data_dir=data_dir)
    if not rec:
        raise ValueError(f"未找到美股策略: {strategy_id}")

    uni = get_tokenized_universe(only_tradable=True)
    uni_items = uni["items"]
    target_symbols = (
        [normalize_us_symbol(s) for s in symbols if s.strip()]
        if symbols
        else [item["symbol"] for item in uni_items[:25]]
    )

    data = market_data if market_data is not None else fetch_us_ohlcv_bundle(target_symbols, days=days)

    # 合并默认参数与调用覆盖参数
    merged_params: dict[str, Any] = {}
    for pdef in rec.get("params") or []:
        if isinstance(pdef, dict) and pdef.get("key"):
            merged_params[pdef["key"]] = pdef.get("default")
    if params:
        merged_params.update(params)

    mod = load_strategy_module(rec["code"], module_name=f"us_strategy_{strategy_id}")
    fn = getattr(mod, rec.get("entry_fn") or "generate_signals", None)
    if not callable(fn):
        raise ValueError("策略入口函数不可调用")

    context = {
        "tokenized_universe": uni_items,
        "trading_hours": "24x7",
        "quote_asset": "USDC",
        "now_utc": datetime.now(timezone.utc).isoformat(),
    }

    raw_signals = fn(data, merged_params, context)
    if not isinstance(raw_signals, list):
        raise ValueError("策略返回值必须是 list[dict]")

    normalized: list[dict[str, Any]] = []
    for sig in raw_signals:
        if not isinstance(sig, dict):
            continue
        sym = normalize_us_symbol(str(sig.get("symbol", "")))
        if not sym:
            continue
        tok = resolve_token_symbol(sym)
        bars = data.get(sym) or []
        last_close = bars[-1]["close"] if bars else None
        normalized.append(
            {
                "symbol": tok["symbol"],
                "token_symbol": tok["token_symbol"],
                "name": tok.get("name", sym),
                "side": str(sig.get("side", "BUY")).upper(),
                "score": float(sig["score"]) if sig.get("score") is not None else None,
                "price": float(sig["price"]) if sig.get("price") is not None else last_close,
                "notional_usd": float(sig.get("notional_usd") or 200.0),
                "quantity": float(sig["quantity"]) if sig.get("quantity") is not None else None,
                "order_type": str(sig.get("order_type", "MARKET")).upper(),
                "trading_session": str(sig.get("trading_session", "24H")).upper(),
                "trading_hours": "24x7",
                "reason": str(sig.get("reason", "")),
            }
        )

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    return {
        "strategy_id": strategy_id,
        "strategy_name": rec["name"],
        "trading_hours": "24x7",
        "universe_count": len(data),
        "signal_count": len(normalized),
        "elapsed_ms": elapsed_ms,
        "params": merged_params,
        "signals": normalized,
    }
