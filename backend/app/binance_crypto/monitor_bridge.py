"""Bridge from Binance Crypto Multi-Factor Engine to Workbench Monitor Center (alerts.jsonl + SSE).

Emits structured AlertEvent entries (`source="crypto"`) whenever:
- A scheduled crypto strategy rebalances positions or encounters an execution error
- K-line continuity audit detects missing bars or stale symbols (`warn` / `degraded`)
- BTC Market Regime enters `volatile` extreme volatility (0.5x leverage hint)
- A paper sub-account has a preset or ledger strategy mismatch
- External data feeds are degraded
"""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import settings
from app.services import alert_store

logger = logging.getLogger(__name__)

_DEDUP_LOCK = threading.Lock()
_LAST_EMIT_TS: Dict[str, float] = {}


def _resolve_data_dir(data_dir: Optional[Path] = None) -> Path:
    return Path(data_dir) if data_dir is not None else settings.data_dir


def emit_crypto_monitor_alert(
    event_type: str,
    message: str,
    *,
    symbol: str = "BTC-USDT",
    name: Optional[str] = None,
    severity: str = "info",
    strategy_id: Optional[str] = None,
    signals: Optional[List[str]] = None,
    rule_name: Optional[str] = None,
    dedup_key: Optional[str] = None,
    cooldown_sec: float = 0.0,
    data_dir: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    """Append one crypto alert to Monitor Center (`alerts.jsonl`) and broadcast via SSE."""
    now = time.time()
    if dedup_key and cooldown_sec > 0:
        with _DEDUP_LOCK:
            last = _LAST_EMIT_TS.get(dedup_key, 0.0)
            if now - last < cooldown_sec:
                return None
            _LAST_EMIT_TS[dedup_key] = now

    ev: Dict[str, Any] = {
        "ts": int(now * 1000),
        "rule_id": f"crypto:{event_type}",
        "rule_name": rule_name or "加密策略引擎",
        "source": "crypto",
        "type": event_type,
        "symbol": symbol,
        "name": name or symbol,
        "message": message,
        "severity": severity,
        "strategy_id": strategy_id,
        "signals": list(signals or []),
    }
    try:
        alert_store.append(_resolve_data_dir(data_dir), ev)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to append crypto alert to monitor center: %s", exc)
        return None
    return ev


def emit_crypto_rebalance_events(
    *,
    account_id: str,
    preset_id: str,
    mode: str,
    selected_symbols: List[str],
    orders_count: int,
    signal_audit: Optional[Dict[str, Any]] = None,
    error: Optional[str] = None,
    data_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Emit Monitor Center events after a crypto scheduler tick."""
    emitted: List[Dict[str, Any]] = []
    mode_cn = "实盘" if mode == "live" else "模拟盘"

    if error:
        ev = emit_crypto_monitor_alert(
            "crypto_rebalance_error",
            f"[{account_id}] {preset_id} ({mode_cn}) 定时调仓异常：{str(error)[:180]}",
            symbol="BTC-USDT",
            name=preset_id,
            severity="critical",
            strategy_id=preset_id,
            signals=[f"account:{account_id}", f"mode:{mode}"],
            rule_name="加密定时调仓异常",
            data_dir=data_dir,
        )
        if ev:
            emitted.append(ev)
        return emitted

    if orders_count > 0:
        preview = "、".join(selected_symbols[:5]) + ("…" if len(selected_symbols) > 5 else "")
        lead_sym = selected_symbols[0] if selected_symbols else "BTC-USDT"
        ev = emit_crypto_monitor_alert(
            "crypto_rebalance",
            f"[{account_id}] {preset_id} ({mode_cn}) 完成调仓：执行 {orders_count} 笔，目标币种 {len(selected_symbols)} 个（{preview or '空仓'}）",
            symbol=lead_sym,
            name=preset_id,
            severity="info",
            strategy_id=preset_id,
            signals=[f"orders:{orders_count}", f"selected:{len(selected_symbols)}"],
            rule_name="加密定时调仓成交",
            data_dir=data_dir,
        )
        if ev:
            emitted.append(ev)

    kline = (signal_audit or {}).get("kline_continuity") or {}
    k_status = str(kline.get("status") or "ok")
    if k_status in ("warn", "degraded"):
        ev = emit_crypto_monitor_alert(
            "crypto_kline_gap",
            (
                f"[{account_id}] K 线连续性体检 {k_status.upper()}："
                f"完整率 {kline.get('clean_ratio_pct', 0)}% · "
                f"缺口 {kline.get('gapped_count', 0)} 币（缺 {kline.get('total_missing_bars', 0)} 根）· "
                f"滞后 {kline.get('stale_count', 0)} 币"
            ),
            symbol="BTC-USDT",
            name=preset_id,
            severity="warn" if k_status == "warn" else "critical",
            strategy_id=preset_id,
            signals=[f"kline:{k_status}"],
            rule_name="K 线连续性体检",
            dedup_key=f"kline:{account_id}:{k_status}",
            cooldown_sec=1800.0,
            data_dir=data_dir,
        )
        if ev:
            emitted.append(ev)

    return emitted


def check_and_emit_crypto_system_alerts(
    *,
    regime: Optional[Dict[str, Any]] = None,
    feed_health: Optional[Dict[str, Any]] = None,
    accounts: Optional[List[Dict[str, Any]]] = None,
    cooldown_sec: float = 1800.0,
    data_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Scan BTC regime, data feed health, and paper account consistency and emit deduplicated alerts."""
    emitted: List[Dict[str, Any]] = []

    if regime and regime.get("state") == "volatile":
        ev = emit_crypto_monitor_alert(
            "crypto_regime_volatile",
            f"BTC ({regime.get('interval', '1h')}) 进入极端波动状态（ATR%={regime.get('atr_pct')}% · 分位 {regime.get('volatility_percentile')}%），建议高倍策略临时降为 0.5x 杠杆",
            symbol=str(regime.get("symbol") or "BTC-USDT"),
            name="BTC 市场状态机",
            severity="warn",
            signals=["regime:volatile", "leverage_scale:0.5x"],
            rule_name="BTC 极端波动预警",
            dedup_key=f"regime_volatile:{regime.get('interval', '1h')}",
            cooldown_sec=cooldown_sec,
            data_dir=data_dir,
        )
        if ev:
            emitted.append(ev)

    if feed_health:
        bad_feeds = [
            f for f in (feed_health.get("feeds") or [])
            if f.get("status") == "error"
        ]
        if bad_feeds:
            names = "、".join(str(f.get("label") or f.get("id")) for f in bad_feeds)
            ev = emit_crypto_monitor_alert(
                "crypto_feed_error",
                f"加密外部数据源异常：{names} 不可用，请检查网络或代理配置",
                symbol="BTC-USDT",
                name="数据源健康监控",
                severity="warn",
                signals=[f"feed_err:{len(bad_feeds)}"],
                rule_name="数据源健康告警",
                dedup_key=f"feed_err:{names}",
                cooldown_sec=cooldown_sec,
                data_dir=data_dir,
            )
            if ev:
                emitted.append(ev)

    for acct in (accounts or []):
        aid = str(acct.get("account_id") or "")
        if acct.get("preset_mismatch") or acct.get("ledger_strategy_mismatch"):
            expected = acct.get("expected_preset_id") or acct.get("preset_id")
            ev = emit_crypto_monitor_alert(
                "crypto_account_mismatch",
                f"子账户「{acct.get('name') or aid}」检测到策略串号/残留账本（应运行 {expected}），请前往模拟盘一键修复",
                symbol="BTC-USDT",
                name=str(acct.get("name") or aid),
                severity="critical",
                strategy_id=str(expected or ""),
                signals=["mismatch:preset_or_ledger"],
                rule_name="模拟盘策略串号体检",
                dedup_key=f"mismatch:{aid}",
                cooldown_sec=cooldown_sec,
                data_dir=data_dir,
            )
            if ev:
                emitted.append(ev)

    return emitted
