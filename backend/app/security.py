from __future__ import annotations

import asyncio
import contextlib
import os
import re
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request

from .config import settings
from .db import Session, User
from .door import door

EMAIL = re.compile(r"[^@\s\x00-\x20\x7f]{1,64}@[^@\s.\x00-\x20\x7f]+(\.[^@\s.\x00-\x20\x7f]+)+")
# Of the settings for Argon2id that OWASP calls equally strong, the one with the least memory. It is also the fastest, by
# a quarter: 50 people who sign up at once wait for each other. An older hash carries its own settings and stays valid.
_hasher = PasswordHasher(time_cost=5, memory_cost=7_168, parallelism=1)
_DUMMY = _hasher.hash("no such account")


def _step_back() -> None:
    """Linux sets the priority per thread. Elsewhere this does nothing."""
    if sys.platform == "linux":
        with contextlib.suppress(OSError):
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 15)


_hashing = ThreadPoolExecutor(1, thread_name_prefix="hash", initializer=_step_back)


_turn = asyncio.Lock()


async def _slowly(work: Callable[..., Any], *args: Any) -> Any:
    """Hashing is pure CPU, by design. On a small server a rush of sign-ups would hold up the balls, so it is done one at
    a time (two at once are no faster on one processor), at low priority, and none begins while a ball is on its way."""
    async with _turn:
        await door.after_the_ball()
        return await asyncio.get_running_loop().run_in_executor(_hashing, work, *args)


async def hash_password(password: str) -> str:
    return await _slowly(_hasher.hash, password)


async def check_password(hashed: str | None, password: str) -> bool:
    """Takes the same time whether or not the account exists."""

    def check() -> bool:
        try:
            return _hasher.verify(hashed or _DUMMY, password) and hashed is not None
        except (VerifyMismatchError, InvalidHashError):
            return False

    return await _slowly(check)


def make_token(user: User) -> str:
    now = int(time.time())
    return jwt.encode(
        {"sub": user.id, "n": user.sign_in, "iat": now, "exp": now + settings.token_days * 86_400},
        settings.jwt_secret,
        "HS256",
    )


async def user_from_token(token: str) -> User | None:
    try:
        said = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"], options={"require": ["exp", "sub"]})
    except jwt.PyJWTError:
        return None
    async with Session() as s:
        user = await s.get(User, said["sub"])
    return (
        user if user and user.sign_in == said.get("n", 0) else None
    )  # "sign out everywhere" and a new password raise the number


async def optional_user(request: Request) -> User | None:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return await user_from_token(token.strip()) if scheme.lower() == "bearer" and token else None


async def current_user(user: Annotated[User | None, Depends(optional_user)]) -> User:
    if not user:
        raise HTTPException(401, "Sign in first", headers={"WWW-Authenticate": "Bearer"})
    return user


async def admin_user(user: Annotated[User, Depends(current_user)]) -> User:
    # The role comes from the database on every request, never from the token.
    if user.role != "admin":
        raise HTTPException(403, "Only an admin can do this")
    return user


def public_user(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "guest": u.email is None}


OptionalUser = Annotated[User | None, Depends(optional_user)]
CurrentUser = Annotated[User, Depends(current_user)]
AdminUser = Annotated[User, Depends(admin_user)]
