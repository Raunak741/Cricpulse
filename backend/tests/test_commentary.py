"""Every ball gets an AI line, also when the AI is having a bad day."""

import asyncio
import json
import random
import re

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
        monkeypatch.setattr(
            commentary,
            "time",
            type("T", (), {"monotonic": staticmethod(lambda: self.now), "time": staticmethod(lambda: self.now)}),
        )


@pytest.fixture
def desk(monkeypatch):
    """A commentator for a whole match, a scripted model, and what ends up stored."""
    clock, stored, asked = Clock(monkeypatch), type("Stored", (dict,), {"when": {}})(), []

    async def store(self, rows):
        stored.update({r["seq"]: r["text"] for r in rows})

    monkeypatch.setattr(commentary.Commentator, "_store", store)

    async def take():
        return True

    allowance = type("A", (), {"take": staticmethod(take)})()
    monkeypatch.setattr(commentary, "allowance", allowance)
    monkeypatch.setattr(commentary.Commentator, "FRESH", 0)  # these models know one sentence, and may repeat it
    llm = LLM()
    llm.bulk, llm.loan = [Endpoint("gemini", "k", "gemma")], [Endpoint("gemini", "k", "small-lite")]
    monkeypatch.setattr(commentary, "llm", llm)

    def run(reply, watching=lambda n: True, seed=5):
        async def handler(req):
            model, balls = (
                req.url.path.split("/")[-1].split(":")[0],
                json.loads(json.loads(req.content)["contents"][0]["parts"][0]["text"])["balls"],
            )
            asked.append((model, clock.now, len(balls)))
            out = reply(len(asked), model, balls)
            return (
                out
                if isinstance(out, httpx.Response)
                else httpx.Response(
                    200, json={"candidates": [{"content": {"parts": [{"text": json.dumps({"lines": out})}]}}]}
                )
            )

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
                for e in (*llm.bulk, *llm.loan):
                    e.closed_until = (
                        min(e.closed_until, 0) if e.closed_until < 1e8 else e.closed_until
                    )  # rests are over by the next ball, unless for good
                await desk.add(None, b)
                await desk.quick()
                await desk.steady()
                stored.when = {seq: clock.now for seq in stored.keys() - stored.when.keys()} | stored.when
                clock.now += 2.5
            return [b["seq"] for b in st.balls]

        return asyncio.run(go())

    return type("Desk", (), {"run": staticmethod(run), "stored": stored, "asked": asked, "llm": llm})


FINE = "{bowler} likes the look of that, and {batter} has some thinking to do."


def fine(_, __, balls):
    return [{"seq": b["seq"], "a": FINE.format(**b), "b": "The plan is clear to everybody now."} for b in balls]


def both(line, second="Kohli would be proud."):
    """A model that writes these two lines for every ball."""
    return lambda n, model, balls: [{"seq": b["seq"], "a": line.format(**b), "b": second.format(**b)} for b in balls]


def test_an_audience_gets_its_lines_while_the_balls_are_fresh(desk):
    """The slow model alone needed 40 seconds, and by then the ball was 16 places down the screen."""
    seqs = desk.run(fine)
    assert set(seqs[:-6]) <= set(desk.stored), "only the last few are still waiting for the next call"
    waited = [desk.stored.when[s] - (1000 + 2.5 * n) for n, s in enumerate(seqs) if s in desk.stored]
    assert max(waited) <= 10 and sum(waited) / len(waited) < 5
    assert {m for m, *_ in desk.asked} == {"small-lite"} and len(desk.asked) <= len(seqs) / 3, (
        "few calls: they are counted by the day"
    )


def test_the_slow_model_does_what_the_checks_refused_from_the_quick_one(desk):
    seqs = desk.run(
        lambda n, model, balls: [
            r
            if model == "gemma" or r["seq"] % 3
            else r | {"a": "Kohli would be proud.", "b": "Kohli smashes it 110 metres!"}
            for r in fine(n, model, balls)
        ]
    )
    slow = [n for model, _, n in desk.asked if model == "gemma"]
    assert set(seqs[:-12]) <= set(desk.stored) and sum(slow) < len(seqs) * 0.45


@pytest.mark.parametrize("why", ["used up", "over the allowance"])
def test_without_the_quick_models_the_slow_one_does_every_ball(desk, why, monkeypatch):
    if why == "used up":
        desk.llm.loan = []
    else:

        async def no():
            return False

        monkeypatch.setattr(commentary, "allowance", type("A", (), {"take": staticmethod(no)})())
    seqs = desk.run(fine)
    assert set(seqs[:-6]) <= set(desk.stored) and {m for m, *_ in desk.asked} == {"gemma"}
    assert max(n for *_, n in desk.asked) <= 8, "half as many balls are back in half the time"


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


def test_on_a_bad_afternoon_most_balls_still_get_a_good_ai_line(desk):
    """23 December, 3 pm: Google's big free model answered 17 of 68 calls, and of 16 lines 3 were false and 5 dull."""
    rng = random.Random(4)
    desk.llm.loan = []

    def line(b):
        luck = rng.random()
        return (
            "Kohli smashes it 110 metres!"
            if luck < 0.2
            else f"That ball goes from {b['bowler']} to {b['batter']}."
            if luck < 0.5
            else FINE.format(**b)
        )

    def reply(n, _, balls):
        if rng.random() < 0.75:
            return httpx.Response(503)
        return [{"seq": b["seq"], "a": line(b), "b": line(b)} for b in balls]

    seqs = desk.run(reply)
    covered = sum(s in desk.stored for s in seqs[:-20]) / len(seqs[:-20])
    print(f"covered {covered:.0%} with {len(desk.asked)} calls")
    assert covered > 0.85, f"{covered:.0%}"


@pytest.mark.parametrize(
    "what,line",
    [
        ("false", "Kohli smashes it 110 metres!"),
        ("says nothing", "That ball goes from {bowler} to {batter}."),
        ("reads out a figure that nobody gave", "{batter} is the one to watch, and 0 is not his favourite number."),
    ],
)
def test_the_ai_has_to_beat_our_own_line(desk, what, line):
    """Before, a dull line of the AI replaced a good one of ours in the end, "because it is the AI's"."""
    seqs = desk.run(both(line, second=line))
    kept = [text for text in desk.stored.values() if "0 is not" not in text]
    assert not kept and len(desk.stored) < len(seqs) / 5, "a figure may come with a ball at a turning point"
    assert sum(n for *_, n in desk.asked) < 1300, "five tries a ball, not for ever"


def test_the_better_of_two_lines_is_taken(desk):
    seqs = desk.run(both("Kohli would be proud.", second=FINE))
    assert set(seqs[:-6]) <= set(desk.stored) and all("likes the look" in x for x in desk.stored.values())


def test_the_model_hears_two_of_our_lines_for_every_ball_and_may_not_copy_them(desk):
    """They set the tone: true for this ball, without a figure, and not the line that the fan is reading."""
    heard = {}

    def parrot(n, _, balls):
        for b in balls:
            heard.setdefault(b["seq"], []).append(b["like"])
        return [{"seq": b["seq"], "a": b["like"][0], "b": b["like"][1].replace(" the ", " a ")} for b in balls]

    seqs = desk.run(parrot)
    assert desk.stored == {}, "our own words with the AI's star on them"
    assert all(
        len(set(pair)) == 2 and not re.search(r"\d", " ".join(pair)) for pairs in heard.values() for pair in pairs
    )
    assert len(heard) == len(seqs) and sum(
        len({*pairs[0]} & {*pairs[1]}) == 0 for pairs in heard.values() if pairs[1:]
    ) > 0.5 * len(seqs), "others at the next try"


def test_the_log_says_who_wrote_what_and_why_a_line_was_refused(desk, caplog):
    """Without this, nobody noticed for hours that one model wrote a quarter of its lines wrong."""
    caplog.set_level("INFO", "cricpulse.commentary")
    desk.run(
        lambda n, model, balls: [
            {
                "seq": b["seq"],
                "a": f"{b['bowler']} smashes that one away, and the crowd can relax."
                if b["seq"] % 2
                else f"{b['bowler']} nudges it away.",
            }
            for b in balls
        ]
    )
    said = caplog.text
    assert (
        "refused, the bowler did not bat" in said
        and "refused, nobody said anything about 'crowd'" in said
        and "refused" in said.split("balls by small-lite: ")[1].split("\n")[0]
        and "balls by gemma: " in said
    )
    assert desk.stored == {}


@pytest.mark.parametrize("fresh,repeated", [(0, "most"), (12, "hardly any")])
def test_the_same_words_do_not_come_back_for_a_dozen_balls(desk, monkeypatch, fresh, repeated):
    """A model with 36 sentences. In one call it uses each once, but it starts from the same one every time: it does not
    know what it said in the call before. So it has to be told."""
    monkeypatch.setattr(commentary.Commentator, "FRESH", fresh)
    how = "calm neat sharp smart brave clever noble honest bold rare quiet wise crisp proper patient careful relaxed cheeky fresh grand steady stern lively eager polite modest sincere tricky funny proud serious sensible earnest curious merry tense"
    what = "moment idea answer contest battle duel thought plan look question story lesson scene choice puzzle response gesture reply exchange argument message promise statement attempt effort habit attitude mood test bargain task job riddle chat debate deal"
    ways, said = [f"What a {h} {w} that is" for h, w in zip(how.split(), what.split(), strict=True)], []
    ask = commentary.llm.ask_json

    async def listen(system, payload, **more):
        said[:] = payload.get("said", [])
        return await ask(system, payload, **more)

    def reply(n, _, balls):
        free = [w for w in ways if not any(w.lower() in words for words in said)]
        return [{"seq": b["seq"], "a": f"{free[i]} for {b['bowler']}."} for i, b in enumerate(balls)]

    monkeypatch.setattr(commentary.llm, "ask_json", listen)
    lines = [re.match(r"What a \w+ \w+", desk.stored.get(s, "") or "-") for s in desk.run(reply)]
    said_at = {i: m[0] for i, m in enumerate(lines) if m}
    again = sum(any(said_at.get(j) == x for j in range(i - 12, i)) for i, x in said_at.items()) / len(said_at)
    assert len(said_at) / len(lines) > 0.85, "every ball still gets its line"
    assert again > 0.9 if repeated == "most" else again < 0.15, (
        f"{again:.0%} of the lines were used in the dozen balls before"
    )


def test_nobody_watching_means_fewer_and_larger_calls(desk):
    seqs = desk.run(fine, watching=lambda n: False)
    assert len(desk.asked) <= len(seqs) * 2.5 / 40 + 1 and max(n for *_, n in desk.asked) <= 16
    assert sum(s in desk.stored for s in seqs) / len(seqs) > 0.85


def test_when_the_bulk_model_is_down_an_audience_still_gets_ai_lines_from_the_others(desk):
    """The night this was written, Gemma answered "overloaded" for minutes on end."""
    seqs = desk.run(lambda n, model, balls: httpx.Response(503) if model == "gemma" else fine(n, model, balls))
    quick = [t for model, t, _ in desk.asked if model == "small-lite"]
    gaps = [b - a for a, b in zip(quick, quick[1:], strict=False)]
    assert min(gaps) >= 5 and len(quick) <= len(seqs) / 3, "sparingly: a free plan has to last"
    assert sum(s in desk.stored for s in seqs[:-20]) / len(seqs[:-20]) > 0.95


def test_an_outage_of_five_minutes_costs_no_ball_its_line(desk):
    seqs = desk.run(
        lambda n, model, balls: httpx.Response(503) if 20 < balls[-1]["seq"] <= 140 else fine(n, model, balls),
        watching=lambda n: False,
    )
    assert sum(s in desk.stored for s in seqs[:-20]) / len(seqs[:-20]) > 0.98


def test_the_others_are_never_borrowed_when_nobody_watches(desk):
    desk.run(lambda n, model, balls: httpx.Response(503), watching=lambda n: False)
    assert {m for m, *_ in desk.asked} == {"gemma"}


def test_a_tab_in_the_background_is_a_viewer_but_no_audience(monkeypatch):
    """The AI's quick calls are few a day, and a forgotten tab would use them all."""
    from app.hub import Client, Hub, MatchLog
    from app.services import presence

    hub, clock = Hub(), type("T", (), {"monotonic": staticmethod(lambda: 500.0)})
    monkeypatch.setattr(presence, "hub", hub)
    monkeypatch.setattr(presence, "time", clock)
    monkeypatch.setattr(presence, "_counts", {})
    monkeypatch.setattr(presence, "_touched", {})
    fan = Client(None, MatchLog(), 0)
    hub.add("demo", fan)
    assert (presence.total("demo"), presence.watched("demo")) == (1, True)
    fan.looking = False
    assert (presence.total("demo"), presence.watched("demo")) == (1, False)
    presence.record("demo", "another server", count=3, looking=0)
    assert (presence.total("demo"), presence.watched("demo")) == (4, False)
    presence.record("demo", "another server", count=3, looking=1)
    assert presence.watched("demo")


def test_the_server_hears_whether_a_fan_is_looking():
    from app.hub import Client, MatchLog
    from app.routers import ws

    said = iter(
        [
            '{"type":"look","on":false}',
            '{"type":"look","on":true}',
            '{"type":"look","on":false}',
            '{"type":"look"}',
            None,
        ]
    )
    fan, seen = Client(None, MatchLog(), 0), []

    class Socket:
        async def receive(self):
            seen.append(fan.looking)
            text = next(said)
            return {"type": "websocket.receive", "text": text} if text else {"type": "websocket.disconnect"}

    asyncio.run(ws._read(Socket(), fan))
    assert seen == [True, False, True, False, True]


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
                s.add(
                    BallRow(
                        match_id="demo",
                        seq=b["seq"],
                        round=b["round"],
                        innings=1,
                        over=b["over"],
                        payload="{}",
                        commentary="x",
                        commentary_source="ai" if b["seq"] < first + 41 or b["seq"] == first + 50 else "rules",
                    )
                )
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
    replies = iter(
        [
            None,
            {"headline": "Whitmore made 99", "highlights": ["bogus"]},
            {
                "headline": "A chase to remember for both sides",
                "highlights": ["top_scorer:AUS", "turning_point", "boundaries:AUS"],
            },
        ]
    )
    asked, out = [], []

    async def ask_json(system, data, *, use, **_):
        asked.append(use[0].model)
        return next(replies)

    llm = LLM()
    llm.story, llm.bulk = (
        [Endpoint("gemini", "k", "writer", refused=True, closed_until=1e12)],
        [Endpoint("gemini", "k", "gemma")],
    )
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
    assert [(s["source"], len(s["highlights"])) for s in out] == [("rules", 3), ("ai", 3)] and out[1][
        "headline"
    ] == "A chase to remember for both sides"
    assert asked == ["gemma"] * 3, "the best writers are used up, so the one for commentary is asked"


@pytest.mark.parametrize("answers", ["all", "one is missing", "none"])
def test_the_judge_is_asked_about_every_line_and_may_be_silent(monkeypatch, answers):
    from app.services import commentary_judge

    llm, seen = LLM(), {}
    llm.fast = [Endpoint("gemini", "k", "gemini-decision-2"), Endpoint("gemini", "k", "small-lite")]

    async def handler(req):
        body = json.loads(req.content)
        seen.update(body["questions"])
        got = {k: {"noul": 0.9 if k == "b2-invented" else 0.1} for k in body["questions"]}
        if answers == "one is missing":
            del got["b1-broken"]
        return httpx.Response(200, json={"answers": got}) if answers != "none" else httpx.Response(503)

    llm.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(commentary_judge, "llm", llm)
    st = MatchState(FIXTURES[0])
    _, b = st.play(next_delivery(st, random.Random(1)), at=0)
    out = asyncio.run(commentary_judge.doubts({"b1": (b, "Here we go."), "b2": (b, "Gill hits it over the moon.")}))
    assert len(seen) == 4 and all(b["batter"] in q["instructions"] for q in seen.values())
    second = {"b2": {"invented": 0.9, "broken": 0.1}}
    assert (
        out == {"all": {"b1": {"invented": 0.1, "broken": 0.1}} | second, "one is missing": second, "none": {}}[answers]
    )


def test_everybody_can_see_what_the_ai_was_not_allowed_to_say(desk, monkeypatch):
    """The page where anybody can put the site to the test shows it, with the reason."""
    from app.answers import Status
    from app.services import status

    monkeypatch.setattr(status, "llm", desk.llm)
    desk.llm.fast = desk.llm.loan
    monkeypatch.setattr(commentary, "tally", commentary.Counter())
    monkeypatch.setattr(commentary, "overruled", commentary.deque(maxlen=12))
    seqs = desk.run(both("Kohli would be proud.", second=FINE))
    seen = Status.model_validate(status.view()).model_dump()
    assert seen["commentary"]["shown"] == len(desk.stored) > 200 and seen["commentary"]["refused"] >= len(desk.stored)
    first = seen["commentary"]["overruled"][0]
    assert (
        len(seen["commentary"]["overruled"]) == 12
        and first["line"] == "Kohli would be proud."
        and "Kohli" in first["why"]
    )
    assert first["ball"].count(" to ") >= 1 and len(seqs) > 200
    (quick,) = [m for m in seen["models"] if m["name"] == "small-lite"]
    assert quick["good"] == len(desk.asked) and quick["failed"] == 0 and not quick["resting"]


def test_a_foul_line_is_neither_shown_nor_quoted(desk, monkeypatch):
    monkeypatch.setattr(commentary, "overruled", commentary.deque(maxlen=12))
    desk.run(both("{batter} is a bloody idiot.", second="{batter} is a bastard."))
    assert not commentary.overruled and not desk.stored


def test_a_line_that_the_second_model_doubts_is_not_shown(desk, monkeypatch):
    """It has passed every check, and still nobody would say that. The ball gets another try, and until then ours stays."""
    asked = []

    async def doubts(lines):
        asked.extend(line for _, line in lines.values())
        odd = {key: 0.9 if "hangs off the bat" in line else 0.1 for key, (_, line) in lines.items()}
        return {key: {"invented": 0.2, "broken": p} for key, p in odd.items()}

    monkeypatch.setattr(commentary, "doubts", doubts)
    monkeypatch.setattr(commentary, "tally", commentary.Counter())
    monkeypatch.setattr(commentary, "overruled", commentary.deque(maxlen=12))
    first = set()

    def reply(n, _, balls):
        odd = {b["seq"] for b in balls if b["seq"] % 3 == 0} - first
        first.update(odd)
        return [
            {
                "seq": b["seq"],
                "a": f"{b['batter']} hangs off the bat for a quiet word." if b["seq"] in odd else FINE.format(**b),
            }
            for b in balls
        ]

    seqs = desk.run(reply)
    assert set(seqs[:-12]) <= set(desk.stored) and all("hangs off" not in x for x in desk.stored.values())
    assert commentary.tally == {"kept": len(desk.stored), "refused": len(first)} and len(first) > 70
    assert commentary.overruled[0]["why"] == "a second AI stumbles over the English" and len(asked) == len(
        desk.stored
    ) + len(first)


@pytest.mark.parametrize(
    "invented,broken,why",
    [
        (0.69, 0.59, ""),
        (0.7, 0.1, "a second AI thinks that this is made up"),
        (0.1, 0.6, "a second AI stumbles over the English"),
    ],
)
def test_how_sure_the_second_model_has_to_be(invented, broken, why):
    from app.services.commentary_judge import objection

    assert objection({"invented": invented, "broken": broken}) == why
