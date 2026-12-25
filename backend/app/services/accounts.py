"""What a fan leaves behind, and how it goes away again: on request, or when nobody can use it any more."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from typing import Any, cast

from sqlalchemy import CursorResult, and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import limits
from ..config import settings
from ..db import BallCall, ChatMessage, Prediction, Room, RoomMember, User, WriteSession, now_ms

log = logging.getLogger("cricpulse")
HOUR = 3_600_000
PUBLIC_FOR, ROOM_FOR = (
    6 * HOUR,
    7 * 24 * HOUR,
)  # how long a message is on show: a match lasts ten minutes, a group of friends longer
AT_ONCE = 500


async def forget(s: AsyncSession, ids: Sequence[str]) -> None:
    """Delete these fans and all that is theirs. A room goes on without them if somebody else is in it."""
    other = (
        select(func.min(RoomMember.user_id))
        .where(RoomMember.room_id == Room.id, RoomMember.user_id.not_in(ids))
        .scalar_subquery()
    )
    await s.execute(
        update(Room)
        .where(Room.owner_id.in_(ids), other.is_not(None))
        .values(owner_id=other)
        .execution_options(synchronize_session=False)
    )
    empty = list((await s.execute(select(Room.id).where(Room.owner_id.in_(ids)))).scalars())
    await s.execute(delete(ChatMessage).where(or_(ChatMessage.user_id.in_(ids), ChatMessage.room_id.in_(empty))))
    await s.execute(delete(RoomMember).where(or_(RoomMember.user_id.in_(ids), RoomMember.room_id.in_(empty))))
    await s.execute(delete(Room).where(Room.id.in_(empty)))
    for table in (Prediction, BallCall):
        await s.execute(delete(table).where(table.user_id.in_(ids)))
    await s.execute(delete(User).where(User.id.in_(ids)))


async def tidy() -> tuple[int, int]:
    """Delete messages that are no longer shown, and guests whose sign-in has run out: nobody can get back into those."""
    now = now_ms()
    async with WriteSession() as s:
        shown = or_(
            and_(ChatMessage.room_id.is_(None), ChatMessage.created_at > now - PUBLIC_FOR),
            and_(ChatMessage.room_id.is_not(None), ChatMessage.created_at > now - ROOM_FOR),
        )
        old = await s.execute(delete(ChatMessage).where(~shown).execution_options(synchronize_session=False))
        messages = cast("CursorResult[Any]", old).rowcount
        await s.commit()
    async with WriteSession() as s:
        gone = list(
            (
                await s.execute(
                    select(User.id)
                    .where(User.email.is_(None), User.created_at < now - (settings.token_days + 1) * 24 * HOUR)
                    .limit(AT_ONCE)
                )
            ).scalars()
        )
        if gone:
            await forget(s, gone)
            await s.commit()
    return messages, len(gone)


async def run(every: float = 600) -> None:
    """On every server: a second one just finds nothing left to do."""
    while True:
        await asyncio.sleep(60)  # the first minute belongs to the match and the fans
        limits.forget_old()
        try:
            while sum(done := await tidy()):
                log.info("tidied up: %d old messages and %d guests whose sign-in had run out", *done)
                if done[1] < AT_ONCE:
                    break
        except Exception:
            log.exception("could not tidy up")
        await asyncio.sleep(every)
