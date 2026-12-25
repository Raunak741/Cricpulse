"""WebSocket fan-out.

Each match has one append-only log of balls. Each connection is a *cursor* into
that log plus one writer task that sends whatever lies past the cursor.

That single rule gives us the whole realtime contract:
  * a new fan, a live fan and a reconnecting fan run the same code; only the
    starting cursor differs, so there is no replay/live hand-over to get wrong;
  * balls cannot arrive twice or out of order, because the cursor only moves up;
  * a slow phone holds back nobody. It just has a cursor further behind.
"""

from __future__ import annotations

import asyncio
import contextlib
import gzip
import json
import logging
import time
from collections import defaultdict, deque
from typing import Any

from starlette.websockets import WebSocket, WebSocketState

from .sockets import PLAIN, REPLAY, Pack

log = logging.getLogger("cricpulse.hub")
SEND_TIMEOUT = 15
BATCH = 64
WORTH_PACKING = (
    12  # fewer balls than this are sent one by one to a fan with compression, whose own compressor does better
)
HOME_LINE = 5_000_000  # bytes a second: what an ordinary connection at home takes in


class MatchLog:
    """Serialized balls with consecutive seq numbers; entry i has seq first + i."""

    def __init__(self) -> None:
        self.first = 1
        self.items: list[str] = []
        self._packs: dict[int, Pack] = {}
        self._pages: dict[int, bytes] = {}
        self._loaded_at = 0.0

    @property
    def last(self) -> int:
        return self.first + len(self.items) - 1

    def append(self, seq: int, raw: str) -> None:
        if not self.items:
            self.first = seq
        elif seq != self.last + 1:
            raise ValueError(f"gap in ball log: have {self.last}, got {seq}")
        self.items.append(raw)
        self._changed()

    def after(self, seq: int, limit: int | None = None) -> tuple[int, list[str]]:
        """Balls after `seq` and the seq of the first one returned."""
        start = max(0, seq + 1 - self.first)
        return self.first + start, self.items[start : None if limit is None else start + limit]

    def pack(self, seq: int) -> Pack:
        """Every ball after `seq`, ready to send. Fans who join together from the same ball share it."""
        start = max(0, seq + 1 - self.first)
        if start not in self._packs:
            if len(self._packs) >= 8:
                self._packs.clear()
            self._packs[start] = Pack(self.items[start:], self.last)
        return self._packs[start]

    def page(self, seq: int) -> bytes:
        """The same balls as one gzipped JSON answer. Also shared: fans open the app at the same moments."""
        first, items = self.after(seq)
        if first not in self._pages:
            if len(self._pages) >= 8:
                self._pages.clear()
            self._pages[first] = gzip.compress(self.json(items).encode(), 5)
        return self._pages[first]

    def sending(self, size: int) -> None:
        """So many bytes of old balls are on their way to a fan."""
        self._loaded_at = max(self._loaded_at, time.monotonic()) + size / HOME_LINE

    def loading(self) -> float:
        """How many seconds it takes until everybody has loaded the old balls, if they all share one connection."""
        return max(0.0, self._loaded_at - time.monotonic())

    @staticmethod
    def json(items: list[str]) -> str:
        return f'{{"balls":[{",".join(items)}]}}'

    def set_commentary(self, seq: int, text: str, source: str) -> None:
        i = seq - self.first
        if 0 <= i < len(self.items):
            self.items[i] = json.dumps(
                {**json.loads(self.items[i]), "commentary": text, "commentarySource": source}, separators=(",", ":")
            )
            self._changed()

    def drop_before(self, seq: int) -> None:
        cut = max(0, seq - self.first)
        self.items = self.items[cut:]
        self.first += cut
        self._changed()

    def _changed(self) -> None:
        self._packs.clear()
        self._pages.clear()


class Client:
    def __init__(self, ws: WebSocket, match_log: MatchLog, cursor: int) -> None:
        self.ws, self.log, self.cursor = ws, match_log, cursor
        self.wake = asyncio.Event()
        self.extras: deque[Pack] = deque(maxlen=200)  # chat, commentary... droppable, unlike balls
        self.user_id: str | None = None
        self.rooms: set[str] = set()
        self.looking = True  # until it says that its tab went to the background

    def push(self, message: str | Pack) -> None:
        self.extras.append(message if isinstance(message, Pack) else Pack([message], 0))
        self.wake.set()

    async def write(self) -> None:
        replay, plain = self.ws.scope.get(REPLAY), self.ws.scope.get(PLAIN, False)
        enough = 1 if plain else WORTH_PACKING
        while True:
            self.wake.clear()
            async with asyncio.timeout(SEND_TIMEOUT):
                if replay and self.log.last - self.cursor >= enough:
                    pack = self.log.pack(self.cursor)
                    if await replay(pack):
                        self.cursor = pack.last
                        if len(pack.messages) >= WORTH_PACKING:
                            self.log.sending(len(pack.plain if plain else pack.deflated[0]))
                    else:
                        replay = None
                first, batch = self.log.after(self.cursor, BATCH)
                for i, raw in enumerate(batch):
                    await self.ws.send_text(raw)
                    self.cursor = first + i
                while self.extras:
                    message = self.extras.popleft()
                    if not (replay and plain and await replay(message)):
                        await self.ws.send_text(message.messages[0])
            if self.cursor >= self.log.last and not self.extras:
                await self.wake.wait()


class Hub:
    def __init__(self) -> None:
        self.logs: dict[str, MatchLog] = defaultdict(MatchLog)
        self.clients: dict[str, set[Client]] = defaultdict(set)

    def add(self, match_id: str, client: Client) -> None:
        self.clients[match_id].add(client)

    def remove(self, match_id: str, client: Client) -> None:
        self.clients[match_id].discard(client)

    def viewers(self, match_id: str) -> int:
        return len(self.clients[match_id])

    def looking(self, match_id: str) -> int:
        return sum(c.looking for c in self.clients[match_id])

    def ball_added(self, match_id: str) -> None:
        for c in self.clients[match_id]:
            c.wake.set()

    def send(self, match_id: str, event: dict[str, Any], room_id: str | None = None) -> None:
        message = Pack([json.dumps(event, separators=(",", ":"))], 0)  # one for all
        for c in self.clients[match_id]:
            if room_id is None or room_id in c.rooms:
                c.push(message)

    async def close_all(self) -> None:
        """Send every fan to the next server. Render's proxy does not pass a closing handshake on, so it is also
        said in a plain message."""

        async def goodbye(c: Client) -> None:
            with contextlib.suppress(Exception):  # already gone, or too slow to say goodbye to
                await asyncio.wait_for(c.ws.send_text('{"type":"bye"}'), 1)
                await asyncio.wait_for(c.ws.close(1012), 1)  # "service restart": reconnect with your last seq

        await asyncio.gather(
            *(
                goodbye(c)
                for clients in self.clients.values()
                for c in list(clients)
                if c.ws.application_state == WebSocketState.CONNECTED
            )
        )


hub = Hub()
