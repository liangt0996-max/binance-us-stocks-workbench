"""币安美股/期权实时事件广播中心 (WebSocket -> SSE 桥接)。

将 wss://nbstream.binance.com/equity 的订单回报 (orderReportV2) 与实时市场心跳
通过内存订阅队列广播给多个前端 SSE 客户端 (/api/binance/stream)。
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from tivelo_market_us.market_time import current_us_session, us_now

from .client import get_binance_client
from .ws_stream import BinanceEquityStreamClient

logger = logging.getLogger(__name__)


class BinanceLiveHub:
    """进程内发布-订阅中心，按需启动币安 WebSocket 流并在无订阅者时保持低开销。"""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._ws_client: BinanceEquityStreamClient | None = None
        self._ws_task: asyncio.Task[None] | None = None

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        self._subscribers.add(q)
        self._ensure_ws_running()
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(q)
        if not self._subscribers and self._ws_client is not None:
            self._ws_client.stop()
            self._ws_client = None

    async def publish(self, event_type: str, payload: dict[str, Any]) -> None:
        event = {
            "event": event_type,
            "ts": int(time.time() * 1000),
            "data": payload,
        }
        stale: list[asyncio.Queue[dict[str, Any]]] = []
        for q in list(self._subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                stale.append(q)
        for q in stale:
            self._subscribers.discard(q)

    def _ensure_ws_running(self) -> None:
        client = get_binance_client()
        if not client.has_api_key:
            return
        if self._ws_task is not None and not self._ws_task.done():
            return

        async def _on_ws_message(msg: dict[str, Any]) -> None:
            await self.publish("binance_ws", msg)

        self._ws_client = BinanceEquityStreamClient(client, on_message=_on_ws_message)
        try:
            loop = asyncio.get_running_loop()
            self._ws_task = loop.create_task(self._ws_client.run(include_user_stream=True))
        except RuntimeError:
            pass

    def heartbeat_payload(self) -> dict[str, Any]:
        now = us_now()
        return {
            "eastern_time": now.strftime("%Y-%m-%d %H:%M:%S %Z"),
            "session": current_us_session(now),
            "ws_connected": self._ws_task is not None and not self._ws_task.done(),
        }


live_hub = BinanceLiveHub()
