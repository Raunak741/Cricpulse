"""Every ball gets an AI line, also when the AI is having a bad day."""
import asyncio
import json
import random

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.cricket.engine import MatchState
from app.cricket.simulator import next_delivery
from app.cricket.squads import FIXTURES
from app.db import BallRow, Base
from app.services import commentary
from app.services.llm import LLM, Endpoint


class Clock:
    """Time that passes only when told to."""
    def __init__(self, monkeypatch):
        self.now = 1000.0
        monkeypatch.setattr(commentary, "time", type("T", (), {"monotonic": staticmethod(lambda: self.now), "time": staticmethod(lambda: self.now)}))


@pytest.fixture
def desk(monkeypatch):
    """A commentator for a whole match, a scripted model, and what ends up stored."""
    clock, stored, asked = Clock(monkeypatch), {}, []

    async def store(self, rows):
        stored.update({r["seq"]: r["text"] for r in rows})
    monkeypatch.setattr(commentary.Commentator, "_store", store)

    async def take():
        return True
    allowance = type("A", (), {"take": staticmethod(take)})()
    monkeypatch.setattr(commentary, "allowance", allowance)
    llm = LLM()
    llm.bulk, llm.fast = [Endpoint("gemini", "k", "gemma")], [Endpoint("gemini", "k", "small-lite")]
    monkeypatch.setattr(commentary, "llm", llm)

    def run(reply, watching=lambda n: True, seed=5):
        async def handler(req):
            model, balls = req.url.path.split("/")[-1].split(":")[0], json.loads(json.loads(req.content)["contents"][0]["parts"][0]["text"])["balls"]
            asked.append((model, clock.now, len(balls)))
            out = reply(len(asked), model, balls)
            return out if isinstance(out, httpx.Response) else httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps({"lines": out})}]}}]})
        llm.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))

        async def go():
            st, rng, n = MatchState(FIXTURES[0]), random.Random(seed), 0
            runner = type("R", (), {"id": "demo"})()
            desk = commentary.Commentator(runner)
            while not st.finished:
                st, b = st.play(next_delivery(st, rng), at=0)
                runner.state = st
                n += 1
                monkeypatch.setattr(commentary, "watched", lambda _, n=n: watching(n))
                for e in (*llm.bulk, *llm.fast):
                    e.closed_until = min(e.closed_until, 0) if e.closed_until < 1e8 else e.closed_until  # rests are over by the next ball, unless for good
                await desk.add(None, b)
                if clock.now >= desk.next_call and desk.waiting:
                    await desk._write()
                clock.now += 2.5
            return [b["seq"] for b in st.balls]
        return asyncio.run(go())
    return type("Desk", (), {"run": staticmethod(run), "stored": stored, "asked": asked, "llm": llm})


def fine(_, __, balls):
    names = {b["seq"]: b["what"].split(",")[0].split(" to ") for b in balls}  # "Gill to Nash, 1 run, ..."
    return [{"seq": n, "text": f"{bowler} likes the look of that, and {batter} has some thinking to do."} for n, (bowler, batter) in names.items()]


def test_every_ball_of_a_match_gets_an_ai_line(desk):
    seqs = desk.run(fine)
    assert set(seqs[:-6]) <= set(desk.stored), "only the last few are still waiting for the next call"
    assert {m for m, *_ in desk.asked} == {"gemma"} and len(desk.asked) <= len(seqs) / 4.5


def test_half_the_calls_fail_and_still_no_ball_goes_without(desk):
    """Before, a ball had one chance: a failed call left all its balls with the plain line."""
    rng = random.Random(9)

    def flaky(n, model, balls):
        if rng.random() < 0.5:
            return httpx.Response(503)
        return [r for r in fine(n, model, balls) if rng.random() < 0.8]
    seqs = desk.run(flaky)
    covered = sum(s in desk.stored for s in seqs[:-20]) / len(seqs[:-20])
    assert covered > 0.97, f"{covered:.0%}"


def test_made_up_lines_are_tried_again_and_then_left_plain(desk):
    def liar(n, _, balls):
        return [{"seq": b["seq"], "text": "Kohli smashes it 110 metres!"} for b in balls]
    desk.run(liar)
    assert desk.stored == {}
    assert sum(n for *_, n in desk.asked) < 1300, "five tries a ball, not for ever"


def test_a_line_that_only_repeats_the_ball_gets_two_more_chances(desk):
    simple = []

    def dull(n, _, balls):
        simple.extend(b["seq"] for b in balls if b.get("tone") == "simple")
        return [{"seq": b["seq"], "text": b["what"] + "."} for b in balls]
    seqs = desk.run(dull)
    assert sum(n for *_, n in desk.asked) > 2 * len(seqs), "a better line is asked for, twice"
    assert len(simple) == len(set(simple)) > 200, "then a plain one, and that is taken"
    assert sum(s in desk.stored for s in seqs[:-20]) / len(seqs[:-20]) > 0.95, "but a dull AI line is still an AI line"


def test_nobody_watching_means_fewer_and_larger_calls(desk):
    seqs = desk.run(fine, watching=lambda n: False)
    assert len(desk.asked) <= len(seqs) * 2.5 / 40 + 1 and max(n for *_, n in desk.asked) <= 16
    assert sum(s in desk.stored for s in seqs) / len(seqs) > 0.85


def test_when_the_bulk_model_is_down_an_audience_still_gets_ai_lines_from_the_others(desk):
    """The night this was written, Gemma answered "overloaded" for minutes on end."""
    seqs = desk.run(lambda n, model, balls: httpx.Response(503) if model == "gemma" else fine(n, model, balls))
    borrowed = [t for model, t, _ in desk.asked if model == "small-lite"]
    gaps = [b - a for a, b in zip(borrowed, borrowed[1:], strict=False)]
    assert min(gaps) >= 30 and len(borrowed) <= len(seqs) / 12, "sparingly: a free plan with 100 requests a day has to last"
    assert sum(s in desk.stored for s in seqs[:-20]) / len(seqs[:-20]) > 0.95


def test_an_outage_of_five_minutes_costs_no_ball_its_line(desk):
    seqs = desk.run(lambda n, model, balls: httpx.Response(503) if 20 < balls[-1]["seq"] <= 140 else fine(n, model, balls), watching=lambda n: False)
    assert sum(s in desk.stored for s in seqs[:-20]) / len(seqs[:-20]) > 0.98


def test_the_others_are_never_borrowed_when_nobody_watches(desk):
    desk.run(lambda n, model, balls: httpx.Response(503), watching=lambda n: False)
    assert {m for m, *_ in desk.asked} == {"gemma"}


@pytest.fixture
def database(tmp_path, monkeypatch):
    """An empty database for the commentators, and a function that creates its tables."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'a.db').as_posix()}")
    monkeypatch.setattr(commentary, "Session", async_sessionmaker(engine))
    monkeypatch.setattr(commentary, "WriteSession", async_sessionmaker(engine))

    async def create():
        async with engine.begin() as c:
            await c.run_sync(Base.metadata.create_all)
    return create


def test_balls_that_were_waiting_when_the_server_stopped_still_get_their_line(database):
    async def go():
        await database()
        st, rng = MatchState(FIXTURES[0]), random.Random(5)
        for _ in range(60):
            st, b = st.play(next_delivery(st, rng), at=0)
        first = st.balls[0]["seq"]
        async with commentary.WriteSession() as s:
            for b in st.balls:
                s.add(BallRow(match_id="demo", seq=b["seq"], round=b["round"], innings=1, over=b["over"], payload="{}", commentary="x", commentary_source="ai" if b["seq"] < first + 41 or b["seq"] == first + 50 else "rules"))
            await s.commit()
        desk = commentary.Commentator(type("R", (), {"id": "demo", "state": st})())
        await desk.add(None, st.balls[-1])  # the first ball after the restart
        await desk._resume()
        return [s - first for s in desk.waiting]
    assert asyncio.run(go()) == [*range(41, 50), *range(51, 60)]


def test_the_allowance_survives_a_restart(database, monkeypatch):
    clock = Clock(monkeypatch)

    async def go():
        await database()
        a = commentary.Allowance(burst=3, per_day=86_400)
        await a.load()
        first = [await a.take() for _ in range(5)]
        b = commentary.Allowance(burst=3, per_day=86_400)  # the server went to sleep and woke up
        await b.load()
        second = await b.take()
        clock.now += 2
        return first, second, [await b.take() for _ in range(3)]
    assert asyncio.run(go()) == ([True, True, True, False, False], False, [True, True, False])


def test_the_innings_card_goes_out_at_once_and_the_ai_version_replaces_it(database, monkeypatch):
    replies = iter([None, {"headline": "Whitmore made 99", "highlights": ["bogus"]}, {"headline": "A chase to remember for both sides", "highlights": ["top_scorer:AUS", "turning_point", "boundaries:AUS"]}])
    asked, out = [], []

    async def ask_json(system, data, *, use, **_):
        asked.append(use[0].model)
        return next(replies)
    llm = LLM()
    llm.story, llm.bulk = [Endpoint("gemini", "k", "writer", refused=True, closed_until=1e12)], [Endpoint("gemini", "k", "gemma")]
    monkeypatch.setattr(llm, "ask_json", ask_json)
    monkeypatch.setattr(commentary, "llm", llm)
    monkeypatch.setattr(commentary, "watched", lambda _: True)
    monkeypatch.setattr(commentary, "SUMMARY_TRIES", (0, 0.01, 0.01, 0.01))

    async def go():
        await database()
        st, rng = MatchState(FIXTURES[0]), random.Random(5)
        while not st.finished:
            st, b = st.play(next_delivery(st, rng), at=0)

        async def publish(m):
            out.append(m["summary"])
        await commentary.summarise(type("R", (), {"id": "demo", "state": st, "publish": staticmethod(publish)})(), b)
    asyncio.run(go())
    assert [(s["source"], len(s["highlights"])) for s in out] == [("rules", 3), ("ai", 3)] and out[1]["headline"] == "A chase to remember for both sides"
    assert asked == ["gemma"] * 3, "the best writers are used up, so the one for commentary is asked"


@pytest.mark.parametrize("winner,headline,fits", [
    ("IND", "India defend it in style", True), ("IND", "Australia storm home", False), ("AUS", "Australia storm home", True), ("AUS", "Australia fall short", False), ("IND", "Australia fall short", True), ("IND", "India crumble under pressure", False),
    ("IND", "India beat Australia with room to spare", True), ("IND", "Australia secure a dominant victory over India", False), ("IND", "Australia fall short against India", True), ("IND", "India fall short against Australia", False), ("IND", "A win to remember", True), (None, "India win it", False), (None, "India set up a lively chase", True), ("IND", "India win by 34", False), ("IND", "Kohli leads India home", False), ("IND", "Rathore leads the way for India", True),
])
def test_a_headline_has_the_right_winner(winner, headline, fits):
    ball = {"battingTeam": "AUS", "bowlingTeam": "IND", "result": winner and {"winner": winner, "text": "x"}}
    assert commentary.headline_fits(headline, "India won by some runs", {"a": "India's top scorer is Arjun Rathore. Australia made few."}, ball) is fits
