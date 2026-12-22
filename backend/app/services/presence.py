"""How many fans are watching, across all servers."""
from __future__ import annotations

import asyncio
import time

from ..bus import SERVER_ID, bus
from ..hub import hub

EVERY = 10
_counts: dict[str, dict[str, tuple[int, float]]] = {}
_touched: dict[str, float] = {}


def record(match_id: str, server: str, count: int) -> None:
    _counts.setdefault(match_id, {})[server] = (count, time.monotonic())


def total(match_id: str) -> int:
    fresh = time.monotonic() - 3 * EVERY
    others = sum(n for s, (n, at) in _counts.get(match_id, {}).items() if s != SERVER_ID and at > fresh)
    return hub.viewers(match_id) + others


def touch(match_id: str) -> None:
    """Someone is reading this match over plain HTTP."""
    _touched[match_id] = time.monotonic()


def watched(match_id: str) -> bool:
    return total(match_id) > 0 or time.monotonic() - _touched.get(match_id, -1e9) < 60


async def run(match_ids: list[str]) -> None:
    while True:
        await asyncio.sleep(EVERY)
        for m in match_ids:
            await bus.publish({"matchId": m, "data": {"type": "presence", "server": SERVER_ID, "count": hub.viewers(m)}})
            hub.send(m, {"type": "viewers", "count": total(m)})
