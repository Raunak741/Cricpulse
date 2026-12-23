"""Real scores: read correctly, one request for everybody, inside the daily budget, and the key stays secret.

The provider is a stand-in on this machine that answers in the shape shown in its own documentation.
"""

import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from conftest import Server

from app.services import real_scores as rs

KEY = "11111111-2222-3333-4444-555555555555"


def entry(ms="live", t1="India [IND]", t2="Australia [AUS]", s1="164/4 (17.2)", s2="", hours=-2.0, **more):
    at = datetime.fromtimestamp(time.time() + hours * 3600, UTC).strftime("%Y-%m-%dT%H:%M:%S")
    return {
        "id": f"{t1}{t2}{hours}",
        "dateTimeGMT": at,
        "matchType": "t20",
        "status": "India opt to bat",
        "ms": ms,
        "t1": t1,
        "t2": t2,
        "t1s": s1,
        "t2s": s2,
        "t1img": "https://example.com/a.png",
        "t2img": "https://example.com/b.png",
        "series": "Test series",
        **more,
    }


class Provider:
    def __init__(self):
        self.answer, self.calls, self.delay, outer = {"status": "success", "data": [entry()]}, [], 0.0, self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.calls.append(parse_qs(urlparse(self.path).query)["apikey"][0])
                time.sleep(outer.delay)
                body = outer.answer if isinstance(outer.answer, bytes) else json.dumps(outer.answer).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.http.server_port}/v1/cricScore"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


@pytest.fixture
def provider():
    p = Provider()
    yield p
    p.http.shutdown()


@pytest.fixture
def clock(monkeypatch):
    """Move time forward without waiting for it."""
    skew = {"s": 0.0}
    real = time.time
    monkeypatch.setattr(rs, "time", type("T", (), {"time": staticmethod(lambda: real() + skew["s"])}))
    return skew


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A database of its own for each test."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.db import Base

    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'r.db').as_posix()}")

    async def make():
        async with engine.begin() as c:
            await c.run_sync(Base.metadata.create_all)
        await engine.dispose()

    asyncio.run(make())
    monkeypatch.setattr(rs, "WriteSession", async_sessionmaker(engine, expire_on_commit=False))
    monkeypatch.setattr(rs, "IS_SQLITE", True)


# ---- reading ---------------------------------------------------------------------
def test_reads_the_documented_answer():
    m = rs.parse(
        [
            {
                "id": "0967387f",
                "dateTimeGMT": "2022-05-17T14:00:00",
                "matchType": "t20",
                "status": "Sunrisers Hyderabad won by 3 runs",
                "ms": "result",
                "t1": "Mumbai Indians [MI]",
                "t2": "Sunrisers Hyderabad [SRH]",
                "t1s": "190/7 (20)",
                "t2s": "193/6 (20)",
                "t1img": "x",
                "t2img": "y",
            }
        ]
    )
    assert m == [
        {
            "id": "0967387f",
            "state": "finished",
            "startsAt": 1652796000000,
            "format": "T20",
            "series": None,
            "note": "Sunrisers Hyderabad won by 3 runs",
            "teams": [
                {"name": "Mumbai Indians", "code": "MI", "score": "190/7", "overs": "20"},
                {"name": "Sunrisers Hyderabad", "code": "SRH", "score": "193/6", "overs": "20"},
            ],
        }
    ]


def test_odd_entries_are_skipped_and_odd_scores_survive():
    good = entry(t1="Mumbai", s1="", s2="300/10 & 120/3 (30.4)")
    out = rs.parse([None, 7, {}, entry(ms="mystery"), entry(t1=None), entry(t2="Tbc"), entry(dateTimeGMT="soon"), good])
    assert len(out) == 1
    assert out[0]["teams"][0] == {"name": "Mumbai", "code": "MUM", "score": None, "overs": None}
    assert out[0]["teams"][1]["score"] == "300/10 & 120/3" and out[0]["teams"][1]["overs"] == "30.4"
    for bad in (None, {}, "text"):
        with pytest.raises(ValueError):
            rs.parse(bad)


def test_the_start_time_in_words_beats_a_wrong_time_field():
    def starts(field, words):
        ms = rs.parse([entry(ms="fixture", dateTimeGMT=field, status=words)])[0]["startsAt"]
        return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%d %H:%M")

    # As sent on 22 December 2026 for New Zealand v Bangladesh Women, which began at 22:00 GMT.
    assert starts("2026-12-23T02:00:00", "Match starts at Dec 22, 22:00 GMT") == "2026-12-22 22:00"
    assert starts("2027-01-01T03:00:00", "Match starts at Dec 31, 23:30 GMT") == "2026-12-31 23:30"
    for useless in (
        "Match not started",
        "Match starts at Dec 12, 22:00 GMT",
        "Match starts at Feb 31, 25:99 GMT",
        None,
    ):
        assert starts("2026-12-23T02:00:00", useless) == "2026-12-23 02:00"


def test_well_known_matches_come_first_and_old_ones_go():
    now = time.time()
    raw = [
        entry(t1="Club A", t2="Club B", hours=-1),
        entry(t1="England [ENG]", t2="Pakistan [PAK]", hours=-3),
        entry(t1="India Women [INDW]", t2="Club C", hours=-4),
        entry(ms="fixture", t1="Late", t2="Club", hours=60),
        entry(ms="fixture", t1="Soon", t2="Club", hours=2),
        entry(ms="fixture", t1="Next week", t2="Club", hours=160),
        entry(ms="result", t1="Yesterday", t2="Club", hours=-24),
        entry(ms="result", t1="Long ago", t2="Club", hours=-24 * 7),
    ]
    names = [m["teams"][0]["name"] for m in rs.pick(rs.parse(raw), now)]
    assert names == ["India Women", "England", "Club A", "Soon", "Late", "Yesterday"]


def test_how_long_a_copy_lasts():
    now = time.time()

    def wait(*raw):
        return rs.wait_for(rs.parse(list(raw)), now)

    assert wait(entry()) == rs.WHILE_LIVE
    assert wait() == rs.WHILE_QUIET
    assert wait(entry(ms="fixture", hours=10)) == rs.WHILE_QUIET
    assert 14 * 60 < wait(entry(ms="fixture", hours=0.25)) <= 15 * 60  # look again when it starts
    assert wait(entry(ms="fixture", hours=-1)) == rs.WHILE_LIVE  # should have started by now


# ---- the budget ------------------------------------------------------------------
def test_a_whole_day_of_watching_stays_inside_the_budget(provider, store, clock):
    async def day():
        r = rs.RealScores(KEY, provider.url, 95)
        gaps, last = [], 0
        for minute in range(24 * 60):
            clock["s"] = minute * 60.0
            if minute == 300:
                r = rs.RealScores(KEY, provider.url, 95)  # a restart must not bring a new budget
            v = await r.view()
            if r._job:
                await r._job
            if len(provider.calls) > last:
                last = len(provider.calls)
                gaps.append(minute)
            assert v["matches"] and not v["stale"]
        return gaps

    at = asyncio.run(day())
    assert 80 <= len(provider.calls) <= 95
    first_innings_and_chase = [m for m in at if m <= 240]
    assert all(
        b - a <= 6 for a, b in zip(first_innings_and_chase, first_innings_and_chase[1:])
    )  # every 5 minutes through a T20


def test_failures_keep_the_last_scores_then_call_them_old(provider, store, clock):
    async def go():
        r = rs.RealScores(KEY, provider.url, 95)
        assert (await r.view())["matches"]
        provider.answer = b"<html>down for maintenance</html>"
        seen = []
        for minutes in (6, 12, 20, 50):
            clock["s"] = minutes * 60.0
            v = await r.view()
            await r._job
            seen.append((len(v["matches"]), v["stale"]))
        return seen, len(provider.calls)

    seen, calls = asyncio.run(go())
    assert seen == [(1, False), (1, False), (1, False), (1, True)]
    assert calls <= 4  # a failing provider is asked every ten minutes, not every visit


def test_a_refusal_waits_an_hour_but_a_new_key_is_tried_at_once(provider, store, clock, caplog):
    provider.answer = {"apikey": KEY, "status": "failure", "reason": f"Subscription invalid {KEY}"}

    async def go():
        r = rs.RealScores(KEY, provider.url, 95)
        v = await r.view()
        assert v["on"] and v["matches"] == [] and v["ageSeconds"] is None
        clock["s"] = 50 * 60.0
        await r.view()
        assert len(provider.calls) == 1
        provider.answer = {"status": "success", "data": [entry()]}
        new = rs.RealScores(" 99999999-2222-3333-4444-555555555555\n", provider.url, 95)
        assert (await new.view())["matches"]

    asyncio.run(go())
    assert provider.calls == [KEY, "99999999-2222-3333-4444-555555555555"]
    assert "Subscription invalid" in caplog.text and KEY not in caplog.text


def test_a_key_pasted_untidily_still_works_and_a_wrong_one_is_never_sent(provider, store):
    for pasted in (f'"{KEY}"', f"CRICKET_API_KEY={KEY}", f"  {KEY}. \n", f"apikey: '{KEY}'"):
        assert rs.RealScores(pasted, provider.url, 95).key == KEY
    wrong = rs.RealScores("my-password-1", provider.url, 95)
    assert not wrong.on and "13 characters" in wrong.state and "my-password-1" not in wrong.state
    assert asyncio.run(wrong.view())["on"] is False and provider.calls == []


# ---- through real servers -----------------------------------------------------------
def test_a_crowd_on_two_servers_costs_one_request(provider, tmp_path):
    provider.delay = 0.5
    env = {"CRICKET_API_KEY": KEY, "CRICKET_API_URL": provider.url}
    a, b = Server(tmp_path / "x.db", **env), Server(tmp_path / "x.db", **env)
    try:
        with ThreadPoolExecutor(40) as pool:
            got = list(pool.map(lambda i: httpx.get((a, b)[i % 2].url + "/api/real-matches", timeout=20), range(40)))
        assert all(r.status_code == 200 for r in got) and len(provider.calls) == 1
        assert all(KEY not in r.text for r in got)
        full = [r.json() for r in got if r.json()["matches"]]
        assert len(full) >= 20 and full[0]["matches"][0]["teams"][0]["score"] == "164/4"
        ids = [m["id"] for m in httpx.get(a.url + "/api/matches").json()["matches"]]
        assert "demo" in ids and full[0]["matches"][0]["id"] not in ids  # never mixed into the tested list
        assert httpx.get(a.url + "/api/matches").json()["realScores"] is True
    finally:
        a.stop()
        b.stop()
    for s in (a, b):
        s.log.seek(0)
        assert KEY not in s.log.read()


def test_without_a_key_the_section_is_off(tmp_path):
    s = Server(tmp_path / "off.db")
    try:
        assert httpx.get(s.url + "/api/real-matches").json() == {
            "on": False,
            "matches": [],
            "ageSeconds": None,
            "stale": False,
            "source": rs.SOURCE,
        }
        assert httpx.get(s.url + "/api/matches").json()["realScores"] is False
    finally:
        s.stop()
