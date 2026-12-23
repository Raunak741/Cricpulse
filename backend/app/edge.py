"""The outermost layer: the door, and for plain HTTP a size limit, safety headers, and an answer even when our code fails."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable

from fastapi import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .door import door

log = logging.getLogger("cricpulse")
MAX_BODY = 32 * 1024  # the largest thing anyone sends us is a push subscription, under 1 KB
ALWAYS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"same-origin"),
    (b"x-app", b"cricpulse"),  # tells our pages from the one a host shows while it wakes us up (frontend/public/sw.js)
    (b"permissions-policy", b"microphone=(self), camera=(), geolocation=(), payment=()"),
]


class Edge:
    def __init__(self, app: ASGIApp, page_headers: Callable[[str], list[tuple[bytes, bytes]]]) -> None:
        self.app, self.page_headers = app, page_headers

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "lifespan":
            await door.enter()
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        started, size = False, 0

        async def limited() -> Message:
            nonlocal size
            m = await receive()
            size += len(m.get("body", b""))
            if size > MAX_BODY:
                raise HTTPException(413, "That is too large")
            return m

        async def dressed(m: Message) -> None:
            nonlocal started
            if m["type"] == "http.response.start":
                started = True
                have = {k.lower() for k, _ in m["headers"]}
                extra = [*ALWAYS, *self.page_headers(scope["path"])]
                if headers.get(b"x-forwarded-proto") == b"https" or scope["scheme"] == "https":
                    extra.append((b"strict-transport-security", b"max-age=31536000"))
                own = [
                    h for h in m["headers"] if h != (b"content-encoding", b"identity")
                ]  # "do not gzip this", said to our own middleware
                m = {**m, "headers": [*own, *((k, v) for k, v in extra if k not in have)]}
            await send(m)

        async def refuse(status: int, text: str) -> None:
            body = json.dumps({"error": text}).encode()
            await dressed(
                {
                    "type": "http.response.start",
                    "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
                }
            )
            await dressed({"type": "http.response.body", "body": body})

        said = headers.get(b"content-length", b"0")
        if not said.isdigit() or int(said) > MAX_BODY:
            return await refuse(413, "That is too large")
        try:
            await self.app(scope, limited, dressed)
        except Exception:
            # Answered here and not passed on: uvicorn would close the connection, and a proxy that was
            # about to reuse it would show the next visitor a 502.
            log.exception("%s %s failed", scope["method"], scope["path"])
            if not started:
                await refuse(500, "Something went wrong on our side. Try again")
