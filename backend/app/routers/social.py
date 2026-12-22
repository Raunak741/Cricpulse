"""Fan chat and private rooms."""
from __future__ import annotations

import secrets
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..db import ChatMessage, Room, RoomMember, Session, WriteSession
from ..limits import enforce
from ..security import AdminUser, CurrentUser, OptionalUser
from ..services import moderation
from ..services.live import runners
from .auth import Name
from .matches import LiveMatch, member_room

router = APIRouter(prefix="/api", tags=["chat and rooms"])
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I/L: codes get read aloud


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    room: str | None = Field(None, max_length=6)


def message(m: ChatMessage, room: str | None) -> dict[str, Any]:
    return {"id": m.id, "userId": m.user_id, "name": m.name, "text": m.text, "at": m.created_at, "room": room}


@router.post("/matches/{match_id}/chat", status_code=201)
async def send(r: LiveMatch, body: ChatIn, user: CurrentUser) -> dict:
    text = " ".join(body.text.split())
    if not text:
        raise HTTPException(422, "Write a message first")
    await enforce(f"chat:{user.id}", 5, 10, "You can send 5 messages every 10 seconds. Give it a moment")
    room = await member_room(body.room, user, r.id) if body.room else None
    allowed, _ = await moderation.check(text)
    if not allowed:
        raise HTTPException(422, "Not sent. Keep it friendly: no abuse, threats or slurs")
    m = ChatMessage(match_id=r.id, room_id=room.id if room else None, user_id=user.id, name=user.name, text=text)
    async with WriteSession() as s:
        s.add(m)
        await s.commit()
    out = message(m, room.code if room else None)
    await r.publish({"type": "chat", "message": out}, room.id if room else None)
    return {"message": out}


@router.get("/matches/{match_id}/chat")
async def history(r: LiveMatch, user: OptionalUser, room: str | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 50) -> dict:
    rm = await member_room(room, user, r.id) if room else None
    async with Session() as s:
        rows = (await s.execute(select(ChatMessage).where(ChatMessage.match_id == r.id, ChatMessage.room_id == (rm.id if rm else None), ChatMessage.removed.is_(False))
                                .order_by(ChatMessage.id.desc()).limit(limit))).scalars().all()
    # Rechecked on the way out: when the rules learn something new, it applies to old messages too.
    return {"messages": [message(m, rm.code if rm else None) for m in reversed(rows) if not moderation.blocked_by_rules(m.text)]}


@router.delete("/matches/{match_id}/chat/{message_id}")
async def remove(r: LiveMatch, message_id: int, admin: AdminUser) -> dict:
    async with WriteSession() as s:
        m = await s.get(ChatMessage, message_id)
        if not m or m.match_id != r.id:
            raise HTTPException(404, "No such message")
        m.removed = True
        room_id = m.room_id
        await s.commit()
    await r.publish({"type": "chat_removed", "id": message_id}, room_id)
    return {"ok": True}


class RoomIn(BaseModel):
    name: Name
    matchId: str = "demo"


class JoinIn(BaseModel):
    code: str = Field(min_length=6, max_length=6)


async def room_view(s, room: Room) -> dict[str, Any]:
    members = (await s.execute(select(func.count()).select_from(RoomMember).where(RoomMember.room_id == room.id))).scalar_one()
    return {"code": room.code, "name": room.name, "matchId": room.match_id, "members": members}


@router.post("/rooms", status_code=201)
async def create_room(body: RoomIn, user: CurrentUser) -> dict:
    if body.matchId not in runners:
        raise HTTPException(404, "No such match")
    await enforce(f"room:{user.id}", 10, 600, "Too many rooms. Try again in a few minutes")
    for _ in range(5):
        room = Room(code="".join(secrets.choice(ALPHABET) for _ in range(6)), name=body.name, match_id=body.matchId, owner_id=user.id)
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


@router.post("/rooms/join")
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


@router.get("/rooms")
async def my_rooms(user: CurrentUser) -> dict:
    async with Session() as s:
        rooms = (await s.execute(select(Room).join(RoomMember, RoomMember.room_id == Room.id).where(RoomMember.user_id == user.id))).scalars().all()
        return {"rooms": [await room_view(s, r) for r in rooms]}


@router.delete("/rooms/{code}/membership")
async def leave_room(code: str, user: CurrentUser) -> dict:
    async with WriteSession() as s:
        room = (await s.execute(select(Room).where(Room.code == code.upper()))).scalar_one_or_none()
        member = room and await s.get(RoomMember, (room.id, user.id))
        if member:
            await s.delete(member)
            await s.commit()
    return {"ok": True}
