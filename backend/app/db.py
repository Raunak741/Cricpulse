"""Async engine and tables. SQLite out of the box, Postgres when DATABASE_URL says so.

A column that is added to a table later reaches older databases by itself (migrations.py), if it has a
server_default or may be NULL.
"""

from __future__ import annotations

import time
import uuid
from typing import Self

from sqlalchemy import BigInteger, Boolean, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .config import settings
from .door import door

IS_SQLITE = settings.database_url.startswith("sqlite")
engine = create_async_engine(
    settings.database_url,
    **(
        {"connect_args": {"timeout": 15}} if IS_SQLITE else {"pool_size": 10, "max_overflow": 10, "pool_pre_ping": True}
    ),
)

if IS_SQLITE:

    @event.listens_for(engine.sync_engine, "connect")
    def _connect(dbapi, _):
        dbapi.isolation_level = None  # we emit BEGIN ourselves, below
        cur = dbapi.cursor()
        for pragma in ("journal_mode=WAL", "synchronous=NORMAL", "busy_timeout=15000", "foreign_keys=ON"):
            cur.execute(f"PRAGMA {pragma}")
        cur.close()

    @event.listens_for(engine.sync_engine, "begin")
    def _begin(conn):
        # Writers take the write lock up front: check-then-insert is then atomic,
        # which is what SELECT ... FOR UPDATE gives us on Postgres.
        conn.exec_driver_sql("BEGIN IMMEDIATE" if conn.get_execution_options().get("writes") else "BEGIN")


class Patient(AsyncSession):
    """Does not begin while a ball is on its way. The ball needs the database five times, and each time it would have to
    stand in line behind every request that has work to do."""

    async def __aenter__(self) -> Self:
        await door.after_the_ball()
        return await super().__aenter__()


_writes = engine.execution_options(writes=True)
Session = async_sessionmaker(engine, class_=Patient, expire_on_commit=False)
WriteSession = async_sessionmaker(_writes, class_=Patient, expire_on_commit=False)
BallSession = async_sessionmaker(_writes, expire_on_commit=False)  # for the ball itself


def now_ms() -> int:
    return time.time_ns() // 1_000_000


def new_id() -> str:
    return uuid.uuid4().hex


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str | None] = mapped_column(String(254), unique=True)  # guests have none
    name: Mapped[str] = mapped_column(String(40))
    password_hash: Mapped[str | None] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(10), default="fan")
    sign_in: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0"
    )  # tokens carry it. Raising it ends every sign-in made so far
    recovery_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[int] = mapped_column(BigInteger, default=now_ms)


class Match(Base):
    __tablename__ = "matches"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    last_seq: Mapped[int] = mapped_column(Integer, default=0)
    # The only over fans may predict. Moves in the same transaction as the ball that locks it.
    open_round: Mapped[int] = mapped_column(Integer, default=1)
    open_innings: Mapped[int] = mapped_column(Integer, default=1)
    open_over: Mapped[int] = mapped_column(Integer, default=1)
    # Lease: exactly one server bowls each match.
    leader_id: Mapped[str | None] = mapped_column(String(32))
    leader_until: Mapped[float] = mapped_column(Float, default=0)
    speed: Mapped[float] = mapped_column(Float, default=1)


class BallRow(Base):
    __tablename__ = "balls"
    match_id: Mapped[str] = mapped_column(ForeignKey("matches.id"), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    round: Mapped[int] = mapped_column(Integer)
    innings: Mapped[int] = mapped_column(Integer)
    over: Mapped[int] = mapped_column(Integer)
    payload: Mapped[str] = mapped_column(Text)
    commentary: Mapped[str | None] = mapped_column(Text)
    commentary_source: Mapped[str | None] = mapped_column(String(10))


class RoundResult(Base):
    __tablename__ = "round_results"
    match_id: Mapped[str] = mapped_column(ForeignKey("matches.id"), primary_key=True)
    round: Mapped[int] = mapped_column(Integer, primary_key=True)
    payload: Mapped[str] = mapped_column(Text)


class InningsSummary(Base):
    __tablename__ = "innings_summaries"
    match_id: Mapped[str] = mapped_column(ForeignKey("matches.id"), primary_key=True)
    round: Mapped[int] = mapped_column(Integer, primary_key=True)
    innings: Mapped[int] = mapped_column(Integer, primary_key=True)
    payload: Mapped[str] = mapped_column(Text)


class Prediction(Base):
    __tablename__ = "predictions"
    __table_args__ = (
        UniqueConstraint("user_id", "match_id", "round", "innings", "over", name="one_prediction_per_over"),
        Index("ix_predictions_over", "match_id", "round", "innings", "over"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    match_id: Mapped[str] = mapped_column(ForeignKey("matches.id"))
    round: Mapped[int] = mapped_column(Integer)
    innings: Mapped[int] = mapped_column(Integer)
    over: Mapped[int] = mapped_column(Integer)
    bucket: Mapped[str] = mapped_column(String(5))
    status: Mapped[str] = mapped_column(String(8), default="open")  # open, settled, void
    points: Mapped[int] = mapped_column(Integer, default=0)
    runs: Mapped[int | None] = mapped_column(Integer)
    # What the model said about the same over, and what that was worth. Kept beside the fan's pick, so that the two are
    # only ever compared on overs that both played.
    model_bucket: Mapped[str | None] = mapped_column(String(5))
    model_points: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[int] = mapped_column(BigInteger, default=now_ms)


class BallCall(Base):
    """The quick game: call the very next ball. Scored apart from over predictions."""

    __tablename__ = "ball_calls"
    __table_args__ = (
        UniqueConstraint("user_id", "match_id", "seq", name="one_call_per_ball"),
        Index("ix_ball_calls_seq", "match_id", "seq"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    match_id: Mapped[str] = mapped_column(ForeignKey("matches.id"))
    seq: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(8), default="open")
    points: Mapped[int] = mapped_column(Integer, default=0)


class Room(Base):
    __tablename__ = "rooms"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    code: Mapped[str] = mapped_column(String(6), unique=True)
    name: Mapped[str] = mapped_column(String(40))
    match_id: Mapped[str] = mapped_column(ForeignKey("matches.id"))
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"))


class RoomMember(Base):
    __tablename__ = "room_members"
    room_id: Mapped[str] = mapped_column(ForeignKey("rooms.id"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (Index("ix_chat_match", "match_id", "room_id", "id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[str] = mapped_column(ForeignKey("matches.id"))
    room_id: Mapped[str | None] = mapped_column(ForeignKey("rooms.id"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(40))
    text: Mapped[str] = mapped_column(String(300))
    removed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[int] = mapped_column(BigInteger, default=now_ms)


class PushSub(Base):
    """Wicket alerts for one round of one match. Dropped when that round ends."""

    __tablename__ = "push_subs"
    endpoint: Mapped[str] = mapped_column(String(600), primary_key=True)
    match_id: Mapped[str] = mapped_column(ForeignKey("matches.id"), primary_key=True)
    round: Mapped[int] = mapped_column(Integer)
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))


class Kv(Base):
    __tablename__ = "kv"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
