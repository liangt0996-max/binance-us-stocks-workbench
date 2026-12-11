"""币安美股 & 期权 WebSocket 流封装 (wss://nbstream.binance.com/equity)。

支持:
- 公共实时美股行情流订阅 (无需 listenKey)
- 用户数据流 (<listenKey>@orderReportV2 / orderReportV3)，内置 30 分钟自动续期
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import websockets

from .client import BinanceEquityClient

logger = logging.getLogger(__name__)

DEFAULT_EQUITY_WS_URL = "wss://nbstream.binance.com/equity"
LISTEN_KEY_RENEW_SECONDS = 1800  # 30 分钟续期一次 (有效期 1 小时)


class BinanceEquityStreamClient:
    """异步 WebSocket 客户端，用于接收美股实时行情或订单状态推送。"""

    def __init__(
        self,
        rest_client: BinanceEquityClient,
        *,
        ws_url: str = DEFAULT_EQUITY_WS_URL,
        on_message: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None,
    ):
        self.rest_client = rest_client
        self.ws_url = ws_url
        self.on_message = on_message
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def _renew_listen_key_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=LISTEN_KEY_RENEW_SECONDS)
                break
            except asyncio.TimeoutError:
                try:
                    await asyncio.to_thread(self.rest_client.create_listen_key)
                    logger.debug("Binance equity listenKey renewed")
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Failed to renew Binance equity listenKey: %s", exc)

    async def run(self, *, streams: list[str] | None = None, include_user_stream: bool = False) -> None:
        """连接并持续订阅指定流，断线自动退避重连。"""
        self._stop.clear()
        backoff = 1.0
        renew_task: asyncio.Task | None = None

        while not self._stop.is_set():
            sub_streams = list(streams or [])
            try:
                if include_user_stream and self.rest_client.has_api_key:
                    lk_resp = await asyncio.to_thread(self.rest_client.create_listen_key)
                    listen_key = (lk_resp or {}).get("listenKey")
                    if listen_key:
                        sub_streams.append(f"{listen_key}@orderReportV2")
                        if renew_task is None or renew_task.done():
                            renew_task = asyncio.create_task(self._renew_listen_key_loop())

                async with websockets.connect(self.ws_url, ping_interval=20, ping_timeout=20) as ws:
                    backoff = 1.0
                    if sub_streams:
                        await ws.send(json.dumps({
                            "method": "SUBSCRIBE",
                            "params": sub_streams,
                            "id": 1,
                        }))
                    while not self._stop.is_set():
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=30.0)
                        except asyncio.TimeoutError:
                            continue
                        try:
                            msg = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        if self.on_message is not None:
                            res = self.on_message(msg)
                            if asyncio.iscoroutine(res):
                                await res
            except Exception as exc:  # noqa: BLE001
                logger.warning("Binance equity WS error (reconnecting in %.1fs): %s", backoff, exc)
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    backoff = min(backoff * 2.0, 30.0)

        if renew_task is not None and not renew_task.done():
            renew_task.cancel()
