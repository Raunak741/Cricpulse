"""What has to be in the database after the fact, and what has to be gone."""

import asyncio
import re

import httpx
import pytest
from sqlalchemy import func, select

from app.cricket.squads import FIXTURES
from app.db import BallRow, PushSub, RoundResult, Session, WriteSession, engine
from app.hub import MatchLog
from app.migrations import migrate
from app.services import commentary, live


@pytest.fixture
def play():
    """Runs something with an empty database in memory."""

    def run(work):
        async def go():
            await migrate()
            try:
                return await work()
            finally:
                await engine.dispose()

        return asyncio.run(go())

    return run


async def on_the_field():
    """A match that this server bowls, from the first ball."""
    runner = live.Runner(FIXTURES[0])
    runner.log = MatchLog()
    await runner.load()
    assert await runner._take_lease()
    return runner


def test_the_newest_matches_are_kept_and_the_others_deleted(play, monkeypatch):
    """A free database holds 1 GB, and a match that never ends would fill it."""
    monkeypatch.setattr(live.settings, "keep_rounds", 2)

    async def work():
        runner = await on_the_field()
        while runner.state.round <= 3:
            await runner._bowl(None)
        async with Session() as s:
            kept = (await s.execute(select(BallRow.round).distinct().order_by(BallRow.round))).scalars().all()
            results = (await s.execute(select(func.count()).select_from(RoundResult))).scalar_one()
        return kept, results, runner.log.first

    kept, results, first = play(work)
    assert kept == [2, 3, 4] and results == 3, "the results are kept, the balls of the first match are not"
    assert first > 100, "and memory has let go of it as well"


def test_an_ai_line_is_saved_and_sent(play):
    """If it were only sent, everybody who comes later would read the old one."""
    sent = []

    async def work():
        runner = await on_the_field()
        ball = await runner._bowl(None)

        async def publish(data):
            sent.append(data)

        runner.publish = publish
        await commentary.Commentator(runner)._store([{"seq": ball["seq"], "text": "Here we go.", "source": "ai"}])
        await commentary.Commentator(runner)._store([])
        return await runner._stored(BallRow.seq == ball["seq"])

    (row,) = play(work)
    assert (row["commentary"], row["commentarySource"]) == ("Here we go.", "ai")
    assert sent == [{"type": "commentary", "lines": [{"seq": row["seq"], "text": "Here we go.", "source": "ai"}]}]


def test_only_the_server_with_the_lease_can_bowl(play):
    """Two servers with one database: the second one waits, and the first cannot go on once the match was taken from it."""

    async def work():
        runner = await on_the_field()
        await runner._bowl(None)
        async with WriteSession() as s:
            m = await s.get(live.Match, runner.id)
            left = m.leader_until - live.time.time()
            m.leader_id = "another server"
            await s.commit()
        taken = await runner._take_lease()
        with pytest.raises(live.LostLease):
            await runner._bowl(None)
        return left, taken

    left, taken = play(work)
    assert 5 < left <= 6 and not taken, "twice the time between two balls, and a second"


def test_a_fan_who_wants_alerts_is_written_down(play, monkeypatch):
    from app.main import app

    keys = {"p256dh": "a", "auth": "b"}

    async def work():
        monkeypatch.setitem(live.runners, "demo", await on_the_field())
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as fan:
            for auth in ("first", "second"):  # the browser may renew its keys
                body = {"endpoint": "https://fcm.googleapis.com/x", "keys": keys | {"auth": auth}}
                assert (await fan.post("/api/matches/demo/push", json=body)).status_code == 201
        async with Session() as s:
            return [(x.match_id, x.round, x.auth) for x in (await s.execute(select(PushSub))).scalars()]

    assert play(work) == [("demo", 1, "second")]


def test_the_log_says_where_a_slow_ball_lost_its_time(play, monkeypatch, caplog):
    """Waiting for the database and waiting for the processor have different cures."""

    async def work():
        runner = await on_the_field()
        runner.after_ball = []
        await runner.bowl()
        monkeypatch.setattr(live, "SLOW", 0.05)
        settle = live.predictions.settle

        async def slowly(s, ball):
            await asyncio.sleep(0.1)
            await settle(s, ball)

        monkeypatch.setattr(live.predictions, "settle", slowly)
        await runner.bowl()
        await asyncio.gather(*runner._tasks)

    async def nothing(_):
        return None

    monkeypatch.setattr(live.bus, "handler", nothing)
    play(work)
    (told,) = [r.getMessage() for r in caplog.records if "slow" in r.getMessage()]
    assert re.fullmatch(
        r"demo: ball 2 was slow: saved after 0\.1\d s, sent after 0\.1\d s, \d\.\d\d s of them at work", told
    ), told
