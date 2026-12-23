"""How many fans have a match open, and whether anybody is looking at it, across all servers."""

from __future__ import annotations

import asyncio
import time

from ..bus import SERVER_ID, bus
from ..hub import hub

EVERY = 10
_counts: dict[str, dict[str, tuple[int, int, float]]] = {}  # match -> other server -> viewers, those looking, when
_touched: dict[str, float] = {}


def record(match_id: str, server: str, count: int, looking: int) -> None:
    _counts.setdefault(match_id, {})[server] = (count, looking, time.monotonic())


def _elsewhere(match_id: str) -> list[tuple[int, int]]:
    fresh = time.monotonic() - 3 * EVERY
    return [
        (count, looking)
        for server, (count, looking, at) in _counts.get(match_id, {}).items()
        if server != SERVER_ID and at > fresh
    ]


def total(match_id: str) -> int:
    return hub.viewers(match_id) + sum(count for count, _ in _elsewhere(match_id))


def touch(match_id: str) -> None:
    """Someone is reading this match over plain HTTP."""
    _touched[match_id] = time.monotonic()


def watched(match_id: str) -> bool:
    """Somebody looks at this match right now. A tab in the background does not count: the AI's free calls are few."""
    return (
        hub.looking(match_id) + sum(looking for _, looking in _elsewhere(match_id)) > 0
        or time.monotonic() - _touched.get(match_id, -1e9) < 60
    )


async def run(match_ids: list[str]) -> None:
    while True:
        await asyncio.sleep(EVERY)
        for m in match_ids:
            await bus.publish(
                {
                    "matchId": m,
                    "data": {
                        "type": "presence",
                        "server": SERVER_ID,
                        "count": hub.viewers(m),
                        "looking": hub.looking(m),
                    },
                }
            )
            hub.send(m, {"type": "viewers", "count": total(m)})
