"""A server that dies mid-match picks the match up from its stored balls."""
import asyncio

import httpx

from conftest import Server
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
