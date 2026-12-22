from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from pydantic import AfterValidator, BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..db import Session, User, WriteSession
from ..limits import client_ip, enforce, forgive
from ..security import EMAIL, CurrentUser, check_password, hash_password, make_token, public_user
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


class Signup(BaseModel):
    # Unknown fields, "role" among them, are ignored. Admins are only made by the server.
    email: Email
    password: str = Field(min_length=6, max_length=128)
    name: Name


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


class Guest(BaseModel):
    name: Name


def session_for(user: User) -> dict:
    return {"token": make_token(user), "user": public_user(user)}


@router.post("/signup", status_code=201)
async def signup(body: Signup, request: Request) -> dict:
    await enforce(f"signup:{client_ip(request)}", 200, 600, "Too many sign-ups from here. Try again in a few minutes")
    user = User(email=body.email, name=body.name, password_hash=await hash_password(body.password))
    async with WriteSession() as s:
        s.add(user)
        try:
            await s.commit()
        except IntegrityError:
            raise HTTPException(409, "An account with this email already exists. Log in instead") from None
    return session_for(user)


@router.post("/login")
async def login(body: Login, request: Request) -> dict:
    email, busy = clean(body.email).lower(), "Too many attempts. Try again in a few minutes"
    # Only wrong passwords count. Per address and account, and per account from anywhere, for guesses spread over many addresses.
    limits = [(f"login:{client_ip(request)}:{email}", 10, 300), (f"login:{email}", 100, 3600)]
    tickets = [(key, await enforce(key, n, window, busy)) for key, n, window in limits]
    async with Session() as s:
        user = (await s.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if not await check_password(user.password_hash if user else None, body.password):
        raise HTTPException(401, "Email or password is wrong")
    for key, ticket in tickets:
        await forgive(key, ticket)
    return session_for(user)


@router.post("/guest", status_code=201)
async def guest(body: Guest, request: Request) -> dict:
    """Play with just a display name. A normal fan account that lives as long as its token."""
    await enforce(f"signup:{client_ip(request)}", 200, 600, "Too many sign-ups from here. Try again in a few minutes")
    user = User(name=body.name)
    async with WriteSession() as s:
        s.add(user)
        await s.commit()
    return session_for(user)


@router.get("/me")
async def me(user: CurrentUser) -> dict:
    return {"user": public_user(user)}
