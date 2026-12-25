"""Real cricket scores, shown beside the simulated match and never mixed into it.

The provider's free plan allows 100 requests a day, so a fan's visit never becomes a request of its own.
Every fan on every server reads one copy kept in the database. It is refreshed only while somebody is
looking, by whichever server claims the row first, and only while the day's budget lasts. The budget is
stored with the copy, so restarting the server does not hand out a new one.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from ..config import settings
from ..db import IS_SQLITE, Kv, WriteSession

log = logging.getLogger("cricpulse.real")

ROW = "real_scores"
MINUTE, HOUR, DAY = 60, 3600, 86_400
WHILE_LIVE, WHILE_QUIET = 5 * MINUTE, 30 * MINUTE
AFTER_ERROR, AFTER_REFUSAL = 10 * MINUTE, HOUR
CLAIM, TIMEOUT = 20, 8  # a claim outlives the request it was made for
STALE = 45 * MINUTE  # older than this, a "live" score is no longer called live
KEY_SHAPE = re.compile(r"[0-9a-f]{8}-?(?:[0-9a-f]{4}-?){3}[0-9a-f]{12}", re.I)
SOURCE = {"name": "CricketData.org", "url": "https://cricketdata.org/"}

NATIONS = {
    "India",
    "Australia",
    "England",
    "New Zealand",
    "Pakistan",
    "South Africa",
    "Sri Lanka",
    "Bangladesh",
    "West Indies",
    "Afghanistan",
    "Ireland",
    "Zimbabwe",
}
LEAGUES = re.compile(
    r"indian premier league|women's premier league|big bash|\bsa ?20\b|the hundred|caribbean premier|pakistan super|"
    r"international league t20|ranji|vijay hazare|syed mushtaq|duleep",
    re.I,
)
STATES = {"live": "live", "fixture": "upcoming", "result": "finished"}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
FORMATS = {"t20": "T20", "odi": "ODI", "test": "Test", "t10": "T10"}


class Refused(Exception):
    """The provider answered, and the answer was no: a bad key, or the day's requests are used up."""


# ---- reading what the provider sends ------------------------------------------
def _text(v: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", v).strip()[:limit] if isinstance(v, str) else ""


def _team(name: Any, score: Any) -> dict[str, Any] | None:
    """'Mumbai Indians [MI]' and '190/7 (20)' become a name, a short name, a score and overs."""
    full = _text(name, 80)
    m = re.fullmatch(r"(.*?)\s*\[([^\]]*)\]", full)
    long, short = (m[1], m[2].strip()) if m else (full, "")
    if not long or long.lower() in ("tba", "tbc"):
        return None
    s = re.fullmatch(r"(.*?)\s*(?:\(([\d.]+)\))?", _text(score, 40))
    return {
        "name": long,
        "code": (short or long[:3]).upper()[:8],
        "score": (s and s[1]) or None,
        "overs": (s and s[2]) or None,
    }


def _starts(field: Any, note: Any) -> int | None:
    """The time field is sometimes hours out, while "Match starts at Dec 22, 22:00 GMT" beside it is right."""
    try:
        at = datetime.fromisoformat(str(field).removesuffix("Z")).replace(tzinfo=UTC)
    except ValueError:
        return None
    m = re.search(r"starts at ([A-Z][a-z]{2}) (\d{1,2}), (\d{1,2}):(\d{2}) GMT", str(note))
    if m and m[1] in MONTHS:
        for year in (at.year - 1, at.year, at.year + 1):  # the text has no year
            try:
                said = datetime(year, MONTHS.index(m[1]) + 1, int(m[2]), int(m[3]), int(m[4]), tzinfo=UTC)
            except ValueError:
                continue
            if abs(said - at) <= timedelta(hours=36):
                at = said
                break
    return int(at.timestamp() * 1000)


def parse(data: Any) -> list[dict[str, Any]]:
    """One odd entry is skipped. An answer that is not a list at all is an error."""
    if not isinstance(data, list):
        raise ValueError("the answer has no list of matches")
    out = []
    for x in data:
        if not isinstance(x, dict):
            continue
        state, starts = STATES.get(str(x.get("ms")).lower()), _starts(x.get("dateTimeGMT"), x.get("status"))
        home, away = _team(x.get("t1"), x.get("t1s")), _team(x.get("t2"), x.get("t2s"))
        if not (state and starts and home and away and x.get("id")):
            continue
        kind = _text(x.get("matchType"), 12)
        out.append(
            {
                "id": _text(str(x["id"]), 60),
                "state": state,
                "startsAt": starts,
                "format": FORMATS.get(kind.lower(), kind.capitalize()),
                "series": _text(x.get("series"), 100) or None,
                "note": _text(x.get("status"), 160) or None,
                "teams": [home, away],
            }
        )
    return out


def _interest(m: dict[str, Any]) -> int:
    sides = [t["name"].removesuffix(" Women") for t in m["teams"]]
    if "India" in sides:
        return 0
    if all(s in NATIONS for s in sides):
        return 1
    return 2 if LEAGUES.search(m["series"] or "") else 3


def pick(matches: list[dict[str, Any]], now: float) -> list[dict[str, Any]]:
    """The provider lists two weeks of cricket. Keep what a fan would look for today, best known first."""

    def group(state: str, after: float, before: float, limit: int) -> list[dict[str, Any]]:
        near = [m for m in matches if m["state"] == state and after <= m["startsAt"] / 1000 - now <= before]
        return sorted(near, key=lambda m: (_interest(m), abs(m["startsAt"] / 1000 - now)))[:limit]

    return (
        group("live", -6 * DAY, HOUR, 12)
        + sorted(group("upcoming", -3 * HOUR, 3 * DAY, 8), key=lambda m: m["startsAt"])
        + sorted(group("finished", -6 * DAY, 0, 8), key=lambda m: -m["startsAt"])
    )


def wait_for(matches: list[dict[str, Any]], now: float) -> float:
    """How long this copy is good for: short during play, longer when nothing is on, never past the next start."""
    if any(m["state"] == "live" for m in matches):
        return WHILE_LIVE
    starts = [m["startsAt"] / 1000 - now for m in matches if m["state"] == "upcoming"]
    return max(WHILE_LIVE, min([WHILE_QUIET, *starts]))


# ---- one copy for everybody ----------------------------------------------------
class RealScores:
    def __init__(self, key: str, url: str, per_day: int) -> None:
        # A key pasted with quotes, spaces or its name in front still works. Anything else is not sent at all.
        found = KEY_SHAPE.search(key)
        self.key, self.url = found[0] if found else "", url
        self.state = (
            "on"
            if found
            else "off"
            if not key.strip()
            else (
                f"off, because CRICKET_API_KEY is not a key: it has {len(key.strip())} characters, and should be 36 like xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
            )
        )
        # A bucket: up to `burst` requests close together, refilled over the day. Together never more than `per_day`.
        self.burst = max(1.0, per_day // 2)
        self.rate = max(1.0, per_day - self.burst) / DAY
        self.mark = hashlib.sha256(self.key.encode()).hexdigest()[:12]  # tells a new key from the old one
        self.copy = self._blank(0)
        self.look_at = 0.0
        self._job: asyncio.Task | None = None

    @property
    def on(self) -> bool:
        return bool(self.key)

    def _blank(self, now: float) -> dict[str, Any]:
        return {"mark": self.mark, "matches": [], "fetchedAt": None, "nextAt": 0, "level": self.burst, "levelAt": now}

    async def view(self) -> dict[str, Any]:
        if not self.on:
            return {"on": False, "matches": [], "ageSeconds": None, "stale": False, "source": SOURCE}
        if time.time() >= self.look_at:
            if self._job is None or self._job.done():
                self._job = asyncio.create_task(self._refresh())
            age = self._age()
            if age is None or age > 2 * WHILE_LIVE:  # too old to show without trying first
                await asyncio.wait({self._job}, timeout=TIMEOUT + 2)
        age = self._age()
        return {
            "on": True,
            "matches": self.copy["matches"],
            "ageSeconds": None if age is None else round(age),
            "stale": age is not None and age > STALE,
            "source": SOURCE,
        }

    def _age(self) -> float | None:
        at = self.copy["fetchedAt"]
        return None if at is None else max(0.0, time.time() - at)

    async def _refresh(self) -> None:
        try:
            if await self._claim():
                await self._fetch()
                await self._save()
            self.look_at = self.copy["nextAt"]
        except Exception as e:
            log.warning("could not refresh the real scores: %s", type(e).__name__)
            self.look_at = time.time() + CLAIM

    async def _claim(self) -> bool:
        """Read the shared copy, and take the right to refresh it if it is due and the budget allows."""
        now = time.time()
        insert = sqlite_insert if IS_SQLITE else pg_insert
        async with WriteSession() as s:
            await s.execute(insert(Kv).values(key=ROW, value=json.dumps(self._blank(now))).on_conflict_do_nothing())
            row = (await s.execute(select(Kv).where(Kv.key == ROW).with_for_update())).scalar_one()
            c = json.loads(row.value)
            if c["mark"] != self.mark:  # a new key brings its own requests, and may fix whatever was wrong
                c.update(mark=self.mark, nextAt=0, level=self.burst, levelAt=now)
            mine = False
            if now >= c["nextAt"]:
                c["level"], c["levelAt"] = min(self.burst, c["level"] + (now - c["levelAt"]) * self.rate), now
                mine = c["level"] >= 1
                if mine:
                    c["level"] -= 1
                c["nextAt"] = now + (CLAIM if mine else (1 - c["level"]) / self.rate)
            row.value = json.dumps(c)
            await s.commit()
        self.copy = c
        return mine

    async def _fetch(self) -> None:
        # The provider takes the key in the address and repeats it in its errors, so neither is ever logged.
        now, kind = time.time(), "no answer"
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as http:
                res = await http.get(self.url, params={"apikey": self.key})
            kind = f"{res.status_code} {res.headers.get('content-type', '')}"
            body = res.json()
            if not isinstance(body, dict) or body.get("status") != "success":
                raise Refused(_text(body.get("reason"), 100) if isinstance(body, dict) else "")
            matches = pick(parse(body.get("data")), now)
            self.copy = {**self.copy, "matches": matches, "fetchedAt": now, "nextAt": now + wait_for(matches, now)}
        except Refused as e:
            log.warning("the real scores provider refused: %s", str(e).replace(self.key, "[key]") or "no reason given")
            self.copy = {**self.copy, "nextAt": now + AFTER_REFUSAL}
        except (httpx.HTTPError, ValueError) as e:
            log.warning("the real scores provider did not answer properly: %s (%s)", type(e).__name__, kind)
            self.copy = {**self.copy, "nextAt": now + AFTER_ERROR}

    async def _save(self) -> None:
        async with WriteSession() as s:
            row = (await s.execute(select(Kv).where(Kv.key == ROW).with_for_update())).scalar_one()
            row.value = json.dumps(self.copy)
            await s.commit()


real_scores = RealScores(settings.cricket_api_key, settings.cricket_api_url, settings.cricket_calls_per_day)
