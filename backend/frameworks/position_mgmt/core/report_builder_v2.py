"""
report_builder_v2.py — 加密多空仓位管理回测报告 (ECharts 单文件 v2) 适配层

借鉴 select-stock-pro core/report_builder_v2.py，重写数据适配为本框架数据：
  account_df 列: candle_begin_time, 净值, 涨跌幅, leverage_ratio, fee, equity,
                 turnover, BTC资金曲线, ETH资金曲线, + 子策略子曲线列；
                 净值dd2here 若存在用于回撤，否则从净值重算(本框架通常不带此列)。
  持仓矩阵: df_spot_ratio.pkl / df_swap_ratio.pkl
           (index=candle_begin_time, columns=symbol, 值=带符号目标资金占比)
模板 report_template_v2.html 维持同一套 schema(schema_version "1.1")。
通用 helper(compute_kpis/build_monthly_returns/build_report_html/echarts 加载/_to_json_safe)
与源框架等价；股票专属逻辑(基准/持仓/风险对标)改写为加密版本。
"""
from __future__ import annotations

import base64
import json
from functools import lru_cache
from pathlib import Path
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

# 基准：BTC / ETH（account_df 里已算好的累计净值列）
_BENCH_NAME_MAP = {"btc": "BTC", "eth": "ETH"}
_BENCH_COL_MAP = {"btc": "BTC资金曲线", "eth": "ETH资金曲线"}
# 调仓时间轴只保留最近 N 次调仓事件，避免高频轮动事件爆量；超出则取最近 N 次。
# 取 2000 可覆盖约 5 年日频轮动，常规策略不会被截断。
_MAX_REBALANCE_EVENTS = 2000


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------
def to_report_dict(*, conf, account_df, rtn, year_return=None,
                   data_dict=None, title_prefix="",
                   strategy_name=None, cfg_strategy_config=None, cfg_strategy_pool=None,
                   capital_flow_markers=None):
    eq = account_df.reset_index(drop=True).copy()
    eq["交易日期"] = pd.to_datetime(eq["candle_begin_time"])

    is_hourly = bool((eq["交易日期"].dt.hour != 0).any() or (eq["交易日期"].dt.minute != 0).any())
    bars_per_day = 24 if is_hourly else 1

    date_fmt = "%Y-%m-%d %H:%M" if is_hourly else "%Y-%m-%d"
    dates_iso = eq["交易日期"].dt.strftime(date_fmt).tolist()
    n = len(eq)
    calendar_days = (eq["交易日期"].iloc[-1] - eq["交易日期"].iloc[0]).total_seconds() / 86400
    if calendar_days > 0 and n > 1:
        bars_per_year = n * 365 / calendar_days
    else:
        bars_per_year = 365 * bars_per_day

    # ---- 净值 / 收益 / 回撤 ----
    strat_eq = eq["净值"].to_numpy(dtype=float)
    if "涨跌幅" in eq.columns:
        daily_ret = eq["涨跌幅"].fillna(0.0).to_numpy(dtype=float)
    else:
        daily_ret = np.concatenate([[0.0], strat_eq[1:] / strat_eq[:-1] - 1])
    if "净值dd2here" in eq.columns:
        drawdown = eq["净值dd2here"].fillna(0.0).to_numpy(dtype=float)
    else:
        drawdown = (strat_eq / np.maximum.accumulate(strat_eq)) - 1.0

    # ---- 仓位 / 空仓（近似：leverage_ratio=(多+空)/equity）----
    leverage = eq["leverage_ratio"].fillna(0.0).to_numpy(dtype=float) if "leverage_ratio" in eq.columns else np.zeros(n)
    cash_ratio = 1.0 - leverage

    # ---- 基准：BTC / ETH ----
    benchmarks = {}
    for code, col in _BENCH_COL_MAP.items():
        if col in eq.columns:
            benchmarks[code] = {
                "name": _BENCH_NAME_MAP[code],
                "equity": eq[col].astype(float).ffill().tolist(),
            }

    # ---- 手续费 / 总资产 / 换手率 ----
    commission_total = float(eq["fee"].sum()) if "fee" in eq.columns else 0.0
    commission_series = eq["fee"].astype(float).tolist() if "fee" in eq.columns else [0.0] * n
    asset_series = eq["equity"].astype(float).tolist() if "equity" in eq.columns else None
    # 换手率：本框架 turnover 是每根 bar 的绝对成交额(USDT)，需除以账户权益换算成比率，
    # 否则 compute_kpis 的"年化换手"会把成交额直接累加成天文数字。
    if "turnover" in eq.columns and "equity" in eq.columns:
        _eq_safe = eq["equity"].replace(0, np.nan)
        daily_turnover = (eq["turnover"] / _eq_safe).fillna(0.0).astype(float).tolist()
    elif "turnover" in eq.columns:
        daily_turnover = eq["turnover"].fillna(0.0).astype(float).tolist()
    else:
        daily_turnover = [0.0] * n

    # ---- 多空仓位 / 敞口 / 选币数量 / 单币最大持仓（与 figure.py 子图同口径）----
    def _col_num(name):
        return eq[name].fillna(0.0).astype(float).tolist() if name in eq.columns else None

    def _col_str(name):
        return eq[name].astype(str).tolist() if name in eq.columns else None

    timeseries = {
        "dates": dates_iso,
        "equity": [float(x) for x in strat_eq],
        "drawdown": [float(x) for x in drawdown],
        "daily_return": [float(x) for x in daily_ret],
        "leverage": [float(x) for x in leverage],
        "cash_ratio": [float(x) for x in cash_ratio],
        "commission": commission_series,
        "benchmarks": benchmarks,
        "turnover": daily_turnover,
    }
    if asset_series is not None:
        timeseries["total_asset"] = asset_series
    # 加减仓事件标记：[{i: dateIndex, kind: 'add'|'reduce'}]，模板在净值曲线上画 +/× 图标
    timeseries["capital_flow_markers"] = list(capital_flow_markers) if capital_flow_markers else []
    # 仅在对应列存在时注入（合成/精简 account_df 会自动跳过）
    for _key, _src in (
        ("pos_long", "long_pos_ratio"), ("pos_short", "short_pos_ratio"),
        ("pos_empty", "empty_ratio"), ("exposure", "exposure"),
        ("long_num", "symbol_long_num"), ("short_num", "symbol_short_num"),
        ("long_max", "long_max_ratio"), ("short_max", "short_max_ratio_abs"),
    ):
        _v = _col_num(_src)
        if _v is not None:
            timeseries[_key] = _v
    for _key, _src in (("top3_long", "top3_long"), ("top3_short", "top3_short")):
        _v = _col_str(_src)
        if _v is not None:
            timeseries[_key] = _v

    # ---- KPIs ----
    kpis = compute_kpis(strat_eq, daily_ret, drawdown, daily_turnover, commission_total,
                        eq["交易日期"], bars_per_year=bars_per_year, bars_per_day=bars_per_day)

    # ---- 月度收益矩阵 ----
    monthly = build_monthly_returns(eq, daily_ret, benchmarks)

    # ---- 子策略（offset 子曲线）----
    sub_strategies = {}
    reserved = {"净值", "BTC资金曲线", "ETH资金曲线"}
    n_years = max((eq["交易日期"].iloc[-1] - eq["交易日期"].iloc[0]).days / 365.25, 0.001)
    if data_dict:
        for label, col in data_dict.items():
            if col in reserved or col not in eq.columns:
                continue
            arr = pd.Series(eq[col]).astype(float).ffill().to_numpy()
            if len(arr) == 0 or np.all(np.isnan(arr)):
                continue
            sub_dd = (arr / np.maximum.accumulate(arr)) - 1.0
            sub_rets = np.concatenate([[0.0], arr[1:] / arr[:-1] - 1])
            sub_rets_clean = sub_rets[1:][~np.isnan(sub_rets[1:])]
            sharpe = float(sub_rets_clean.mean() / sub_rets_clean.std() * np.sqrt(bars_per_year)) \
                if len(sub_rets_clean) > 1 and sub_rets_clean.std() > 0 else 0.0
            sub_strategies[label] = {
                "equity": [float(x) for x in arr],
                "kpis": {
                    "annual_return": float(arr[-1] ** (1 / n_years) - 1) if arr[-1] > 0 else 0.0,
                    "max_drawdown": float(np.nanmin(sub_dd)),
                    "sharpe": sharpe,
                },
            }

    # ---- 风险指标（alpha/beta/IR 对标 BTC）----
    risk_metrics = build_risk_metrics(daily_ret, kpis, benchmarks, eq, bars_per_year=bars_per_year)

    # ---- 持仓 / 调仓 ----
    holdings = build_holdings(conf, dates_iso=dates_iso)

    # ---- meta ----
    meta = {
        "run_id": f"run_{datetime.now():%Y%m%d_%H%M%S}",
        "strategy_name": (title_prefix or "") + (strategy_name or str(conf.get_fullname())),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "backtest_range": [dates_iso[0], dates_iso[-1]],
        "initial_capital": float(getattr(conf, "initial_usdt", 10000)),
        "benchmark_codes": list(benchmarks.keys()),
        "title_prefix": title_prefix,
        "is_hourly": is_hourly,
        "bars_per_year": bars_per_year,
        "bars_per_day": bars_per_day,
    }

    yr_dict = None
    if year_return is not None and not (isinstance(year_return, pd.DataFrame) and year_return.empty):
        try:
            yr_dict = year_return.to_dict()
        except Exception:
            yr_dict = None

    rtn_dict = None
    if rtn is not None and not rtn.empty:
        try:
            rtn_dict = {
                "rows": rtn.reset_index().rename(columns={rtn.index.name or "index": "项目"}).to_dict(orient="records"),
            }
        except Exception:
            rtn_dict = None

    return {
        "schema_version": "1.1",
        "meta": meta,
        "kpis": kpis,
        "timeseries": timeseries,
        "sub_strategies": sub_strategies if sub_strategies else None,
        "monthly_returns": monthly,
        "holdings": holdings,
        "daily_signal_view": None,
        "strategy_config": cfg_strategy_config if cfg_strategy_config is not None else list(getattr(conf, "strategy_list_raw", []) or []),
        "strategy_pool": cfg_strategy_pool,
        "risk_metrics": risk_metrics,
        "raw": {"rtn": rtn_dict, "year_return": yr_dict, "latest_select_results": []},
    }


# ---------------------------------------------------------------------------
# Helpers（与源框架等价）
# ---------------------------------------------------------------------------
def compute_kpis(strat_eq, daily_ret, drawdown, daily_turnover, commission_total, dates,
                 bars_per_year: float = 252, bars_per_day: int = 1) -> dict:
    n = len(strat_eq)
    n_years = max((dates.iloc[-1] - dates.iloc[0]).days / 365.25, 0.001)

    total_ret = float(strat_eq[-1] / strat_eq[0] - 1)
    ann_ret = float((strat_eq[-1] / strat_eq[0]) ** (1 / n_years) - 1) if strat_eq[0] > 0 else 0.0
    max_dd = float(np.nanmin(drawdown))
    peak_val = float(strat_eq[0])
    peak_idx = 0
    max_dd_start = dates.iloc[0]
    max_dd_end = dates.iloc[0]
    for i, val in enumerate(strat_eq):
        if val > peak_val:
            peak_val = float(val)
            peak_idx = i
        dd = float(val) / peak_val - 1.0 if peak_val > 0 else 0.0
        if dd < max_dd:
            max_dd = dd
            max_dd_start = dates.iloc[peak_idx]
            max_dd_end = dates.iloc[i]

    rets = np.asarray(daily_ret, dtype=float)
    rets = rets[~np.isnan(rets)]
    sharpe = float(rets.mean() / rets.std() * np.sqrt(bars_per_year)) if rets.std() > 0 else 0.0
    downside = rets[rets < 0]
    sortino = float(rets.mean() / downside.std() * np.sqrt(bars_per_year)) if len(downside) and downside.std() > 0 else 0.0

    win_rate = float((rets > 0).mean()) if len(rets) else 0.0
    avg_win = float(rets[rets > 0].mean()) if (rets > 0).any() else 0.0
    avg_loss = float(-rets[rets < 0].mean()) if (rets < 0).any() else 0.0
    pl_ratio = avg_win / avg_loss if avg_loss > 0 else 0.0

    max_run = cur = 0
    for v in drawdown:
        cur = cur + 1 if v < 0 else 0
        if cur > max_run:
            max_run = cur
    max_dd_duration_days = max_run // bars_per_day

    annual_turnover = float(sum(daily_turnover) / n_years) if daily_turnover else 0.0

    return {
        "total_return": total_ret,
        "annual_return": ann_ret,
        "max_drawdown": max_dd,
        "max_drawdown_duration_days": int(max_dd_duration_days),
        "max_drawdown_start_date": str(max_dd_start),
        "max_drawdown_end_date": str(max_dd_end),
        "sharpe": sharpe,
        "sortino": sortino,
        "calmar": float(ann_ret / abs(max_dd)) if max_dd < 0 else 0.0,
        "win_rate": win_rate,
        "profit_loss_ratio": pl_ratio,
        "annual_turnover": annual_turnover,
        "total_commission": float(commission_total),
        "trading_days": int(n // bars_per_day),
    }


def build_monthly_returns(eq: pd.DataFrame, daily_ret, benchmarks) -> dict:
    df = pd.DataFrame({"date": eq["交易日期"], "ret": daily_ret})
    df["year"] = df["date"].dt.year
    df["month"] = df["date"].dt.month

    monthly = (
        df.groupby(["year", "month"])["ret"]
        .apply(lambda x: (1 + x).prod() - 1)
        .unstack()
    )
    years = sorted(monthly.index.tolist())
    matrix = []
    for y in years:
        row = []
        for m in range(1, 13):
            v = monthly.loc[y].get(m)
            row.append(None if pd.isna(v) else float(v))
        matrix.append(row)

    yearly_total = [float((1 + df.loc[df["year"] == y, "ret"]).prod() - 1) for y in years]

    yearly_benchmark = {}
    for code, info in benchmarks.items():
        bench_eq = np.asarray(info["equity"], dtype=float)
        bench_ret = np.concatenate([[0.0], bench_eq[1:] / bench_eq[:-1] - 1])
        df["b"] = bench_ret
        yearly_benchmark[code] = [float((1 + df.loc[df["year"] == y, "b"]).prod() - 1) for y in years]
        df.drop(columns="b", inplace=True)

    return {
        "years": [int(y) for y in years],
        "matrix": matrix,
        "yearly_total": yearly_total,
        "yearly_benchmark": yearly_benchmark or None,
    }


def build_risk_metrics(daily_ret, kpis, benchmarks, eq, bars_per_year: float = 252) -> list:
    rets = np.asarray(daily_ret, dtype=float)
    rets = rets[~np.isnan(rets)]
    ann_vol = float(rets.std() * np.sqrt(bars_per_year)) if len(rets) else 0.0
    downside_vol = float(rets[rets < 0].std() * np.sqrt(bars_per_year)) if (rets < 0).any() else 0.0

    items = [
        {"label": "年化波动率", "value": ann_vol, "format": "percent"},
        {"label": "年化下行波动", "value": downside_vol, "format": "percent"},
        {"label": "夏普比率", "value": kpis["sharpe"], "format": "ratio"},
        {"label": "索提诺比率", "value": kpis["sortino"], "format": "ratio"},
        {"label": "卡玛比率", "value": kpis["calmar"], "format": "ratio"},
        {"label": "周期胜率", "value": kpis["win_rate"], "format": "percent"},
        {"label": "盈亏比", "value": kpis["profit_loss_ratio"], "format": "ratio"},
        {"label": "最大回撤持续", "value": kpis["max_drawdown_duration_days"], "format": "days"},
        {"label": "年化换手", "value": kpis["annual_turnover"], "format": "number"},
    ]

    # alpha / beta / IR vs BTC（若存在）
    if "btc" in benchmarks:
        bench_eq = np.asarray(benchmarks["btc"]["equity"], dtype=float)
        bench_ret = np.concatenate([[0.0], bench_eq[1:] / bench_eq[:-1] - 1])
        if len(bench_ret) == len(rets) + 1:
            bench_ret = bench_ret[-len(rets):]
        if len(bench_ret) == len(rets) and rets.std() > 0:
            beta = float(np.cov(rets, bench_ret)[0, 1]) / float(np.var(bench_ret)) if np.var(bench_ret) > 0 else 0.0
            excess = rets - bench_ret
            ir = float(excess.mean() / excess.std() * np.sqrt(bars_per_year)) if excess.std() > 0 else 0.0
            n_years = max((eq["交易日期"].iloc[-1] - eq["交易日期"].iloc[0]).days / 365.25, 0.001)
            bench_ann = float((bench_eq[-1] / bench_eq[0]) ** (1 / n_years) - 1) if bench_eq[0] > 0 else 0.0
            items.extend([
                {"label": "Beta(vs BTC)", "value": float(beta), "format": "number"},
                {"label": "信息比率", "value": ir, "format": "ratio"},
                {"label": "年化超额", "value": kpis["annual_return"] - bench_ann, "format": "percent"},
            ])
    return items


def build_holdings(conf, dates_iso) -> dict:
    """从 df_spot_ratio.pkl / df_swap_ratio.pkl 重建持仓快照、年度高频币、调仓事件。"""
    last_date = dates_iso[-1] if dates_iso else ""
    empty = {
        "latest_snapshot": {"date": last_date, "positions": []},
        "top_stocks_by_year": [],
        "rebalance_events": [],
    }
    try:
        folder = Path(conf.get_result_folder())
    except Exception:
        return empty

    frames = []
    for market, fname in (("现货", "df_spot_ratio.pkl"), ("合约", "df_swap_ratio.pkl")):
        p = folder / fname
        if p.exists():
            df = pd.read_pickle(p)
            if isinstance(df, pd.DataFrame) and not df.empty:
                df = df.copy()
                df.columns = [f"{market}|{c}" for c in df.columns]
                frames.append(df)
    if not frames:
        return empty

    combined = pd.concat(frames, axis=1).sort_index().fillna(0.0)
    idx = pd.to_datetime(combined.index)
    cols = list(combined.columns)

    def _label(col):
        market, sym = col.split("|", 1)
        return market, sym

    # ---- 最新持仓快照（取最近一根"有持仓"的 bar；末根可能是空仓/结算根）----
    nonzero_any = (combined.abs() > 1e-9).any(axis=1).to_numpy()
    snap_pos = int(np.where(nonzero_any)[0][-1]) if nonzero_any.any() else len(combined) - 1
    snap_date = pd.Timestamp(combined.index[snap_pos]).strftime("%Y-%m-%d %H:%M")
    snap_row = combined.iloc[snap_pos]
    positions = []
    for col, val in snap_row.items():
        v = float(val)
        if abs(v) < 1e-9:
            continue
        market, sym = _label(col)
        side = "多" if v > 0 else "空"
        positions.append({
            "code": sym,
            "name": f"{market}{side}",
            "weight": abs(v) * 100.0,
            "entry_date": snap_date,
            "unrealized_pnl": 0.0,
        })
    positions.sort(key=lambda x: -x["weight"])
    latest = {"date": snap_date, "positions": positions}

    # ---- 年度高频币种 ----
    held = (combined.abs() > 1e-9)
    held_year = held.groupby(idx.year).sum()
    top_by_year = []
    for y in held_year.index:
        counts = held_year.loc[y]
        counts = counts[counts > 0].sort_values(ascending=False).head(10)
        stocks = []
        for col, cnt in counts.items():
            market, sym = _label(col)
            stocks.append({"code": sym, "name": market, "hold_days": int(cnt), "contribution": 0.0})
        top_by_year.append({"year": int(y), "stocks": stocks})

    # ---- 调仓事件（目标权重行发生任何变化的 bar，含"同币换权重"）----
    # 目标权重在两次调仓之间是分段常数，故"行变化"恰好对应每次真实调仓，
    # 既能捕获增减仓(集合变化)，也能捕获仅权重调整(集合不变)。
    mask = held.to_numpy()
    signed_arr = combined.to_numpy()
    abs_arr = combined.abs().to_numpy()
    events = []
    prev_mask = np.zeros(len(cols), dtype=bool)
    prev_signed = np.zeros(len(cols), dtype=float)
    prev_abs = np.zeros(len(cols), dtype=float)
    for i in range(len(combined)):
        cur_mask = mask[i]
        cur_signed = signed_arr[i]
        cur_abs = abs_arr[i]
        if not np.array_equal(cur_signed, prev_signed):
            added_idx = np.where(cur_mask & ~prev_mask)[0]
            removed_idx = np.where(~cur_mask & prev_mask)[0]
            turnover = float(np.abs(cur_abs - prev_abs).sum()) / 2.0
            # 事件日期取持仓矩阵自身的时间戳，避免与 account_df 派生的 dates 数组做跨数组定位
            d_iso = pd.Timestamp(combined.index[i]).strftime("%Y-%m-%d")
            events.append({
                "date": d_iso,
                "type": "计划",
                "strategy": "",
                "period": "",
                "offset": "",
                "rebalance_time": "",
                "group_key": "",
                "added": [_label(cols[j])[1] for j in added_idx],
                "removed": [_label(cols[j])[1] for j in removed_idx],
                "turnover": turnover,
            })
        prev_mask = cur_mask
        prev_signed = cur_signed
        prev_abs = cur_abs

    if len(events) > _MAX_REBALANCE_EVENTS:
        events = events[-_MAX_REBALANCE_EVENTS:]

    return {
        "latest_snapshot": latest,
        "top_stocks_by_year": top_by_year,
        "rebalance_events": events,
    }


# ---------------------------------------------------------------------------
# 注入 HTML 模板（与源框架等价）
# ---------------------------------------------------------------------------
def build_report_html(*, template_path, out_path, report=None, write_json=True, **kwargs):
    tpl = Path(template_path).read_text(encoding="utf-8")
    if report is None:
        report = to_report_dict(**kwargs)
    report = _to_json_safe(report)

    payload = json.dumps(report, ensure_ascii=False, separators=(",", ":"), default=str)
    payload = payload.replace("</", "<\\/")

    vendor_dir = Path(template_path).parent / "vendor"
    out = tpl.replace("__ECHARTS_INLINE__", _load_echarts(vendor_dir))
    out = out.replace("__FAVICON_DATA_URI__", _load_favicon_data_uri(vendor_dir))
    out = out.replace("__REPORT_JSON__", payload)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(out, encoding="utf-8")
    if write_json:
        out_path.with_suffix(".json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
    return out_path


_ECHARTS_VERSION = "5.5.0"
_ECHARTS_CDN_URLS = (
    f"https://cdn.bootcdn.net/ajax/libs/echarts/{_ECHARTS_VERSION}/echarts.min.js",
    f"https://cdn.staticfile.net/echarts/{_ECHARTS_VERSION}/echarts.min.js",
    f"https://npm.elemecdn.com/echarts@{_ECHARTS_VERSION}/dist/echarts.min.js",
    f"https://cdn.jsdelivr.net/npm/echarts@{_ECHARTS_VERSION}/dist/echarts.min.js",
    f"https://cdnjs.cloudflare.com/ajax/libs/echarts/{_ECHARTS_VERSION}/echarts.min.js",
    f"https://unpkg.com/echarts@{_ECHARTS_VERSION}/dist/echarts.min.js",
)


def _ensure_echarts(vendor_dir: Path) -> Path:
    path = Path(vendor_dir) / "echarts.min.js"
    if path.exists() and path.stat().st_size > 100_000:
        return path

    import urllib.request
    import urllib.error

    Path(vendor_dir).mkdir(parents=True, exist_ok=True)
    last_err = None
    for url in _ECHARTS_CDN_URLS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "position-mgmt"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = resp.read()
            if len(data) < 100_000:
                raise IOError(f"下载内容异常（仅 {len(data)} 字节）")
            tmp = path.with_suffix(".min.js.part")
            tmp.write_bytes(data)
            tmp.replace(path)
            return path
        except (urllib.error.URLError, IOError, TimeoutError) as e:
            last_err = e
            continue

    raise RuntimeError(
        "无法获取 ECharts，v2 报告无法生成。请手动下载 echarts.min.js 放到 "
        f"{path}，或在 config.py 设 report_version='v1'。最后错误: {last_err}"
    )


@lru_cache(maxsize=4)
def _load_echarts(vendor_dir: Path) -> str:
    path = _ensure_echarts(vendor_dir)
    return path.read_text(encoding="utf-8").replace("</", "<\\/")


@lru_cache(maxsize=4)
def _load_favicon_data_uri(vendor_dir: Path) -> str:
    path = Path(vendor_dir) / "quantclass.ico"
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/x-icon;base64,{b64}"


def _to_json_safe(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {str(_to_json_safe(k)): _to_json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_to_json_safe(v) for v in obj]
    if isinstance(obj, (pd.Timestamp, datetime)):
        return str(obj)
    if isinstance(obj, (pd.Timedelta,)):
        return str(obj)
    if isinstance(obj, (np.integer, np.int64, np.int32)):
        return int(obj)
    if isinstance(obj, (np.floating, np.float64, np.float32)):
        v = float(obj)
        return v if np.isfinite(v) else None
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if obj is pd.NaT:
        return None
    if isinstance(obj, float) and not np.isfinite(obj):
        return None
    return obj
#󠀂󠁥󠀸󠁢󠀵󠁢󠀵󠁥󠀵󠁡󠀰󠀸󠀳󠀲󠀸󠀴󠁢󠀷󠀵󠀶󠁥󠀲󠀹󠁥󠁦󠁢󠁣󠀸󠁡󠁥󠀹󠀹󠀷󠁡󠁥󠁥󠀹󠁡󠀲󠀹󠀸󠁥󠀷󠀹󠁡󠁡󠁥󠁥󠀸󠀸󠀲󠁡󠀴󠁥󠀸󠀸󠀷󠁡󠁡󠁥󠀶󠀸󠀴󠀸󠀸󠁥󠀷󠀹󠀶󠀹󠀷󠁥󠀵󠀸󠀵󠁢󠁢󠁥󠀵󠁢󠀸󠀸󠀸󠀲󠀰󠀳󠀳󠀳󠀰󠀳󠀳󠀳󠀳󠀳󠀲󠁿
