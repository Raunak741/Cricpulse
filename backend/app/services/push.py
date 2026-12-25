"""Wicket alerts through the browser's push service. They reach a phone with the app closed."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from ..config import settings
from ..cricket.engine import Ball
from ..cricket.squads import TEAMS
from ..db import Kv, PushSub, Session, WriteSession

if TYPE_CHECKING:
    from .live import Runner

log = logging.getLogger("cricpulse.push")
# The endpoint comes from the browser, so it is only ever called if it is a real push service.
PUSH_HOSTS = (
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    "push.services.mozilla.com",
    "web.push.apple.com",
    "notify.windows.com",
)
_gate = asyncio.Semaphore(20)
_private = ""
public_key = ""


def allowed_endpoint(url: str) -> bool:
    try:
        u = urlsplit(url)
        return (
            u.scheme == "https"
            and u.port in (None, 443)
            and any(u.hostname == h or (u.hostname or "").endswith("." + h) for h in PUSH_HOSTS)
        )
    except ValueError:
        return False


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


async def setup() -> None:
    global _private, public_key
    _private = settings.vapid_private_key
    if not _private:
        async with Session() as s:
            row = await s.get(Kv, "vapid_private_key")
        if not row:
            fresh = _b64(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32, "big"))
            async with WriteSession() as s:
                s.add(Kv(key="vapid_private_key", value=fresh))
                try:
                    await s.commit()
                except IntegrityError:
                    pass  # another server got there first
            async with Session() as s:
                row = await s.get(Kv, "vapid_private_key")
        assert row
        _private = row.value
    number = int.from_bytes(base64.urlsafe_b64decode(_private + "=" * (-len(_private) % 4)), "big")
    public_key = _b64(
        ec.derive_private_key(number, ec.SECP256R1())
        .public_key()
        .public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    )


def _deliver(sub: PushSub, body: str) -> int:
    from pywebpush import (
        WebPushException,
        webpush,
    )  # takes a small server two seconds to load, so not before there is an alert

    try:
        webpush(
            {"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
            body,
            vapid_private_key=_private,
            vapid_claims={"sub": settings.vapid_subject},
            ttl=60,
            timeout=8,
        )
        return 201
    except WebPushException as e:
        return e.response.status_code if e.response is not None else 0


async def _send(sub: PushSub, body: str) -> None:
    async with _gate:
        status = await asyncio.to_thread(_deliver, sub, body)
    if status in (404, 410):
        async with WriteSession() as s:
            await s.execute(delete(PushSub).where(PushSub.endpoint == sub.endpoint))
            await s.commit()


async def on_ball(runner: Runner, ball: Ball) -> None:
    if ball["isWicket"]:
        async with Session() as s:
            subs = (
                (await s.execute(select(PushSub).where(PushSub.match_id == runner.id, PushSub.round == ball["round"])))
                .scalars()
                .all()
            )
        if subs:
            w, sc = ball["wicket"], ball["score"]
            body = json.dumps(
                {
                    "title": f"Wicket! {w['player']} {w['runs']} ({w['balls']})",
                    "body": f"{w['how']}. {TEAMS[ball['battingTeam']].name} {sc['runs']}/{sc['wickets']} after {sc['overs']} overs.",
                    "tag": f"{runner.id}-wicket",
                    "url": f"/?match={runner.id}",
                }
            )
            await asyncio.gather(*(_send(x, body) for x in subs))
    if ball["matchEnd"]:
        async with WriteSession() as s:
            await s.execute(delete(PushSub).where(PushSub.match_id == runner.id, PushSub.round <= ball["round"]))
            await s.commit()
