from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .. import answers as A
from ..answers import answers
from ..cricket.engine import Innings, overs_text, run_rate, strike_rate
from ..cricket.simulator import FORCED
from ..cricket.squads import TEAMS
from ..db import IS_SQLITE, PushSub, Room, RoomMember, Session, WriteSession
from ..limits import client_ip, enforce
from ..security import AdminUser, CurrentUser, OptionalUser
from ..services import ask as ask_service
from ..services import facts, predictions, presence, push
from ..services.live import Runner, recent_results, runners
from ..services.real_scores import real_scores
from ..text import clean

router = APIRouter(prefix="/api/matches", tags=["matches"])


def get_runner(match_id: str) -> Runner:
    if match_id not in runners:
        raise HTTPException(404, "No such match")
    return runners[match_id]


LiveMatch = Annotated[Runner, Depends(get_runner)]


def summary(r: Runner) -> dict[str, Any]:
    st = r.state
    return {
        "id": r.id,
        "status": "live",
        "simulated": True,
        "format": "T20",
        "venue": r.fixture.venue,
        "home": r.fixture.home,
        "away": r.fixture.away,
        "teams": {c: {"code": c, "name": TEAMS[c].name} for c in (r.fixture.home, r.fixture.away)},
        "round": st.round,
        "innings": st.current.number,
        "battingTeam": st.current.batting,
        "bowlingTeam": st.current.bowling,
        "score": st.score(),
        "win": st.balls[-1]["win"] if st.balls else None,
        "result": st.result,
        "scores": [
            {
                "battingTeam": i.batting,
                "runs": i.runs,
                "wickets": i.wickets,
                "balls": i.balls,
                "overs": overs_text(i.balls),
            }
            for i in st.innings
        ],
        "roundStartSeq": r.round_starts.get(st.round, r.log.last + 1),
        "lastSeq": r.log.last,
        "ballInterval": round(r.interval, 2),
        "viewers": presence.total(r.id),
    }


def innings_card(i: Innings) -> dict[str, Any]:
    return {
        "innings": i.number,
        "battingTeam": i.batting,
        "bowlingTeam": i.bowling,
        "runs": i.runs,
        "wickets": i.wickets,
        "balls": i.balls,
        "overs": overs_text(i.balls),
        "runRate": run_rate(i.runs, i.balls),
        "target": i.target,
        "extras": {**i.extras, "total": sum(i.extras.values())},
        "batting": [
            {
                "id": b.id,
                "name": b.name,
                "runs": b.runs,
                "balls": b.balls,
                "fours": b.fours,
                "sixes": b.sixes,
                "strikeRate": strike_rate(b.runs, b.balls),
                "out": b.out,
            }
            for b in i.bat.values()
        ],
        "bowling": [
            {
                "id": b.id,
                "name": b.name,
                "balls": b.balls,
                "overs": overs_text(b.balls),
                "maidens": b.maidens,
                "runs": b.runs,
                "wickets": b.wickets,
                "economy": run_rate(b.runs, b.balls),
                "dots": b.dots,
                "wides": b.wides,
                "noballs": b.noballs,
            }
            for b in i.bowl.values()
        ],
        "fallOfWickets": i.fow,
        "partnerships": i.partnerships,
        "overs_list": [
            {"over": o["over"], "runs": o["runs"], "wickets": o["wickets"], "balls": o["balls"]} for o in i.overs
        ],
    }


@router.get("", **answers(A.Matches))
async def list_matches() -> dict:
    return {"matches": [summary(r) for r in runners.values()], "realScores": real_scores.on}


@router.get("/{match_id}", **answers(A.OneMatch, 404))
async def get_match(r: LiveMatch) -> dict:
    presence.touch(r.id)
    st = r.state
    rnd, inn, over = st.open_over()
    return {
        "match": {
            **summary(r),
            "toss": st.toss,
            "squads": {
                c: [{"id": p.id, "name": p.name, "role": p.role} for p in TEAMS[c].players]
                for c in (r.fixture.home, r.fixture.away)
            },
            "openPrediction": {"round": rnd, "innings": inn, "over": over, "buckets": ["0-5", "6-10", "11+"]},
            "previous": r.previous if r.previous and r.previous["round"] != st.round else None,
            "summaries": r.summaries,
        }
    }


@router.get("/{match_id}/balls", **answers(A.Balls, 404))
async def get_balls(r: LiveMatch, request: Request, since: Annotated[int, Query(ge=0)] = 0) -> Response:
    """Every ball after `since`, oldest first. `since=0` is the whole match being played.

    The balls are already serialized, so this is a join. The first one is later than `since` + 1 only when
    `since` is older than everything we keep (four matches).
    """
    presence.touch(r.id)
    cursor = r.start_of(since)
    items: list[str] = []
    while (more := await r.older(cursor))[1]:  # again if a match ended meanwhile and memory moved on
        cursor = more[0]
        items += more[1]
    if not items and "gzip" in request.headers.get("accept-encoding", ""):
        return Response(
            r.log.page(cursor),
            media_type="application/json",
            headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"},
        )
    return Response(r.log.json(items + r.log.after(cursor)[1]), media_type="application/json")


@router.get("/{match_id}/scorecard", **answers(A.Scorecard, 404))
async def scorecard(r: LiveMatch) -> dict:
    presence.touch(r.id)
    return {
        "round": r.state.round,
        "seq": r.state.last_seq,
        "toss": r.state.toss,
        "result": r.state.result,
        "innings": [innings_card(i) for i in r.state.innings],
        "turningPoint": facts.turning_point(r.state),
        "matchup": facts.matchup(r.state),
    }


@router.get("/{match_id}/results", **answers(A.Results, 404))
async def results(r: LiveMatch) -> dict:
    return {"results": await recent_results(r.id)}


# ---- predictions -----------------------------------------------------------
class PredictionIn(BaseModel):
    innings: int = Field(ge=1, le=2)
    over: int = Field(ge=1, le=20)
    bucket: Literal["0-5", "6-10", "11+"]


class BallCallIn(BaseModel):
    outcome: Literal["dot", "runs", "boundary", "wicket"]


@router.post("/{match_id}/predictions", **answers(A.Predicted, 401, 404, 409, 429, status=201))
async def predict(r: LiveMatch, body: PredictionIn, user: CurrentUser) -> dict:
    """The answer also says what the model picked for this over. Before that, nobody gets to know."""
    await enforce(f"predict:{user.id}", 30, 60, "Too many predictions at once. Wait a moment")
    return {
        "prediction": await predictions.place(
            user,
            r.id,
            body.innings,
            body.over,
            body.bucket,
            lambda round_no: r.model_pick(round_no, body.innings, body.over),
        )
    }


@router.get("/{match_id}/predictions/me", **answers(A.MyPredictions, 401, 404))
async def my_predictions(r: LiveMatch, user: CurrentUser) -> dict:
    board = await predictions.leaderboard(r.id, user_id=user.id)
    calls = await predictions.leaderboard(r.id, game="balls", user_id=user.id)
    return {
        "predictions": await predictions.mine(user.id, r.id),
        "standing": board[0] if board else None,
        "callStanding": calls[0] if calls else None,
        "versus": await predictions.versus(user.id, r.id),
    }


@router.post("/{match_id}/ball-calls", **answers(A.Called, 401, 404, 409, 429, status=201))
async def call_ball(r: LiveMatch, body: BallCallIn, user: CurrentUser) -> dict:
    await enforce(f"call:{user.id}", 40, 60, "Too many calls at once. Wait a moment")
    return {"call": await predictions.place_call(user, r.id, body.outcome)}


@router.get("/{match_id}/leaderboard", **answers(A.Leaderboard, 404))
async def leaderboard(
    r: LiveMatch,
    user: OptionalUser,
    game: Literal["overs", "balls"] = "overs",
    scope: Literal["all", "round"] = "all",
    room: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9]{6}$")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> dict:
    room_id = (await member_room(room, user, r.id)).id if room else None
    round_no = r.state.round if scope == "round" else None
    rows = await predictions.leaderboard(r.id, game=game, round_no=round_no, room_id=room_id, limit=limit)
    me = next((x for x in rows if user and x["userId"] == user.id), None)
    if user and not me:
        own = await predictions.leaderboard(r.id, game=game, round_no=round_no, room_id=room_id, user_id=user.id)
        me = next(iter(own), None)
    return {"leaderboard": rows, "me": me, "model": r.state.model_record()}


async def member_room(code: str, user, match_id: str) -> Room:
    async with Session() as s:
        room = (
            await s.execute(select(Room).where(Room.code == code.upper(), Room.match_id == match_id))
        ).scalar_one_or_none()
        member = room and user and await s.get(RoomMember, (room.id, user.id))
    if not room or not member:  # the same answer for "no such room" and "not yours", so codes cannot be probed
        raise HTTPException(404, "You are not in a room with that code")
    return room


# ---- ask -------------------------------------------------------------------
class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=300)


@router.post("/{match_id}/ask", **answers(A.Said, 404, 429))
async def ask(r: LiveMatch, body: AskIn, request: Request, user: OptionalUser) -> dict:
    # An address without a name may be a whole classroom, so it gets more. Repeated questions cost next to nothing.
    await enforce(
        f"ask:{user.id if user else client_ip(request)}",
        20 if user else 60,
        60,
        "That's a lot of questions. Try again in a minute",
    )
    question = clean(body.question)
    if not question:
        raise HTTPException(422, "Ask a question about the match")
    presence.touch(r.id)
    previous = r.previous if r.previous and r.previous["round"] != r.state.round else None
    return await ask_service.answer(question, r.state, previous)


# ---- wicket alerts -----------------------------------------------------------
class PushKeys(BaseModel):
    p256dh: str = Field(max_length=200, pattern=r"^[\w\-=]+$")
    auth: str = Field(max_length=100, pattern=r"^[\w\-=]+$")


class PushIn(BaseModel):
    endpoint: str = Field(max_length=600, pattern=r"^https://[\x21-\x7e]+$")
    keys: PushKeys


@router.get("/{match_id}/push-key", **answers(A.PushKey, 404))
async def push_key(r: LiveMatch) -> dict:
    return {"publicKey": push.public_key}


@router.post("/{match_id}/push", **answers(A.Subscribed, 404, 429, status=201))
async def subscribe(r: LiveMatch, body: PushIn, request: Request) -> dict:
    await enforce(f"push:{client_ip(request)}", 20, 60, "Try again in a minute")
    if not push.allowed_endpoint(body.endpoint):
        raise HTTPException(422, "Not a browser push address")
    values = {
        "endpoint": body.endpoint,
        "match_id": r.id,
        "round": r.state.round,
        "p256dh": body.keys.p256dh,
        "auth": body.keys.auth,
    }
    stmt = (sqlite_insert if IS_SQLITE else pg_insert)(PushSub).values(**values)
    async with WriteSession() as s:
        await s.execute(
            stmt.on_conflict_do_update(
                index_elements=["endpoint", "match_id"], set_={k: values[k] for k in ("round", "p256dh", "auth")}
            )
        )
        await s.commit()
    return {"round": r.state.round}


# ---- admin -------------------------------------------------------------------
class SimulateIn(BaseModel):
    action: Literal["ball", "speed", "pause", "resume", "restart"] = "ball"
    outcome: str | None = None
    speed: Literal[1, 2, 4] | None = None


@router.post("/{match_id}/simulate", **answers(A.Simulated, 401, 403, 404))
async def simulate(r: LiveMatch, admin: AdminUser, body: SimulateIn | None = None) -> dict:
    """With no body: bowl one ball now. The server holding the match carries it out."""
    body = body or SimulateIn()
    if body.outcome is not None and body.outcome not in FORCED:
        raise HTTPException(422, f"outcome must be one of {', '.join(sorted(FORCED))}")
    if body.action == "speed" and body.speed is None:
        raise HTTPException(422, "speed must be 1, 2 or 4")
    await r.publish({"type": "command", "command": body.model_dump()})
    return {"ok": True, "action": body.action, "lastSeq": r.log.last}
