"""The transport: whatever a client's settings and wherever it starts, it gets every ball once, in order."""

import asyncio
import contextlib
import json
import random
import time

import httpx
import pytest
import websockets
from conftest import Server
from test_commentary_slow_day import Jump
from websockets.extensions.permessage_deflate import ClientPerMessageDeflateFactory
from websockets.frames import Opcode

from app import hub as hub_module
from app.cricket.squads import FIXTURES
from app.hub import MatchLog
from app.services import live
from app.sockets import Pack

CLIENTS = {
    "compressed": {},
    "plain": {"compression": None},
    "no shared context": {"extensions": [ClientPerMessageDeflateFactory(server_no_context_takeover=True)]},
    "small window": {"extensions": [ClientPerMessageDeflateFactory(server_max_window_bits=9)]},
    "large window": {"extensions": [ClientPerMessageDeflateFactory(client_max_window_bits=True)]},
}


def test_a_pack_and_what_follows_it_decode_like_ordinary_messages():
    from websockets.client import ClientProtocol
    from websockets.extensions.permessage_deflate import PerMessageDeflate
    from websockets.frames import Frame
    from websockets.protocol import State
    from websockets.uri import parse_uri

    rng = random.Random(5)
    for size in (0, 1, 3, 40, 400):
        texts = [
            json.dumps(
                {"seq": i, "text": "x" * rng.choice((5, 120, 130, 900, 70_000 if i == 2 else 400)), "name": "Zoë €"},
                ensure_ascii=False,
            )
            for i in range(size)
        ]
        for compressed in (False, True):
            c = ClientProtocol(parse_uri("ws://x/"), max_size=None)
            c.state = State.OPEN
            ours = PerMessageDeflate(False, False, 12, 12, {"memLevel": 5})
            if compressed:
                c.extensions = [PerMessageDeflate(False, False, 12, 12)]
            feed = lambda f: c.receive_data(f.serialize(mask=False, extensions=[ours] if compressed else []))
            c.parser = c.parse()
            next(c.parser)
            feed(Frame(Opcode.TEXT, b"hello before the pack"))
            pack = Pack(texts, size)
            if compressed:
                data, z = pack.deflated
                c.receive_data(data) if data else None
                ours.encoder = z.copy()
            else:
                c.receive_data(pack.plain) if texts else None
            after = [json.dumps({"seq": size + i, "text": "after the pack"}) for i in range(5)]
            for t in after:
                feed(Frame(Opcode.TEXT, t.encode()))
            got = [bytes(e.data).decode() for e in c.events_received()]
            assert got == ["hello before the pack", *texts, *after]


def test_packs_are_shared_and_thrown_away_when_the_log_changes():
    log = MatchLog()
    for i in range(1, 31):
        log.append(i, json.dumps({"seq": i, "commentary": "rules"}))
    p = log.pack(10)
    assert p is log.pack(10) and p.last == 30 and len(p.messages) == 20 and len(log.pack(0).messages) == 30
    log.set_commentary(20, "better", "ai")
    assert log.pack(10) is not p and "better" in log.pack(10).messages[9]
    q = log.pack(10)
    log.append(31, "{}")
    assert log.pack(10) is not q and log.pack(10).last == 31
    log.drop_before(15)
    assert log.pack(0).messages == log.items and len(log.items) == 17


@pytest.fixture(scope="module")
def busy(tmp_path_factory):
    """A server that has played more than it keeps in memory: one match there, two in the database."""
    db = tmp_path_factory.mktemp("busy") / "b.db"
    fast = Server(db, BALL_SPEED="400", REPLAY_ROUNDS="1", KEEP_ROUNDS="2")
    deadline = time.monotonic() + 90  # by the clock and not by the number of looks: machines differ
    while (m := httpx.get(fast.url + "/api/matches/demo").json()["match"])["round"] < 2 or m["lastSeq"] - m[
        "roundStartSeq"
    ] <= 60:
        assert time.monotonic() < deadline, "the second match should be well under way by now"
        time.sleep(0.02)
    fast.stop()
    s = Server(db, BALL_SPEED="5", REPLAY_ROUNDS="1", KEEP_ROUNDS="2")
    yield s
    s.stop()


async def play(url, since, extra, live=2):
    """Connect, take the whole replay and a few live balls. Returns the hello and the balls."""
    async with websockets.connect(
        url.replace("http", "ws") + f"/ws?matchId=demo&since={since}", max_queue=None, **extra
    ) as ws:
        hello, balls = json.loads(await ws.recv()), []
        async with asyncio.timeout(25):
            while not balls or balls[-1]["seq"] < hello["lastSeq"] + live:
                m = json.loads(await ws.recv())
                if m["type"] == "ball":
                    balls.append(m)
    return hello, balls


@pytest.mark.parametrize("kind", CLIENTS)
def test_every_client_gets_every_ball_from_anywhere(busy, kind):
    m = httpx.get(busy.url + "/api/matches/demo").json()["match"]
    assert m["round"] >= 2, "the first match has left memory"
    starts = {
        "newcomer": 0,
        "away since the last match": 7,
        "just before this match": m["roundStartSeq"] - 2,
        "mid match": m["lastSeq"] - 30,
        "a moment ago": m["lastSeq"] - 2,
        "now": m["lastSeq"],
    }

    async def go():
        return await asyncio.gather(*(play(busy.url, s, CLIENTS[kind]) for s in starts.values()))

    for (name, since), (hello, balls) in zip(starts.items(), asyncio.run(go()), strict=True):
        first = since + 1 if since else m["roundStartSeq"]
        assert [b["seq"] for b in balls] == list(range(first, first + len(balls))), f"{kind}, {name}"
        assert hello["firstStoredSeq"] <= first and all(b["commentary"] and b["text"] for b in balls)
        over_http = httpx.get(busy.url + f"/api/matches/demo/balls?since={since}").json()
        assert [b["seq"] for b in over_http["balls"]][: len(balls)] == [b["seq"] for b in balls] and [
            b["text"] for b in over_http["balls"]
        ][: len(balls)] == [b["text"] for b in balls]


def test_a_crowd_from_the_first_ball_is_quick_and_complete(busy):
    async def go():
        t = asyncio.get_running_loop().time()
        out = await asyncio.gather(
            *(play(busy.url, 0, CLIENTS["compressed" if i % 2 else "plain"], live=1) for i in range(60))
        )
        return out, asyncio.get_running_loop().time() - t

    out, took = asyncio.run(go())
    assert all(
        [b["seq"] for b in balls] == list(range(balls[0]["seq"], balls[0]["seq"] + len(balls)))
        and balls[0]["label"] == "0.1"
        for _, balls in out
    )
    assert took < 5


@pytest.mark.parametrize("crowd,wait", [(0, 0), (1, 0.04), (50, 0.45)])
def test_a_ball_waits_a_moment_for_a_crowd_that_is_still_loading_the_match(monkeypatch, crowd, wait):
    """50 fans behind one home connection need 10 MB, and a ball bowled meanwhile arrives behind all of it. A ball at
    least every 3 seconds is promised, and they come every 2.5."""
    loop, bowled = Jump(), []
    clock = type("T", (), {"monotonic": staticmethod(loop.time), "time": staticmethod(loop.time)})
    monkeypatch.setattr(live, "time", clock)
    monkeypatch.setattr(hub_module, "time", clock)
    runner = live.Runner(FIXTURES[0])
    runner.log, runner.leader = MatchLog(), True

    async def bowl():
        bowled.append(loop.time())

    def they_join():
        for _ in range(crowd):
            runner.log.sending(200_000)

    async def play():
        job = asyncio.create_task(runner.run())
        loop.call_at(loop.time() + 9.9, they_join)  # a moment before the fifth ball
        await asyncio.sleep(24.9)
        job.cancel()

    monkeypatch.setattr(runner, "bowl", bowl)
    loop.run_until_complete(play())
    loop.close()
    late = [at - bowled[0] - 2.5 * i for i, at in enumerate(bowled)]
    assert len(bowled) == 10 and late[4] == pytest.approx(wait, abs=0.05)
    assert max(late[:4] + late[5:]) < 0.05, "and the balls after it come on time"


def test_silly_clients_are_ignored_or_dropped(busy):
    url = busy.url.replace("http", "ws") + "/ws?matchId=demo"

    async def pong(ws):
        await ws.send('{"type": "ping", "t": 7}')
        async with asyncio.timeout(5):
            while (m := json.loads(await ws.recv()))["type"] != "pong" or m["t"] != 7:
                pass
        return True

    async def closed(ws):
        async with asyncio.timeout(5):
            try:
                while True:
                    await ws.recv()
            except websockets.ConnectionClosed as e:
                return e.rcvd.code if e.rcvd else None

    async def go():
        async with websockets.connect(url) as ws:
            for junk in (
                b"\x00\x01",
                "",
                "not json",
                "[1]",
                '"text"',
                "null",
                '{"type": 5}',
                '{"type": "auth", "token": 5}',
                '{"type": "auth", "token": "nope"}',
                '{"type": "ping", "t": {"a": 1}}',
            ):
                await ws.send(junk)
            assert await pong(ws), "none of that should end the connection"
        async with websockets.connect(url) as ws:
            await ws.send("x" * 20_000)
            assert await closed(ws) == 1009, "larger than anything a fan has to say"
        async with websockets.connect(url) as ws:
            with contextlib.suppress(websockets.ConnectionClosed):  # it may be cut off before we have said it all
                for _ in range(60):
                    await ws.send('{"type": "ping", "t": 1}')
            assert await closed(ws) == 1008, "a flood"

    asyncio.run(go())


def test_a_server_that_stops_says_goodbye_in_a_message_too():
    """Render's proxy keeps the closing handshake to itself."""
    from starlette.websockets import WebSocketState

    from app.hub import Hub

    said: dict[str, list] = {"quick": [], "stuck": []}

    class Socket:
        application_state = WebSocketState.CONNECTED

        def __init__(self, name):
            self.name = name

        async def send_text(self, text):
            if self.name == "stuck":
                await asyncio.sleep(30)
            said[self.name].append(json.loads(text)["type"])

        async def close(self, code):
            said[self.name].append(code)

    hub = Hub()
    hub.clients = {"demo": [type("C", (), {"ws": Socket("stuck")})(), type("C", (), {"ws": Socket("quick")})()]}
    began = time.monotonic()
    asyncio.run(hub.close_all())
    assert said == {"quick": ["bye", 1012], "stuck": []} and time.monotonic() - began < 2, (
        "one stuck fan holds up nobody"
    )


@pytest.mark.parametrize("compression", ["deflate", None])
def test_live_balls_and_events_reach_every_kind_of_client_alike(busy, compression):
    """Without compression, as behind Render's proxy, one packed message serves the whole crowd. Nobody may notice."""

    async def fan(ws, balls, others):
        while len(balls) < 8:
            m = json.loads(await asyncio.wait_for(ws.recv(), 10))
            (balls if m["type"] == "ball" else others).append(m)

    async def go():
        url = busy.url.replace("http", "ws") + "/ws?matchId=demo"
        async with (
            websockets.connect(url, compression=compression) as a,
            websockets.connect(url, compression=compression) as b,
            websockets.connect(url, compression="deflate") as c,
        ):
            got = [([], []) for _ in range(3)]
            await a.send(json.dumps({"type": "ping", "t": 5}))
            await asyncio.gather(*(fan(ws, *g) for ws, g in zip((a, b, c), got, strict=True)))
            return got

    got = asyncio.run(go())
    for balls, others in got:
        assert (
            [x["seq"] for x in balls] == list(range(balls[0]["seq"], balls[0]["seq"] + 8))
            and others[0]["type"] == "hello"
            and any(m["type"] == "viewers" for m in others)
        )
    assert any(m["type"] == "pong" and m["t"] == 5 for m in got[0][1]) and not any(
        m["type"] == "pong" for m in got[1][1]
    )
    common = {x["seq"]: x["text"] for x in got[0][0]}
    assert all(common.get(x["seq"], x["text"]) == x["text"] for x in got[2][0])


def test_a_fan_who_leaves_is_not_counted_any_more(busy):
    url, viewers = busy.url.replace("http", "ws") + "/ws?matchId=demo-2", []
    count = lambda: httpx.get(busy.url + "/api/matches/demo-2").json()["match"]["viewers"]

    async def go():
        async with websockets.connect(url), websockets.connect(url) as second:
            await second.recv()
            viewers.append(count())
        await asyncio.sleep(0.3)
        viewers.append(count())

    asyncio.run(go())
    assert viewers == [2, 0]
