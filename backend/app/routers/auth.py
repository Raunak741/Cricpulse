from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import AfterValidator, BaseModel, Field, StringConstraints
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from ..answers import Me, Ok, RecoveryCode, SignedIn, answers
from ..db import ChatMessage, Session, User, WriteSession
from ..limits import client_ip, enforce, forgive
from ..security import EMAIL, CurrentUser, OptionalUser, check_password, hash_password, make_token, public_user
from ..services.accounts import forget
from ..services.live import runners
from ..services.moderation import blocked_by_rules
from ..text import clean

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _email(v: str) -> str:
    v = v.strip().lower()
    if len(v) > 254 or not EMAIL.fullmatch(v):
        raise ValueError("Enter a valid email address")
    return v


def _name(v: str) -> str:
    v = clean(v)
    if not v:
        raise ValueError("Enter a name")
    if blocked_by_rules(v):
        raise ValueError("Choose a different name")
    return v


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40), AfterValidator(_name)]
Email = Annotated[str, AfterValidator(_email)]


GoodPassword = Annotated[str, Field(min_length=6, max_length=128)]


class Signup(BaseModel):
    # Unknown fields, "role" among them, are ignored. Admins are only made by the server.
    email: Email
    password: GoodPassword
    name: Name


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


class Guest(BaseModel):
    name: Name


class Password(BaseModel):
    password: str = Field(max_length=128)


class NewPassword(Password):
    newPassword: GoodPassword


class Recover(BaseModel):
    email: str = Field(max_length=254)
    code: str = Field(max_length=40)
    newPassword: GoodPassword


class Leave(BaseModel):
    password: str = Field("", max_length=128)  # guests have none


def session_for(user: User) -> dict:
    return {"token": make_token(user), "user": public_user(user)}


BUSY = "Too many attempts. Try again in a few minutes"


async def guess(request: Request, email: str) -> list[tuple[str, tuple[str, float]]]:
    """Counts a try to get into this account: per address, and from anywhere, for guesses spread over many addresses.
    `forgive` takes back what is returned here, so that only wrong ones count."""
    limits = [(f"login:{client_ip(request)}:{email}", 10, 300), (f"login:{email}", 100, 3600)]
    return [(key, await enforce(key, n, window, BUSY)) for key, n, window in limits]


async def prove(request: Request, user: User, password: str) -> None:
    """Whoever changes or deletes an account has to know its password: a phone left on a table is not enough."""
    if user.role == "admin":
        raise HTTPException(409, "The admin account comes from the server's settings and cannot be changed here")
    if user.password_hash is None:
        raise HTTPException(409, "This is a guest account. Sign up first")
    tickets = await guess(request, user.email or user.id)
    if not await check_password(user.password_hash, password):
        raise HTTPException(403, "That is not your password")
    for key, ticket in tickets:
        await forgive(key, ticket)


async def change(user_id: str, **new: Any) -> User:
    """Change the account and end every sign-in made before."""
    async with WriteSession() as s:
        user = (await s.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one()
        for field, value in new.items():
            setattr(user, field, value)
        user.sign_in += 1
        await s.commit()
    return user


@router.post("/signup", **answers(SignedIn, 409, 429, status=201))
async def signup(body: Signup, request: Request, me: OptionalUser) -> dict:
    """A new account. With a guest's token, the guest becomes the account and keeps the points."""
    await enforce(f"signup:{client_ip(request)}", 500, 600, "Too many sign-ups from here. Try again in a few minutes")
    hashed = await hash_password(body.password)
    async with WriteSession() as s:
        user = await s.get(User, me.id) if me and me.email is None else None
        if user is None:
            s.add(user := User())
        user.email, user.name, user.password_hash = body.email, body.name, hashed
        try:
            await s.commit()
        except IntegrityError:
            raise HTTPException(409, "An account with this email already exists. Log in instead") from None
    return session_for(user)


@router.post("/login", **answers(SignedIn, 401, 429))
async def login(body: Login, request: Request) -> dict:
    email = clean(body.email).lower()
    tickets = await guess(request, email)
    async with Session() as s:
        user = (await s.execute(select(User).where(User.email == email))).scalar_one_or_none()
    right = await check_password(
        user.password_hash if user else None, body.password
    )  # also for nobody: it takes as long
    if not user or not right:
        raise HTTPException(401, "Email or password is wrong")
    for key, ticket in tickets:
        await forgive(key, ticket)
    return session_for(user)


@router.post("/guest", **answers(SignedIn, 429, status=201))
async def guest(body: Guest, request: Request) -> dict:
    """Play with just a display name. A normal fan account that lives as long as its token."""
    await enforce(f"signup:{client_ip(request)}", 500, 600, "Too many sign-ups from here. Try again in a few minutes")
    user = User(name=body.name)
    async with WriteSession() as s:
        s.add(user)
        await s.commit()
    return session_for(user)


@router.get("/me", **answers(Me, 401))
async def me(user: CurrentUser) -> dict:
    return {"user": public_user(user)}


# ---- looking after an account ----------------------------------------------------
@router.post("/password", **answers(SignedIn, 401, 403, 409, 429))
async def new_password(body: NewPassword, user: CurrentUser, request: Request) -> dict:
    """Ends every other sign-in as well: whoever changes a password often does so because somebody else knows it."""
    await prove(request, user, body.password)
    return session_for(await change(user.id, password_hash=await hash_password(body.newPassword)))


@router.post("/sign-out-everywhere", **answers(SignedIn, 401))
async def sign_out_everywhere(user: CurrentUser) -> dict:
    """Every sign-in made so far stops working. The answer holds a new one for this device."""
    return session_for(await change(user.id))


CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I/L


def _code_hash(code: str) -> str:
    """A code has 79 random bits, so unlike a password it needs no slow hash."""
    return hashlib.sha256(re.sub(r"[^A-Z0-9]", "", code.upper()).encode()).hexdigest()


@router.post("/recovery-code", **answers(RecoveryCode, 401, 403, 409, 429))
async def recovery_code(body: Password, user: CurrentUser, request: Request) -> dict:
    """The app sends no e-mail, so this is the way back in for somebody who forgets the password. Shown once, kept as a hash."""
    await prove(request, user, body.password)
    code = "-".join("".join(secrets.choice(CODE_LETTERS) for _ in range(4)) for _ in range(4))
    async with WriteSession() as s:
        await s.execute(update(User).where(User.id == user.id).values(recovery_hash=_code_hash(code)))
        await s.commit()
    return {"code": code}


@router.post("/recover", **answers(SignedIn, 401, 429))
async def recover(body: Recover, request: Request) -> dict:
    """A new password for a recovery code, which works once."""
    email = clean(body.email).lower()
    tickets = await guess(request, email)
    async with Session() as s:
        user = (await s.execute(select(User).where(User.email == email))).scalar_one_or_none()
    right = hmac.compare_digest(_code_hash(body.code), (user and user.recovery_hash) or "no code")
    if not user or not right:
        raise HTTPException(401, "Email or recovery code is wrong")
    for key, ticket in tickets:
        await forgive(key, ticket)
    return session_for(await change(user.id, password_hash=await hash_password(body.newPassword), recovery_hash=None))


@router.post("/delete-account", **answers(Ok, 401, 403, 409, 429))
async def delete_account(body: Leave, user: CurrentUser, request: Request) -> dict:
    """The account and everything that belongs to it, for good."""
    if user.email is not None:
        await prove(request, user, body.password)
    async with WriteSession() as s:
        on_screen = (
            await s.execute(
                select(ChatMessage.match_id, ChatMessage.room_id, ChatMessage.id)
                .where(ChatMessage.user_id == user.id, ChatMessage.removed.is_(False))
                .order_by(ChatMessage.id.desc())
                .limit(100)
            )
        ).all()
        await forget(s, [user.id])
        await s.commit()
    for match_id, room_id, message_id in on_screen:
        if match_id in runners:
            await runners[match_id].publish({"type": "chat_removed", "id": message_id}, room_id)
    return {"ok": True}
