"""Commentary on a day when Google's big free model is overloaded, played in virtual time.

On 23 December at 3 pm it answered 17 of 68 calls in ten minutes, and 4 of 10 balls got no AI line. The other tests of the
commentary could not show that: in them a call takes no time. Here a good answer takes as long as it does in the log.
"""

import asyncio
import json
import random
import statistics

import httpx
import pytest

from app.cricket.engine import MatchState
from app.cricket.simulator import next_delivery
from app.cricket.squads import FIXTURES
from app.services import commentary
from app.services import llm as models
from app.services.llm import LLM, Endpoint

START, MINUTES = 1000.0, 10
HOW = "calm neat sharp smart brave clever tidy honest bold simple quiet clean crisp proper patient careful relaxed cheeky".split()
WHAT = "moment idea answer contest battle duel thought plan look question story lesson scene choice puzzle response".split()


class Jump(asyncio.SelectorEventLoop):
    """An event loop that does not wait: when nothing is ready, its clock jumps to the next thing that is due."""

    now = START

    def time(self):
        return self.now

    def _run_once(self):
        if not self._ready and self._scheduled:
            self.now = max(self.now, self._scheduled[0]._when)
        super()._run_once()


def line_from(rng):
    """As in the log: of 16 lines 3 are false, and 3 say nothing new."""

    def line(b):
        luck = rng.random()
        false, dull = "Kohli smashes it 110 metres!", f"That ball goes from {b['bowler']} to {b['batter']}."
        good = f"What a {rng.choice(HOW)} {rng.choice(WHAT)} that is for {b['bowler']}."
        return false if luck < 0.18 else dull if luck < 0.36 else good

    return line


def overloaded(rng, fails, loop):
    """A model that refuses some calls at once, and takes 4 seconds and half a second a ball for the others."""
    line = line_from(rng)

    async def handler(req):
        balls = json.loads(json.loads(req.content)["contents"][0]["parts"][0]["text"])["balls"]
        if rng.random() < fails:
            await asyncio.sleep(1.5)
            return httpx.Response(503)
        await asyncio.sleep(4 + 0.55 * len(balls))
        lines = [{"seq": b["seq"], "a": line(b), "b": line(b)} for b in balls]
        reply = {"candidates": [{"content": {"parts": [{"text": json.dumps({"lines": lines})}]}}]}
        return httpx.Response(200, json=reply)

    return handler


@pytest.fixture
def afternoon(monkeypatch):
    """Ten minutes of two matches, of which one is watched. Returns the share of balls with an AI line and how soon it came."""

    def play(fails, seed=1):
        loop, rng, calls = Jump(), random.Random(seed), []
        clock = type("T", (), {"monotonic": staticmethod(loop.time), "time": staticmethod(loop.time)})
        monkeypatch.setattr(commentary, "time", clock)
        monkeypatch.setattr(models, "time", clock)
        llm = LLM()
        llm.bulk, llm.loan = [Endpoint("gemini", "k", "gemma", longest=3)], []
        answer = overloaded(rng, fails, loop)

        async def counted(req):
            calls.append(loop.time())
            return await answer(req)

        llm.http = httpx.AsyncClient(transport=httpx.MockTransport(counted))
        monkeypatch.setattr(commentary, "llm", llm)
        monkeypatch.setattr(commentary, "watched", lambda match: match == "demo")
        bowled, shown = {}, {}

        async def store(self, rows):
            shown.update({(self.runner.id, r["seq"]): loop.time() for r in rows})

        async def nothing(self):
            return None

        monkeypatch.setattr(commentary.Commentator, "_store", store)
        monkeypatch.setattr(commentary.Commentator, "FRESH", 0)  # this model knows few words, and may repeat them
        monkeypatch.setattr(commentary.Commentator, "_resume", nothing)

        async def match(fixture, name):
            runner, seq = type("R", (), {"id": name, "state": MatchState(fixture)})(), 0
            desk = commentary.Commentator(runner)
            job = asyncio.create_task(desk.run())
            while loop.time() < START + MINUTES * 60:
                if runner.state.finished:
                    runner.state = MatchState(fixture)
                runner.state, ball = runner.state.play(next_delivery(runner.state, rng), at=0)
                seq += 1
                ball["seq"], bowled[name, seq] = seq, loop.time()
                await desk.add(runner, ball)
                await asyncio.sleep(2.5)
            await asyncio.sleep(45)
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)

        async def both():
            await asyncio.gather(match(FIXTURES[0], "demo"), match(FIXTURES[1], "other"))

        loop.run_until_complete(both())
        loop.close()
        out = {"calls a minute": len(calls) / MINUTES}
        for name in ("demo", "other"):
            old = [k for k, at in bowled.items() if k[0] == name and at < START + MINUTES * 60 - 60]
            got = [shown[k] - bowled[k] for k in old if k in shown]
            out[name] = len(got) / len(old), statistics.median(got)
        return out

    return play


@pytest.mark.parametrize("fails,watched,other", [(0.1, 0.96, 0.9), (0.45, 0.93, 0.8), (0.75, 0.88, 0.5)])
def test_balls_get_their_ai_line_also_when_most_calls_fail(afternoon, fails, watched, other):
    runs = [afternoon(fails, seed) for seed in (1, 2, 3)]
    for name, least in (("demo", watched), ("other", other)):
        share = statistics.mean(r[name][0] for r in runs)
        assert share > least, f"{name}: {share:.0%} of the balls"
    assert statistics.mean(r["demo"][1] for r in runs) < 50, "seconds after the ball"
    assert max(r["calls a minute"] for r in runs) < 25, "the free limit is 30"
