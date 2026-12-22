from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from ..db import RoomMember, Session, now_ms
from ..hub import Client, hub
from ..security import user_from_token
from ..services import presence
from ..services.live import runners

router = APIRouter()


@router.websocket("/ws")
async def live(ws: WebSocket) -> None:
    """?matchId=<id>&since=<seq>. Sends every ball after `since` in order, then live balls.

    Without `since`, only balls from now on. The client may send
    {"type":"ping"} to measure latency and {"type":"auth","token"} to receive room chat.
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
    cursor = min(max(since, 0), runner.log.last)
    client = Client(ws, runner.log, cursor)
    hub.add(match_id, client)
    client.extras.append(json.dumps({"type": "viewers", "count": presence.total(match_id)}))
    writer = None
    try:
        await ws.send_json({"type": "hello", "matchId": match_id, "since": cursor, "lastSeq": runner.log.last, "firstStoredSeq": runner.log.first, "serverTime": now_ms()})
        writer = asyncio.create_task(client.write())
        reader = asyncio.create_task(_read(ws, client))
        done, pending = await asyncio.wait({writer, reader}, return_when=asyncio.FIRST_COMPLETED)
        for t in pending:
            t.cancel()
        for t in done:
            t.exception()  # a vanished client is normal, not an error
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        hub.remove(match_id, client)
        if writer:
            writer.cancel()
        try:
            await ws.close()
        except (RuntimeError, WebSocketDisconnect):
            pass


async def _read(ws: WebSocket, client: Client) -> None:
    while True:
        text = await ws.receive_text()
        if len(text) > 2000:
            continue
        try:
            msg = json.loads(text)
            kind = msg.get("type")
        except (ValueError, AttributeError):
            continue
        if kind == "ping":
            client.push(json.dumps({"type": "pong", "t": msg.get("t") if isinstance(msg.get("t"), (int, float)) else None, "serverTime": now_ms()}))
        elif kind == "auth" and isinstance(msg.get("token"), str):
            user = await user_from_token(msg["token"])
            if user:
                async with Session() as s:
                    client.rooms = set((await s.execute(select(RoomMember.room_id).where(RoomMember.user_id == user.id))).scalars())
                client.user_id = user.id
