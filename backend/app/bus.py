"""Carries events between servers. Redis pub/sub when REDIS_URL is set, otherwise in-process only.

Local clients never wait for Redis: an event is delivered here first, then
published. Losing a Redis message is safe for balls, because every server
notices a gap in seq and refills it from the database.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import redis.asyncio as aioredis

from .config import settings
from .db import new_id

log = logging.getLogger("cricpulse.bus")
CHANNEL = "cricpulse:events"
SERVER_ID = new_id()
Handler = Callable[[dict[str, Any]], Awaitable[None]]


class Bus:
    def __init__(self) -> None:
        self.redis: aioredis.Redis | None = None
        self.connected = False
        self.handler: Handler | None = None
        self._task: asyncio.Task | None = None

    async def start(self, handler: Handler) -> None:
        self.handler = handler
        if settings.redis_url:
            self.redis = aioredis.from_url(settings.redis_url, decode_responses=True, socket_connect_timeout=3)
            self._task = asyncio.create_task(self._listen())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        if self.redis:
            await self.redis.aclose()

    async def publish(self, event: dict[str, Any]) -> None:
        assert self.handler
        await self.handler(event)
        if self.redis:
            try:
                await asyncio.wait_for(self.redis.publish(CHANNEL, json.dumps({"from": SERVER_ID, "event": event})), 2)
            except Exception as e:
                log.warning("redis publish failed: %s", type(e).__name__)

    async def _listen(self) -> None:
        assert self.redis and self.handler
        while True:
            try:
                async with self.redis.pubsub() as sub:
                    await sub.subscribe(CHANNEL)
                    self.connected = True
                    log.info("redis pub/sub connected")
                    async for msg in sub.listen():
                        if msg["type"] == "message":
                            data = json.loads(msg["data"])
                            if data["from"] != SERVER_ID:
                                await self.handler(data["event"])
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("redis unavailable (%s), retrying", type(e).__name__)
            self.connected = False
            await asyncio.sleep(2)


bus = Bus()
