"""Over predictions (the scored game) and ball calls (the quick one)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from ..config import settings
from ..cricket.engine import Ball, bucket_for
from ..cricket.forecast import BUCKETS, points_for
from ..cricket.squads import FIXTURES
from ..db import BallCall, Match, Prediction, RoomMember, Session, User, WriteSession, now_ms

CALL_POINTS = {"dot": 15, "runs": 20, "boundary": 35, "wicket": 60}


def call_for(ball: Ball) -> str:
    if ball["isWicket"]:
        return "wicket"
    if ball["isFour"] or ball["isSix"]:
        return "boundary"
    return "runs" if ball["runs"] else "dot"


async def place(
    user: User, match_id: str, innings: int, over: int, bucket: str, model: Callable[[int], str]
) -> dict[str, Any]:
    """The match row says which over is open. Reading it under a lock means the ball
    that starts the over and a last-moment prediction can never both succeed.
    `model` gives the model's pick for this over in a round. It was fixed when the over opened."""
    async with WriteSession() as s:
        m = (await s.execute(select(Match).where(Match.id == match_id).with_for_update(read=True))).scalar_one()
        if (innings, over) != (m.open_innings, m.open_over):
            raise HTTPException(
                409, f"That over is locked or not open yet. Open now: innings {m.open_innings}, over {m.open_over}"
            )
        p = Prediction(
            user_id=user.id,
            match_id=match_id,
            round=m.open_round,
            innings=innings,
            over=over,
            bucket=bucket,
            model_bucket=model(m.open_round),
        )
        s.add(p)
        try:
            await s.commit()
        except IntegrityError:
            raise HTTPException(409, f"You have already predicted over {over}") from None
    return as_dict(p)


async def place_call(user: User, match_id: str, outcome: str) -> dict[str, Any]:
    async with WriteSession() as s:
        m = (await s.execute(select(Match).where(Match.id == match_id).with_for_update(read=True))).scalar_one()
        c = BallCall(user_id=user.id, match_id=match_id, seq=m.last_seq + 1, outcome=outcome)
        s.add(c)
        try:
            await s.commit()
        except IntegrityError:
            raise HTTPException(409, "You have already called this ball") from None
    return {"seq": c.seq, "outcome": c.outcome, "status": c.status}


async def settle(s, ball: Ball) -> None:
    """Runs inside the transaction that stores `ball`, so points are awarded exactly once."""
    where_round = (
        Prediction.match_id == ball["matchId"],
        Prediction.round == ball["round"],
        Prediction.innings == ball["innings"],
        Prediction.status == "open",
    )
    if ball["overEnd"]:
        actual = bucket_for(ball["overRuns"])
        await s.execute(
            update(Prediction)
            .where(*where_round, Prediction.over == ball["over"])
            .values(
                status="settled",
                runs=ball["overRuns"],
                points=case(worth := {b: points_for(b, actual) for b in BUCKETS}, value=Prediction.bucket, else_=0),
                model_points=case(worth, value=Prediction.model_bucket, else_=0),
            )
        )
    if ball["inningsEnd"]:
        await s.execute(update(Prediction).where(*where_round, Prediction.over > ball["over"]).values(status="void"))
    actual_call = call_for(ball)
    await s.execute(
        update(BallCall)
        .where(BallCall.match_id == ball["matchId"], BallCall.seq == ball["seq"])
        .values(status="settled", points=case((BallCall.outcome == actual_call, CALL_POINTS[actual_call]), else_=0))
    )


async def leaderboard(
    match_id: str,
    *,
    game: str = "overs",
    round_no: int | None = None,
    room_id: str | None = None,
    limit: int = 100,
    user_id: str | None = None,
) -> list[dict[str, Any]]:
    """Joining as a guest takes one tap, so the public table would fill up with names nobody uses any more.
    A guest who has not played for 12 hours is left out until the next go. Fans with an account always count, but not
    one with an address at example.com. Nobody can have such an address: that is a test, and it is treated as a guest."""
    t = Prediction if game == "overs" else BallCall
    if game == "overs":
        lately = func.max(Prediction.created_at) > now_ms() - settings.guests_for * 1000
    else:  # a call has no time, but its ball has a number, and balls come at a steady pace
        interval = next(f.interval for f in FIXTURES if f.id == match_id)
        lately = func.max(BallCall.seq) > select(Match.last_seq).where(Match.id == match_id).scalar_subquery() - int(
            settings.guests_for / interval
        )
    correct = func.sum(case((t.points == 10 if game == "overs" else t.points > 0, 1), else_=0))
    where = [t.match_id == match_id, t.status == "settled"]
    if round_no is not None and game == "overs":
        where.append(Prediction.round == round_no)
    if room_id:
        where.append(t.user_id.in_(select(RoomMember.user_id).where(RoomMember.room_id == room_id)))
    totals = (
        select(
            t.user_id,
            func.sum(t.points).label("points"),
            func.count().label("played"),
            correct.label("correct"),
            func.min(t.id).label("since"),
            lately.label("lately"),
        )
        .where(*where)
        .group_by(t.user_id)
        .subquery()
    )
    ranked = select(
        totals, User.name, func.rank().over(order_by=(totals.c.points.desc(), totals.c.correct.desc())).label("rank")
    ).join(User, User.id == totals.c.user_id)
    if not room_id:  # friends in a private room see each other for good
        regular = and_(User.password_hash.is_not(None), User.email.not_like("%@example.com"))
        ranked = ranked.where(or_(regular, totals.c.lately, User.id == user_id))
    ranked = ranked.subquery()
    q = select(ranked).order_by(ranked.c.rank, ranked.c.since)
    q = q.where(ranked.c.user_id == user_id) if user_id else q.limit(limit)
    async with Session() as s:
        rows = (await s.execute(q)).all()
        ids = [r.user_id for r in rows]
        recent = (
            (
                await s.execute(
                    select(t.user_id, t.points).where(*where, t.user_id.in_(ids)).order_by(t.id.desc()).limit(5000)
                )
            ).all()
            if ids
            else []
        )
    streaks, broken = dict.fromkeys(ids, 0), set()
    for uid, pts in recent:
        if uid in broken:
            continue
        if (pts == 10) if game == "overs" else (pts > 0):
            streaks[uid] += 1
        else:
            broken.add(uid)
    return [
        {
            "rank": r.rank,
            "userId": r.user_id,
            "name": r.name,
            "points": int(r.points),
            "played": r.played,
            "correct": int(r.correct),
            "accuracy": round(100 * int(r.correct) / r.played),
            "streak": streaks[r.user_id],
        }
        for r in rows
    ]


async def mine(user_id: str, match_id: str, limit: int = 30) -> list[dict[str, Any]]:
    async with Session() as s:
        rows = (
            (
                await s.execute(
                    select(Prediction)
                    .where(Prediction.user_id == user_id, Prediction.match_id == match_id)
                    .order_by(Prediction.id.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
    return [as_dict(p) for p in rows]


async def versus(user_id: str, match_id: str) -> dict[str, int] | None:
    """A fan against the model, on the overs that both predicted. All time, not only this match."""
    async with Session() as s:
        overs, you, model = (
            await s.execute(
                select(func.count(), func.sum(Prediction.points), func.sum(Prediction.model_points)).where(
                    Prediction.user_id == user_id,
                    Prediction.match_id == match_id,
                    Prediction.status == "settled",
                    Prediction.model_bucket.is_not(None),
                )
            )
        ).one()
    return {"overs": overs, "you": int(you), "model": int(model)} if overs else None


def as_dict(p: Prediction) -> dict[str, Any]:
    return {
        "id": p.id,
        "round": p.round,
        "innings": p.innings,
        "over": p.over,
        "bucket": p.bucket,
        "status": p.status,
        "points": p.points,
        "runs": p.runs,
        "model": p.model_bucket,
        "modelPoints": p.model_points,
    }
