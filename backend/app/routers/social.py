"""Fan chat and private rooms."""

from __future__ import annotations

import asyncio
import secrets
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .. import answers as A
from ..answers import answers
from ..db import ChatMessage, Room, RoomMember, Session, WriteSession, now_ms
from ..limits import enforce
from ..security import AdminUser, CurrentUser, OptionalUser
from ..services import moderation
from ..services.accounts import PUBLIC_FOR, ROOM_FOR
from ..services.live import Runner, runners
from ..text import clean
from .auth import Name
from .matches import LiveMatch, member_room

router = APIRouter(prefix="/api", tags=["chat and rooms"])
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I/L: codes get read aloud


Code = Annotated[str, Field(pattern=r"^[A-Za-z0-9]{6}$")]


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    room: Code | None = None


def message(m: ChatMessage, room: str | None) -> dict[str, Any]:
    return {"id": m.id, "userId": m.user_id, "name": m.name, "text": m.text, "at": m.created_at, "room": room}


@router.post("/matches/{match_id}/chat", **answers(A.Sent, 401, 404, 429, status=201))
async def send(r: LiveMatch, body: ChatIn, user: CurrentUser) -> dict:
    text = clean(body.text)
    if not text:
        raise HTTPException(422, "Write a message first")
    await enforce(f"chat:{user.id}", 5, 10, "You can send 5 messages every 10 seconds. Give it a moment")
    room = await member_room(body.room, user, r.id) if body.room else None
    allowed, decided_by = await moderation.check(text)
    if not allowed:
        raise HTTPException(422, "Not sent. Keep it friendly: no abuse, threats or slurs")
    m = ChatMessage(match_id=r.id, room_id=room.id if room else None, user_id=user.id, name=user.name, text=text)
    async with WriteSession() as s:
        s.add(m)
        await s.commit()
    out = message(m, room.code if room else None)
    await r.publish({"type": "chat", "message": out}, room.id if room else None)
    if decided_by == "late":
        r.spawn(second_look(r, m.id, text))
    return {"message": out}


async def take_down(r: Runner, message_id: int) -> bool:
    async with WriteSession() as s:
        m = await s.get(ChatMessage, message_id)
        if not m or m.match_id != r.id:
            return False
        m.removed = True
        room_id = m.room_id
        await s.commit()
    await r.publish({"type": "chat_removed", "id": message_id}, room_id)
    return True


WAITS = (
    0,
    20,
    60,
    180,
    600,
)  # seconds before each try: a limit per minute is over by the third, an outage perhaps by the last
_looking = asyncio.Semaphore(2)


async def second_look(r: Runner, message_id: int, text: str) -> None:
    """The AI could not judge this message in time. Ask again, for as long as it is worth reading, and take it down if it must go."""
    for wait in WAITS:
        await asyncio.sleep(wait)
        async with _looking:
            verdict = await moderation.judge(text, timeout=30, hedge=6)
        if verdict is not None:
            if not verdict:
                await take_down(r, message_id)
            return


@router.get("/matches/{match_id}/chat", **answers(A.Messages, 404))
async def history(
    r: LiveMatch, user: OptionalUser, room: Code | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 50
) -> dict:
    rm = await member_room(room, user, r.id) if room else None
    async with Session() as s:
        rows = (
            (
                await s.execute(
                    select(ChatMessage)
                    .where(
                        ChatMessage.match_id == r.id,
                        ChatMessage.room_id == (rm.id if rm else None),
                        ChatMessage.removed.is_(False),
                        ChatMessage.created_at > now_ms() - (ROOM_FOR if rm else PUBLIC_FOR),
                    )
                    .order_by(ChatMessage.id.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
    # Rechecked on the way out: when the rules learn something new, it applies to old messages too.
    return {
        "messages": [
            message(m, rm.code if rm else None) for m in reversed(rows) if not moderation.blocked_by_rules(m.text)
        ]
    }


@router.delete("/matches/{match_id}/chat/{message_id}", **answers(A.Ok, 401, 403, 404))
async def remove(r: LiveMatch, message_id: Annotated[int, Path(ge=1, le=2**31 - 1)], admin: AdminUser) -> dict:
    if not await take_down(r, message_id):
        raise HTTPException(404, "No such message")
    return {"ok": True}


class RoomIn(BaseModel):
    name: Name
    matchId: str = "demo"


class JoinIn(BaseModel):
    code: Code


async def room_view(s, room: Room) -> dict[str, Any]:
    members = (
        await s.execute(select(func.count()).select_from(RoomMember).where(RoomMember.room_id == room.id))
    ).scalar_one()
    return {"code": room.code, "name": room.name, "matchId": room.match_id, "members": members}


@router.post("/rooms", **answers(A.OneRoom, 401, 404, 429, status=201))
async def create_room(body: RoomIn, user: CurrentUser) -> dict:
    if body.matchId not in runners:
        raise HTTPException(404, "No such match")
    await enforce(f"room:{user.id}", 10, 600, "Too many rooms. Try again in a few minutes")
    for _ in range(5):
        room = Room(
            code="".join(secrets.choice(ALPHABET) for _ in range(6)),
            name=body.name,
            match_id=body.matchId,
            owner_id=user.id,
        )
        async with WriteSession() as s:
            s.add(room)
            try:
                await s.flush()
                s.add(RoomMember(room_id=room.id, user_id=user.id))
                await s.commit()
                return {"room": await room_view(s, room)}
            except IntegrityError:
                continue
    raise HTTPException(503, "Could not make a room. Try again")


@router.post("/rooms/join", **answers(A.OneRoom, 401, 404, 429))
async def join_room(body: JoinIn, user: CurrentUser) -> dict:
    await enforce(f"join:{user.id}", 10, 60, "Too many tries. Wait a minute")  # codes must not be guessable by force
    async with WriteSession() as s:
        room = (await s.execute(select(Room).where(Room.code == body.code.upper()))).scalar_one_or_none()
        if not room:
            raise HTTPException(404, "No room has that code. Check it and try again")
        if not await s.get(RoomMember, (room.id, user.id)):
            s.add(RoomMember(room_id=room.id, user_id=user.id))
        await s.commit()
        return {"room": await room_view(s, room)}


@router.get("/rooms", **answers(A.Rooms, 401))
async def my_rooms(user: CurrentUser) -> dict:
    async with Session() as s:
        rooms = (
            (
                await s.execute(
                    select(Room).join(RoomMember, RoomMember.room_id == Room.id).where(RoomMember.user_id == user.id)
                )
            )
            .scalars()
            .all()
        )
        return {"rooms": [await room_view(s, r) for r in rooms]}


@router.delete("/rooms/{code}/membership", **answers(A.Ok, 401))
async def leave_room(code: Code, user: CurrentUser) -> dict:
    async with WriteSession() as s:
        room = (await s.execute(select(Room).where(Room.code == code.upper()))).scalar_one_or_none()
        member = await s.get(RoomMember, (room.id, user.id)) if room else None
        if member:
            await s.delete(member)
            await s.commit()
    return {"ok": True}
