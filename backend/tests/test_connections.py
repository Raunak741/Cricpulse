"""The connections to Postgres are all open before the first fan comes, and the balls have their own."""

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor

import asyncpg
import httpx
import pytest
from conftest import Fan, Server, database_url

pytestmark = pytest.mark.skipif(not os.environ.get("TEST_POSTGRES"), reason="needs a real Postgres")
OPEN = "select pid from pg_stat_activity where datname = current_database() and pid <> pg_backend_pid() order by pid"


async def ask(url: str, *questions: str) -> list:
    """The first column of each answer, straight from the database."""
    c = await asyncpg.connect(url)
    try:
        return [[row[0] for row in await c.fetch(q)] for q in questions]
    finally:
        await c.close()


def test_a_rush_opens_no_connection(tmp_path):
    s = Server(tmp_path / "rush.db")
    url = database_url(s.db)
    try:
        [before] = asyncio.run(ask(url, OPEN))
        assert len(before) == 10
        with ThreadPoolExecutor(40) as crowd:
            fans = list(crowd.map(lambda n: Fan(s.url, f"Fan {n}"), range(40)))
            seen = list(crowd.map(lambda f: f.http.get("/api/matches/demo/predictions/me").status_code, fans))
        assert seen == [200] * 40
        [after] = asyncio.run(ask(url, OPEN))
        assert after == before, "the same ones, none new and none closed"
    finally:
        s.stop()


def test_the_match_goes_on_when_fans_hold_every_connection(tmp_path):
    """The table of the fans is locked, so whoever asks for it waits and keeps a connection. A ball doesn't need it."""
    s = Server(tmp_path / "held.db", BALL_SPEED="5")
    fan, url = Fan(s.url), database_url(s.db)
    where = {"base_url": s.url, "headers": {"Authorization": f"Bearer {fan.token}"}, "timeout": 40}

    async def go():
        last_ball = "select last_seq from matches where id = 'demo'"
        lock = await asyncpg.connect(url)
        async with httpx.AsyncClient(**where) as http:
            async with lock.transaction():
                await lock.execute("lock table users in access exclusive mode")
                waiting = [asyncio.create_task(http.get("/api/matches/demo/predictions/me")) for _ in range(30)]
                await asyncio.sleep(1)
                [[first]] = await ask(url, last_ball)
                await asyncio.sleep(4)
                [[last]] = await ask(url, last_ball)
                assert not any(w.done() for w in waiting)
            answers = [(await w).status_code for w in waiting]
        await lock.close()
        return last - first, answers

    try:
        balls, answers = asyncio.run(go())
        assert balls >= 4, "eight in four seconds at this speed"
        assert answers == [200] * 30, "and everybody gets an answer in the end"
    finally:
        s.stop()


def test_it_starts_when_the_database_allows_fewer(tmp_path):
    """As during a deploy, when the old server still has most of the connections that a small plan allows."""
    base, name = os.environ["TEST_POSTGRES"], f"few_{os.getpid()}"
    host = base.split("@")[-1]
    asyncio.run(
        ask(f"{base}/postgres", f"create role {name} login connection limit 5", f"create database {name} owner {name}")
    )
    s = Server(tmp_path / "few.db", DATABASE_URL=f"postgresql://{name}@{host}/{name}")
    try:
        assert Fan(s.url).http.get("/api/matches/demo/predictions/me").status_code == 200
        s.log.seek(0)
        assert "gave 3 connections instead of 8" in s.log.read()
    finally:
        s.stop()
