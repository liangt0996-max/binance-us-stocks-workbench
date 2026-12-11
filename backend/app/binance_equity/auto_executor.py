"""策略信号 -> 币安美股实盘自动跟单执行引擎 (带严格风控限额与审计日志)。

安全设计:
- 默认 enabled=False (关闭) 且 dry_run=True (演练模式)，绝不会在用户不知情时发送真实订单。
- 四重风控门禁:
  1. 单笔下单金额上限 (max_order_notional_usd)
  2. 单日总下单笔数上限 (max_daily_orders)
  3. 单日累计买入金额上限 (max_daily_notional_usd)
  4. 允许/禁止标的名单 (allowed_symbols / blocked_symbols)
- 同策略 + 同标的 + 同方向 + 同美东交易日 幂等防重，避免轮询重复下单。
"""
from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field
from tivelo_market_us.market_time import us_today
from tivelo_market_us.rules import is_us_equity_symbol, normalize_us_symbol

from app.services.fs_utils import atomic_write_text

from .client import BinanceAPIError, BinanceEquityClient, get_binance_client

logger = logging.getLogger(__name__)

_LOCK = threading.RLock()
_MAX_AUDIT_LOGS = 200


class AutoTradeConfig(BaseModel):
    enabled: bool = False
    dry_run: bool = True
    max_order_notional_usd: float = Field(default=500.0, ge=1.0, le=1_000_000.0)
    max_daily_orders: int = Field(default=10, ge=1, le=500)
    max_daily_notional_usd: float = Field(default=2000.0, ge=1.0, le=10_000_000.0)
    default_order_type: str = Field(default="MARKET")  # MARKET | LIMIT
    default_trading_session: str = Field(default="24H")  # RTH | EXTENDED | 24H
    default_wallet_type: str = Field(default="CARD")  # CARD | MAIN
    tokenize: bool = True
    allowed_symbols: list[str] = Field(default_factory=list)
    blocked_symbols: list[str] = Field(default_factory=list)


class AutoTradeSignalRequest(BaseModel):
    strategy_name: str = Field(default="manual_signal")
    symbol: str
    side: str = Field(..., description="BUY / SELL")
    notional_usd: float | None = Field(default=None, gt=0)
    quantity: float | None = Field(default=None, gt=0)
    limit_price: float | None = Field(default=None, gt=0)
    reason: str = Field(default="")
    force_dry_run: bool | None = None


def _state_path(data_dir: Path | None = None) -> Path:
    if data_dir is None:
        from app.config import settings
        data_dir = settings.data_dir
    p = Path(data_dir) / "user_data" / "binance_auto_trade.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _load_state(data_dir: Path | None = None) -> dict[str, Any]:
    p = _state_path(data_dir)
    if not p.exists():
        return {"config": AutoTradeConfig().model_dump(), "logs": []}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {"config": AutoTradeConfig().model_dump(), "logs": []}
        cfg = AutoTradeConfig.model_validate(raw.get("config") or {}).model_dump()
        logs = raw.get("logs") if isinstance(raw.get("logs"), list) else []
        return {"config": cfg, "logs": logs}
    except Exception as exc:  # noqa: BLE001
        logger.warning("binance_auto_trade.json load error: %s", exc)
        return {"config": AutoTradeConfig().model_dump(), "logs": []}


def _save_state(state: dict[str, Any], data_dir: Path | None = None) -> None:
    p = _state_path(data_dir)
    state["logs"] = state.get("logs", [])[:_MAX_AUDIT_LOGS]
    atomic_write_text(p, json.dumps(state, indent=2, ensure_ascii=False), mode=0o600)


def get_auto_trade_config(data_dir: Path | None = None) -> dict[str, Any]:
    with _LOCK:
        return _load_state(data_dir)["config"]


def update_auto_trade_config(updates: dict[str, Any], data_dir: Path | None = None) -> dict[str, Any]:
    with _LOCK:
        st = _load_state(data_dir)
        merged = {**st["config"], **{k: v for k, v in updates.items() if v is not None}}
        if "allowed_symbols" in merged:
            merged["allowed_symbols"] = sorted({normalize_us_symbol(s) for s in merged["allowed_symbols"] if s.strip()})
        if "blocked_symbols" in merged:
            merged["blocked_symbols"] = sorted({normalize_us_symbol(s) for s in merged["blocked_symbols"] if s.strip()})
        cfg = AutoTradeConfig.model_validate(merged).model_dump()
        st["config"] = cfg
        _save_state(st, data_dir)
        return cfg


def get_auto_trade_logs(limit: int = 50, data_dir: Path | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        logs = _load_state(data_dir)["logs"]
        return logs[: max(1, min(limit, _MAX_AUDIT_LOGS))]


def execute_strategy_signal(
    req: AutoTradeSignalRequest,
    *,
    data_dir: Path | None = None,
    client: BinanceEquityClient | None = None,
) -> dict[str, Any]:
    """校验风控与幂等性，在演练或实盘模式下执行策略信号下单，并写入审计日志。"""
    sym = normalize_us_symbol(req.symbol)
    side = req.side.strip().upper()
    today_str = us_today().isoformat()
    now_ms = int(time.time() * 1000)

    def _record(status: str, message: str, *, order_id: str | None = None, dry_run: bool = True, notional: float = 0.0) -> dict[str, Any]:
        entry = {
            "id": f"at-{now_ms}",
            "ts": now_ms,
            "trade_date": today_str,
            "strategy_name": req.strategy_name,
            "symbol": sym,
            "side": side,
            "notional_usd": round(notional, 2),
            "quantity": req.quantity,
            "limit_price": req.limit_price,
            "dry_run": dry_run,
            "status": status,
            "order_id": order_id,
            "reason": req.reason,
            "message": message,
        }
        st["logs"].insert(0, entry)
        _save_state(st, data_dir)
        return entry

    with _LOCK:
        st = _load_state(data_dir)
        cfg = AutoTradeConfig.model_validate(st["config"])
        is_dry_run = cfg.dry_run if req.force_dry_run is None else bool(req.force_dry_run)

        if not cfg.enabled and not is_dry_run:
            return _record("REJECTED", "自动跟单总开关未开启，已拦截实盘下单", dry_run=is_dry_run)

        if not is_us_equity_symbol(sym):
            return _record("REJECTED", f"无效的美股代码: {sym}", dry_run=is_dry_run)

        if side not in ("BUY", "SELL"):
            return _record("REJECTED", f"无效买卖方向: {side}", dry_run=is_dry_run)

        if cfg.blocked_symbols and sym in cfg.blocked_symbols:
            return _record("REJECTED", f"{sym} 在禁止交易黑名单中", dry_run=is_dry_run)

        if cfg.allowed_symbols and sym not in cfg.allowed_symbols:
            return _record("REJECTED", f"{sym} 不在允许交易白名单中", dry_run=is_dry_run)

        # 幂等防重: 同日 + 同策略 + 同标的 + 同方向 已成功执行过则跳过
        for prev in st["logs"]:
            if (
                prev.get("trade_date") == today_str
                and prev.get("strategy_name") == req.strategy_name
                and prev.get("symbol") == sym
                and prev.get("side") == side
                and prev.get("status") in ("EXECUTED", "DRY_RUN_OK")
            ):
                return _record("SKIPPED", f"幂等防重: 今日已执行过 {req.strategy_name}/{sym}/{side}", dry_run=is_dry_run)

        # 计算本次名义金额
        est_notional = req.notional_usd or (
            (req.quantity or 0.0) * (req.limit_price or 0.0)
        )
        if side == "BUY" and est_notional <= 0:
            est_notional = min(100.0, cfg.max_order_notional_usd)

        # 风控 1: 单笔金额上限
        if est_notional > cfg.max_order_notional_usd:
            return _record(
                "REJECTED",
                f"超过单笔风控上限 (${est_notional:.2f} > ${cfg.max_order_notional_usd:.2f})",
                dry_run=is_dry_run,
                notional=est_notional,
            )

        # 风控 2 & 3: 当日累计笔数与买入金额上限
        today_execs = [
            x for x in st["logs"]
            if x.get("trade_date") == today_str and x.get("status") in ("EXECUTED", "DRY_RUN_OK")
        ]
        if len(today_execs) >= cfg.max_daily_orders:
            return _record(
                "REJECTED",
                f"超过单日最大下单笔数上限 ({len(today_execs)}/{cfg.max_daily_orders})",
                dry_run=is_dry_run,
                notional=est_notional,
            )

        today_buy_notional = sum(float(x.get("notional_usd") or 0) for x in today_execs if x.get("side") == "BUY")
        if side == "BUY" and (today_buy_notional + est_notional) > cfg.max_daily_notional_usd:
            return _record(
                "REJECTED",
                f"超过单日累计买入上限 (${today_buy_notional + est_notional:.2f} > ${cfg.max_daily_notional_usd:.2f})",
                dry_run=is_dry_run,
                notional=est_notional,
            )

        if is_dry_run:
            return _record(
                "DRY_RUN_OK",
                f"演练通过: 将以 {cfg.default_order_type} {side} {sym} (预估 ${est_notional:.2f} USDC)",
                dry_run=True,
                notional=est_notional,
            )

        # 实盘执行
        bc = client or get_binance_client()
        if not bc.has_trade_credentials:
            return _record("ERROR", "未配置币安 API Key / Secret，无法发送实盘订单", dry_run=False, notional=est_notional)

        try:
            if req.limit_price and req.quantity:
                res = bc.place_equity_order(
                    symbol=sym,
                    side=side,
                    order_type="LIMIT",
                    price=f"{req.limit_price:.2f}",
                    quantity=str(req.quantity),
                    trading_session=cfg.default_trading_session,
                    wallet_type=cfg.default_wallet_type,
                    tokenize=cfg.tokenize,
                )
            elif side == "BUY":
                res = bc.place_equity_order(
                    symbol=sym,
                    side="BUY",
                    order_type="MARKET",
                    notional=f"{est_notional:.2f}",
                    wallet_type=cfg.default_wallet_type,
                    tokenize=cfg.tokenize,
                )
            else:
                if not req.quantity:
                    return _record("REJECTED", "SELL MARKET 实盘卖出必须指定 quantity (股数)", dry_run=False)
                res = bc.place_equity_order(
                    symbol=sym,
                    side="SELL",
                    order_type="MARKET",
                    quantity=str(req.quantity),
                    tokenize=cfg.tokenize,
                )
            return _record(
                "EXECUTED",
                f"实盘委托已提交 (status={res.get('status')})",
                order_id=res.get("orderId"),
                dry_run=False,
                notional=est_notional,
            )
        except (BinanceAPIError, ValueError) as exc:
            return _record("ERROR", f"实盘下单失败: {exc}", dry_run=False, notional=est_notional)
