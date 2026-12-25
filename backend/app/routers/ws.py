from __future__ import annotations

import asyncio
import json
import time
from collections import Counter

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from ..config import WEB_BUILD, settings
from ..db import RoomMember, Session, now_ms
from ..hub import Client, hub
from ..limits import client_ip
from ..security import user_from_token
from ..services import presence
from ..services.live import runners

router = APIRouter()
MAX_MESSAGES, PER_SECONDS = 40, 10  # far more than the app sends; past it the connection is closed
_open: Counter[str] = Counter()  # address -> sockets


@router.websocket("/ws")
async def live(ws: WebSocket) -> None:
    """?matchId=<id>&since=<seq>. Sends every ball after `since` in order, then live balls.

    Without `since`, only balls from now on. `since=0` is the whole match being played. The client may
    send {"type":"ping"} to measure latency, {"type":"auth","token"} to receive room chat, and
    {"type":"look","on":false} when its tab goes to the background.
    """
    await ws.accept()
    match_id = ws.query_params.get("matchId", "demo")
    runner = runners.get(match_id)
    if not runner:
        await ws.send_json({"type": "error", "message": "No such match"})
        await ws.close(4404)
        return
    try:
        since = int(ws.query_params["since"])
    except (KeyError, ValueError):
        since = runner.log.last
    # A cursor beyond the end belongs to an older database. Start live; `hello.lastSeq` tells the client.
    cursor = runner.start_of(min(max(since, 0), runner.log.last))
    address = client_ip(ws)
    if _open[address] >= settings.sockets_per_address:
        await ws.close(1013, "Too many connections from your address")
        return
    _open[address] += 1
    client: Client | None = None
    tasks: list[asyncio.Task[None]] = []
    try:
        reached, older = await runner.older(cursor)
        first = runner.log.first - len(older)
        await ws.send_json(
            {
                "type": "hello",
                "matchId": match_id,
                "since": cursor,
                "lastSeq": runner.log.last,
                "firstStoredSeq": first,
                "serverTime": now_ms(),
                "build": WEB_BUILD,
            }
        )
        while older:
            for raw in older:
                await ws.send_text(raw)
            cursor = reached
            reached, older = await runner.older(cursor)  # again if a match ended meanwhile and memory moved on
        client = Client(ws, runner.log, cursor)
        client.push(json.dumps({"type": "viewers", "count": presence.total(match_id) + 1}))
        hub.add(match_id, client)
        tasks = [asyncio.create_task(client.write()), asyncio.create_task(_read(ws, client))]
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in done:
            t.exception()  # a vanished client is normal, not an error
    except (WebSocketDisconnect, RuntimeError, OSError):
        pass
    finally:
        _open[address] -= 1
        if not _open[address]:
            del _open[address]
        if client:
            hub.remove(match_id, client)
        for t in tasks:
            t.cancel()
        try:
            await ws.close()
        except (RuntimeError, WebSocketDisconnect, OSError):
            pass


async def _read(ws: WebSocket, client: Client) -> None:
    started, count = time.monotonic(), 0
    while True:
        m = await ws.receive()
        if m["type"] == "websocket.disconnect":
            return
        now = time.monotonic()
        if now - started > PER_SECONDS:
            started, count = now, 0
        count += 1
        if count > MAX_MESSAGES:
            await ws.close(1008, "Too many messages")
            return
        text = m.get("text")
        if not text or len(text) > 2000:  # binary, empty or oversized: not for us
            continue
        try:
            msg = json.loads(text)
            kind = msg.get("type")
        except (ValueError, AttributeError, RecursionError):
            continue
        if kind == "ping":
            client.push(
                json.dumps(
                    {
                        "type": "pong",
                        "t": msg.get("t") if isinstance(msg.get("t"), (int, float)) else None,
                        "serverTime": now_ms(),
                    }
                )
            )
        elif kind == "look":
            client.looking = msg.get("on") is not False
        elif kind == "auth":  # without a valid token, the fan has logged out: no more messages from private rooms
            user = await user_from_token(msg["token"]) if isinstance(msg.get("token"), str) else None
            async with Session() as s:
                client.rooms = (
                    set((await s.execute(select(RoomMember.room_id).where(RoomMember.user_id == user.id))).scalars())
                    if user
                    else set()
                )
            client.user_id = user.id if user else None
