"""A server that dies mid-match picks the match up from its stored balls."""

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import time

import httpx
import pytest
import websockets
from conftest import BACKEND, Server
from test_cluster import collect


def test_restart_continues_the_same_match(tmp_path):
    s = Server(tmp_path / "one.db", BALL_SPEED="10")
    asyncio.run(collect(s.url, 0, 20))
    before = httpx.get(s.url + "/api/matches/demo/scorecard").json()
    s.stop()
    s = Server(tmp_path / "one.db", BALL_SPEED="10")
    try:
        seqs = asyncio.run(collect(s.url, 0, before["seq"] + 5))
        assert seqs == list(range(1, len(seqs) + 1))
        after = httpx.get(s.url + "/api/matches/demo/scorecard").json()
        assert after["round"] == before["round"] and after["innings"][0]["runs"] >= before["innings"][0]["runs"]
    finally:
        s.stop()


def test_a_ball_never_exists_without_its_line(tmp_path):
    """The line used to be written just after the ball, so a server stopped in between lost it for good."""

    async def as_bowled(url):
        async with websockets.connect(url.replace("http", "ws") + "/ws?matchId=demo") as ws:
            got = []
            while len(got) < 5:
                m = json.loads(await asyncio.wait_for(ws.recv(), 10))
                if m["type"] == "ball":
                    got.append(m)
            return got

    s = Server(tmp_path / "two.db", BALL_SPEED="10")
    try:
        assert all(b["commentary"] and b["commentarySource"] == "rules" for b in asyncio.run(as_bowled(s.url)))
    finally:
        s.stop()


@pytest.mark.skipif(bool(os.environ.get("TEST_POSTGRES")), reason="edits the SQLite file directly")
def test_balls_left_without_a_line_by_an_older_version_get_one(tmp_path):
    s = Server(tmp_path / "three.db", BALL_SPEED="10")
    asyncio.run(collect(s.url, 0, 8))
    s.stop()
    for attempt in range(50):  # Windows lets go of the files a moment after the process ends
        db = sqlite3.connect(tmp_path / "three.db")
        try:
            assert (
                db.execute(
                    "update balls set commentary = null, commentary_source = null where match_id = 'demo' and seq in (3, 5)"
                ).rowcount
                == 2
            )
            db.commit()
            break
        except sqlite3.OperationalError:
            assert attempt < 49
            time.sleep(0.1)
        finally:
            db.close()
    s = Server(tmp_path / "three.db", BALL_SPEED="10")
    try:
        balls = httpx.get(s.url + "/api/matches/demo/balls?since=0").json()["balls"]
        assert len(balls) >= 8 and all(b["commentary"] and b["commentarySource"] for b in balls)
    finally:
        s.stop()


def test_the_garbage_collector_does_not_stop_the_match(tmp_path):
    """A full collection looks at every object there is, and nothing else moves meanwhile: more than half a second on the
    free server. What exists after the start stays for good, so it is left out."""
    code = """
import asyncio, gc, time
from app.main import app, lifespan

async def main():
    async with lifespan(app):
        objects = len(gc.get_objects())
        began = time.process_time()
        gc.collect()
        print(gc.get_freeze_count(), objects, time.process_time() - began)
    print(gc.get_freeze_count())

asyncio.run(main())
"""
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{(tmp_path / 'gc.db').as_posix()}"}
    out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr[-2000:]
    first, last = out.stdout.strip().splitlines()[-2:]
    frozen, watched, _ = first.split()
    assert int(frozen) > 50_000 and int(watched) < 10_000, first
    assert last == "0", "given back at the end, for whoever starts the app twice in one process"
