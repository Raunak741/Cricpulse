"""The WebSocket transport, tuned for one job: the same balls to a crowd, from a small server.

uvicorn sends every message to the network on its own and compresses it again for every fan.
On a small server that is too much work, above all when 50 fans each need the last 400 balls at once. Here:

* messages sent in the same turn of the event loop leave in one write;
* a replay is compressed once, and the same bytes go to everybody who starts from the same ball;
* without compression, as behind Render's proxy, every message is packed once for the whole crowd.

Both sit below the ASGI interface. Under any other server the app still works, only slower.
"""
from __future__ import annotations

import asyncio
import zlib
from functools import cached_property
from typing import Any

from uvicorn.protocols.utils import ClientDisconnected
from uvicorn.protocols.websockets.websockets_sansio_impl import WebSocketsSansIOProtocol
from websockets.extensions.permessage_deflate import PerMessageDeflate

REPLAY = "cricpulse.replay"     # where the app finds `Protocol.replay` in the ASGI scope
PLAIN = "cricpulse.plain"       # and whether this fan's messages go out uncompressed
WINDOW_BITS, MEM_LEVEL = 12, 5  # what uvicorn negotiates: 32 KB of state per fan instead of 256
CHUNK = 64 * 1024


def frame(first_byte: int, payload: bytes) -> bytes:
    """One unmasked server frame (RFC 6455, section 5.2)."""
    n = len(payload)
    size = bytes((n,)) if n < 126 else b"\x7e" + n.to_bytes(2, "big") if n < 65_536 else b"\x7f" + n.to_bytes(8, "big")
    return bytes((first_byte,)) + size + payload


class Pack:
    """Consecutive messages as finished frames. Built once, on first use, and written to any number of fans."""

    def __init__(self, messages: list[str], last: int) -> None:
        self.messages, self.last = messages, last

    @cached_property
    def plain(self) -> bytes:
        return b"".join(frame(0x81, m.encode()) for m in self.messages)

    @cached_property
    def deflated(self) -> tuple[bytes, Any]:
        """The frames, and the compressor as it stood after the last one.

        The compressor starts empty, so these bytes only ever refer back to themselves and may follow
        anything already sent on a connection. A fan's own compressor is then replaced by a copy of
        this one, and later messages can refer back to the replay (RFC 7692, section 7.2.1).
        """
        z, out = zlib.compressobj(wbits=-WINDOW_BITS, memLevel=MEM_LEVEL), []
        for m in self.messages:
            out.append(frame(0xC1, (z.compress(m.encode()) + z.flush(zlib.Z_SYNC_FLUSH))[:-4]))
        return b"".join(out), z


class Outbox:
    """Stands in for the network transport and joins the writes of one turn of the event loop."""

    def __init__(self, transport: asyncio.Transport, loop: asyncio.AbstractEventLoop) -> None:
        self._transport, self._loop = transport, loop
        self._parts: list[bytes] = []
        self._size, self._due = 0, False

    def write(self, data: bytes) -> None:
        if not data:
            return
        self._parts.append(data)
        self._size += len(data)
        if self._size >= CHUNK:
            self.flush()  # so a slow fan is noticed (pause_writing) before memory fills up
        elif not self._due:
            self._due = True
            self._loop.call_soon(self._turn)

    def _turn(self) -> None:
        self._due = False
        self.flush()

    def flush(self) -> None:
        if self._parts:
            data, self._parts, self._size = b"".join(self._parts), [], 0
            self._transport.write(data)

    def close(self) -> None:
        self.flush()
        self._transport.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._transport, name)


class Protocol(WebSocketsSansIOProtocol):
    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        super().connection_made(transport)
        self.transport = Outbox(self.transport, self.loop)  # type: ignore[assignment]

    def handle_connect(self, event: Any) -> None:
        super().handle_connect(event)
        if self.response.status_code == 101:  # the app starts on the next turn, so it will see this
            self.scope[REPLAY] = self.replay  # type: ignore[typeddict-unknown-key]
            self.scope[PLAIN] = not any(isinstance(x, PerMessageDeflate) for x in self.conn.extensions)  # type: ignore[typeddict-unknown-key]

    async def replay(self, pack: Pack) -> bool:
        """Write a whole pack. False means this fan's compression settings do not allow it."""
        await self.writable.wait()
        if self.disconnected or self.close_sent:
            raise ClientDisconnected
        deflate = next((x for x in self.conn.extensions if isinstance(x, PerMessageDeflate)), None)
        if deflate is None:
            self.transport.write(pack.plain)
            return True
        if deflate.local_no_context_takeover or deflate.local_max_window_bits != WINDOW_BITS:
            return False
        data, compressor = pack.deflated
        self.transport.write(data)
        deflate.encoder = compressor.copy()
        return True
