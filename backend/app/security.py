from __future__ import annotations

import asyncio
import re
import time
from typing import Annotated

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request

from .config import settings
from .db import Session, User

EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s.]+(\.[^@\s.]+)+$")
_hasher = PasswordHasher(time_cost=2, memory_cost=19_456, parallelism=1)  # OWASP minimum for Argon2id
_slots = asyncio.Semaphore(2)  # hashing is CPU-heavy: never let a sign-up rush starve the live feed
_DUMMY = _hasher.hash("no such account")


async def hash_password(password: str) -> str:
    async with _slots:
        return await asyncio.to_thread(_hasher.hash, password)


async def check_password(hashed: str | None, password: str) -> bool:
    """Takes the same time whether or not the account exists."""
    def check() -> bool:
        try:
            return _hasher.verify(hashed or _DUMMY, password) and hashed is not None
        except (VerifyMismatchError, InvalidHashError):
            return False
    async with _slots:
        return await asyncio.to_thread(check)


def make_token(user: User) -> str:
    now = int(time.time())
    return jwt.encode({"sub": user.id, "iat": now, "exp": now + settings.token_days * 86_400}, settings.jwt_secret, "HS256")


async def user_from_token(token: str) -> User | None:
    try:
        sub = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"], options={"require": ["exp", "sub"]})["sub"]
    except jwt.PyJWTError:
        return None
    async with Session() as s:
        return await s.get(User, sub)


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
