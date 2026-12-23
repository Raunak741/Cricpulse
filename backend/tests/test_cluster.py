"""Two servers, one Redis, one database: every fan gets every ball, and a dead server is replaced."""

import asyncio
import json
import os

import httpx
import pytest
import websockets
from conftest import ADMIN, Fan, Server, free_port
from mini_redis import MiniRedis


@pytest.fixture
def pair(tmp_path):
    """Two servers, one database, and Redis: a real one when TEST_REDIS says where, else a stand-in."""
    port, fake, url = free_port(), None, os.environ.get("TEST_REDIS")
    if not url:
        fake, url = MiniRedis(port), f"redis://127.0.0.1:{port}/0?protocol=2"
    servers = [Server(tmp_path / "shared.db", REDIS_URL=url, BALL_SPEED="6") for _ in range(2)]
    yield servers
    for s in servers:
        s.stop()
    if fake:
        fake.stop()


async def collect(url, since, until, times=None):
    seqs = []
    async with websockets.connect(url.replace("http", "ws") + f"/ws?matchId=demo&since={since}") as ws:
        async with asyncio.timeout(40):
            while not seqs or seqs[-1] < until:
                m = json.loads(await ws.recv())
                if m["type"] == "ball":
                    seqs.append(m["seq"])
                    if times is not None:
                        times[m["seq"]] = asyncio.get_running_loop().time()
    return seqs


def test_fan_out_chat_limits_and_failover(pair):
    a, b = pair

    async def balls():
        got = await asyncio.gather(collect(a.url, 0, 8), collect(b.url, 0, 8))
        assert got[0] == got[1] == list(range(1, len(got[0]) + 1))
        ta, tb, now = {}, {}, httpx.get(a.url + "/api/matches/demo").json()["match"]["lastSeq"]
        await asyncio.gather(collect(a.url, now, now + 8, ta), collect(b.url, now, now + 8, tb))
        gaps = sorted(abs(ta[s] - tb[s]) for s in range(now + 2, now + 9))  # live ones, not what was caught up on
        assert gaps[len(gaps) // 2] < 0.2 and gaps[-1] < 0.8, gaps  # one hiccup of a busy machine is no fault

    asyncio.run(balls())

    # A chat sent to one server is heard on the other, and the limit is shared between them.
    fan = Fan(a.url)

    async def chat():
        async with websockets.connect(b.url.replace("http", "ws") + "/ws?matchId=demo") as ws:
            codes = []
            for i in range(6):
                url = (a if i % 2 else b).url
                codes.append(
                    (
                        await asyncio.to_thread(
                            httpx.post,
                            url + "/api/matches/demo/chat",
                            json={"text": f"hello {i}"},
                            headers={"Authorization": f"Bearer {fan.token}"},
                        )
                    ).status_code
                )
            assert codes == [201] * 5 + [429]
            heard = set()
            async with asyncio.timeout(5):
                while len(heard) < 5:
                    m = json.loads(await ws.recv())
                    if m["type"] == "chat":
                        heard.add(m["message"]["text"])

    asyncio.run(chat())

    # Wrong passwords add up across servers. Right ones are not held against anyone.
    def login(i, password):
        return httpx.post(
            pair[i % 2].url + "/api/auth/login", json={"email": fan.email, "password": password}
        ).status_code

    assert [login(i, fan.password) for i in range(14)] == [200] * 14
    assert [login(i, "wrong-one") for i in range(12)] == [401] * 10 + [429] * 2

    # An admin command sent to either server reaches the one that is bowling.
    for s in pair:
        token = httpx.post(s.url + "/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}).json()["token"]
        assert (
            httpx.post(
                s.url + "/api/matches/demo/simulate",
                json={"action": "ball", "outcome": "6"},
                headers={"Authorization": f"Bearer {token}"},
            ).status_code
            == 200
        )

    # Kill the first server outright. The other takes over within its lease and the sequence has no hole.
    a.stop()
    last = httpx.get(b.url + "/api/matches/demo").json()["match"]["lastSeq"]
    seqs = asyncio.run(collect(b.url, 0, last + 6))
    assert seqs == list(range(1, len(seqs) + 1))
