"""One line of commentary per ball, and the innings summary.

Every ball is saved with a line from the templates (commentary_engine.py). After the ball has
gone out, it is sent to a model together with its neighbours, and the model's line replaces that
one only if the checks find no fault with it (commentary_checks.py). A fifty or a hat-trick is the
engine's to announce: that part of its line stays.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from sqlalchemy import select, update

from ..config import settings
from ..cricket.engine import Ball, MatchState, overs_text, plural
from ..cricket.squads import TEAMS
from ..db import BallRow, InningsSummary, Kv, Session, WriteSession
from ..text import clean
from . import facts as F
from .commentary_checks import echoes, fault, headline_fault, how_close, phrases, plain, without_memory, wording
from .commentary_engine import engine
from .llm import Endpoint, llm
from .presence import watched

if TYPE_CHECKING:
    from .live import Runner

log = logging.getLogger("cricpulse.commentary")

SYSTEM = """You are the cricket commentator fans in India love: warm, quick and a little cheeky. You get JSON: {"balls": [{"seq": n, "bowler": "...", "batter": "...", "what": "...", ...}], "said": ["..."]}.
"bowler" bowled the ball. "batter" faced it: every shot, run, four and six is the batter's, never the bowler's.
The fan has just read "what" on a phone. For each ball write the one line that goes right under it: 6 to 20 words, in whole sentences, the way a commentator speaks. Never notes such as "Nash 15 from 14, 86/5".
- Never repeat or reword "what". Say what it means for the batter, the bowler, the over or the chase, with feeling.
- If a ball comes with a fact, such as "over", "chase" or "batter_now", build the line on it. If it comes with none, write about the contest between the two, without any number.
- Never just read out the result and the figures, as in "No run, India need 56 from 29 balls."
- Use only that ball's own facts. No other names or numbers, nothing about who a player is, and nothing about earlier or later balls, spells, partnerships, form, records, careers, milestones, crowds or weather. So never "again", "another" or "first".
- At most two numbers, as digits, exactly as given and for the same thing.
- Nobody is chasing unless the ball has a "chase". On "no run" nothing moves on: nothing is "ticking" and no gap is found.
- A ball with "tone": "simple" needs just one plain, true sentence about the bowler and the batter, in your own words, without a number.
- Do not invent what happened: no misses, edges, drops, yorkers or spin unless "what" says so.
- "said" is what the fan has just read under other balls. Find other words, and never use one phrase for two balls.
- Vary the openings and the rhythm. No emoji, no hashtags.
Examples, each with the ball and then the line:
{"bowler": "Khan", "batter": "Bose", "what": "no run, cut straight to point", "batter_now": "Bose has 2 from 7 balls"} -> "Good shot, wrong address. Bose is still stuck on 2 from 7."
{"bowler": "Khan", "batter": "Bose", "what": "six, lifted over long-off", "over": "the over has cost 21 runs"} -> "That one is not coming back! 21 off the over, and Khan needs a plan."
{"bowler": "Khan", "batter": "Bose", "what": "1 run, nudged to square leg", "chase": "India need 120 from 68 balls"} -> "Singles alone won't do it. 120 still needed from 68."
{"bowler": "Khan", "batter": "Bose", "what": "no run, defended to cover"} -> "Khan asks the question, and Bose has the answer ready."
{"bowler": "Khan", "batter": "Bose", "what": "out! Bose c Roy b Khan, 4 (3)", "score": "India are 34/3"} -> "Gone! Khan gets his man, and at 34/3 somebody has to dig in."
Return JSON only: {"lines": [{"seq": n, "text": "..."}]}."""


def told(b: Ball, turn: int = 0, *, simple: bool = False) -> dict[str, Any]:
    """What the model hears about a ball: who bowled, who batted, what happened, and a fact or two to build on.
    With `simple` it is asked for no more than a plain sentence, and gets no figures that it could read out instead.

    The two roles are spelled out: a model that only read "Gill to Nash, 1 run" took Gill for the batter. And
    the facts take turns: a model that hears the score every time does little more than read it out. `turn`
    moves on with every try, so a ball that got a dull line comes back with something else to say.
    """
    s, team = b["score"], TEAMS[b["battingTeam"]].name
    bat, bowl = b["batter"].split()[-1], b["bowler"].split()[-1]
    ball = {"seq": b["seq"], "bowler": bowl, "batter": bat, "what": b["text"].partition(", ")[2]}
    if simple and not b["inningsEnd"]:
        return ball | {"tone": "simple"}
    # Whatever a fact is called here comes back in half the lines, so the over has two names.
    cost = plural(b["overRuns"]) if b["overRuns"] else "nothing"
    over = (
        (f"the over has cost {cost}", f"{cost} off the over so far"),
        (f"the over went for {cost}", f"{cost} came off the over"),
    )
    facts = {
        "batter_now": f"{bat} has {b['batterScore']['runs']} from {plural(b['batterScore']['balls'], 'ball')}",
        "over": over[b["overEnd"]][(b["seq"] // 5 + turn) % 2],
        "score": f"{team} are all out for {s['runs']}"
        if s["wickets"] == 10
        else f"{team} are {s['runs']}/{s['wickets']}",
    }
    if not b["overRuns"] and b["ball"] < 3:
        del facts["over"]  # nothing to say about an over that has hardly begun
    if s["need"]:
        facts["chase"] = f"{team} need {s['need']} from {plural(s['ballsLeft'], 'ball')}"
    elif b["inningsEnd"] and s["need"] is None:
        facts["target"] = f"{TEAMS[b['bowlingTeam']].name} need {s['runs'] + 1} to win"
    if b["result"]:
        facts["result"] = b["result"]["text"]

    game = "chase" if "chase" in facts else "score"
    if b["result"]:
        about = ["result"]
    elif b["inningsEnd"]:
        about = ["score", "target"]
    elif b["isWicket"]:
        about = ["score", "chase"]
    elif b["overEnd"]:
        about = ["over"] if turn % 2 else ["over", game]
    elif b["overRuns"] >= 12 and b["runs"]:
        about = ["over"]
    elif game == "chase" and s["ballsLeft"] <= 30 and turn % 2 == 0:
        about = ["chase"]
    else:
        about = [["batter_now"], [game], [], ["over"], []][(b["seq"] + turn) % 5]
    return ball | {k: facts[k] for k in about if k in facts}


class Allowance:
    """A bucket of AI calls that refills slowly all day. Kept in the database, so a restart, or a free server
    waking up for the tenth time today, does not start the day again."""

    ROW = "commentary_allowance"

    def __init__(self, burst: int, per_day: int) -> None:
        self.size, self.rate = float(burst), per_day / 86_400
        self.level, self.at = float(burst), time.time()

    async def load(self) -> None:
        async with Session() as s:
            row = await s.get(Kv, self.ROW)
        if row:
            self.level, self.at = json.loads(row.value)

    async def take(self) -> bool:
        now = time.time()
        self.level, self.at = min(self.size, self.level + max(0.0, now - self.at) * self.rate), now
        if self.level < 1:
            return False
        self.level -= 1
        async with WriteSession() as s:
            await s.merge(Kv(key=self.ROW, value=json.dumps([self.level, self.at])))
            await s.commit()
        return True


allowance = Allowance(settings.commentary_burst, settings.commentary_calls_per_day)


class Commentator:
    """Swaps the template line every ball starts with for the AI's, in two lanes.

    While somebody is looking, a quick model takes the newest balls every few seconds, so that its line is there while
    the ball is still on top of the screen. Those calls are few a day. Everything else, also what the checks refused, goes
    to a slow model whose free limit is enough for every ball of the day. A ball waits here until it has its AI line or
    was tried TRIES times, so coverage does not depend on any single call going well.
    """

    # Balls that may wait (more than an innings), in one call, and in a call that should be back soon.
    KEEP, BATCH, FEW = 160, 16, 8
    CROWD, LARGE = (
        24,
        24,
    )  # so many balls waiting mean that most calls fail. Then more go into one call, and plain lines will do
    TRIES, LIVELY = 5, 2  # in all, and of those the ones for a lively line; then a plain true sentence will do
    FRESH = 12  # balls before a turn of speech may come back
    # Seconds between quick calls, sooner than that for a wicket or a six, and until the next try after a failure.
    QUICK, BIG, AGAIN = 10, 5, 3

    def __init__(self, runner: Runner) -> None:
        self.runner = runner
        self.waiting: dict[int, Ball] = {}  # by seq, oldest first
        self.tries: dict[int, int] = {}
        self.asked: set[int] = set()  # with a model right now
        self.said: dict[
            int, tuple[set[str], list[str]]
        ] = {}  # the turns of speech and the wording of the last lines, by seq
        self.wakes = asyncio.Event(), asyncio.Event(), asyncio.Event()
        self.next_quick = self.next_steady = self.quick_works_until = 0.0

    async def add(self, _: Runner, ball: Ball) -> None:
        if settings.commentary_ai == "off" or (
            settings.commentary_ai == "key" and not engine.line_for(ball, self.runner.state.balls).requires_ai_insight
        ):
            return
        self.waiting[ball["seq"]] = ball
        while len(self.waiting) > self.KEEP:
            self._done(next(iter(self.waiting)))
        for wake in self.wakes:
            wake.set()

    def _done(self, seq: int) -> None:
        self.waiting.pop(seq, None)
        self.tries.pop(seq, None)

    async def _resume(self) -> None:
        """Take up the balls that were still waiting when the server last stopped. A free server does so several times a day."""
        async with Session() as s:
            plain = set(
                (
                    await s.execute(
                        select(BallRow.seq)
                        .where(
                            BallRow.match_id == self.runner.id,
                            BallRow.seq < next(iter(self.waiting)),
                            BallRow.commentary_source == "rules",
                        )
                        .order_by(BallRow.seq.desc())
                        .limit(self.KEEP - 1)
                    )
                ).scalars()
            )
        self.waiting = {
            b["seq"]: b
            for b in self.runner.state.balls
            if b["seq"] in plain
            and (settings.commentary_ai == "all" or engine.line_for(b, self.runner.state.balls).requires_ai_insight)
        } | self.waiting

    async def run(self) -> None:
        await self.wakes[0].wait()  # the first ball, so only on the server that is bowling
        try:
            await self._resume()
        except Exception:
            log.exception("could not take up the balls that were waiting")
        async with asyncio.TaskGroup() as lanes:
            for look, wake in zip((self.quick, self.steady, self.catch_up), self.wakes, strict=True):
                lanes.create_task(self._lane(look, wake))

    @staticmethod
    async def _lane(look: Callable[[], Awaitable[None]], wake: asyncio.Event) -> None:
        while True:
            try:
                await look()
            except Exception:
                log.exception("AI commentary failed")
            await wake.wait()  # the next ball
            wake.clear()

    async def quick(self) -> None:
        """The newest balls, for somebody who is looking."""
        now = time.monotonic()
        batch = [b for seq, b in self.waiting.items() if seq not in self.asked and not self.tries.get(seq)][-self.FEW :]
        big = any(b["isWicket"] or b["isSix"] or b["inningsEnd"] for b in batch)
        if (
            not batch
            or now < self.next_quick - self.BIG * big
            or not watched(self.runner.id)
            or not llm.ready(llm.loan)
            or not await allowance.take()
        ):
            return
        self.next_quick = now + self.QUICK
        if await self._ask(batch, llm.loan, timeout=10, hedge=3):
            self.quick_works_until = now + 2 * self.QUICK

    async def steady(self) -> None:
        """All balls without a line. While the quick lane works, only those it could not do."""
        now, looking = time.monotonic(), watched(self.runner.id)
        if now < self.next_steady or not llm.ready(llm.bulk):
            return
        free = [
            b
            for seq, b in self.waiting.items()
            if seq not in self.asked and (self.tries.get(seq) or now >= self.quick_works_until)
        ]
        if not free:
            return
        # The model writes 50 words a second, so half as many balls are back in half the time.
        size = self.LARGE if self.crowded else self.FEW if looking and len(free) <= self.BATCH else self.BATCH
        batch = free[-size:]
        self.next_steady = now + (settings.commentary_every if looking else settings.commentary_every_unwatched)
        if not await self._ask(
            batch, llm.bulk, timeout=25, hedge=12
        ):  # "overloaded" is over in seconds as often as not
            self.next_steady = time.monotonic() + (self.AGAIN if looking else 2 * self.AGAIN)
        elif len(free) - len(batch) >= self.FEW:  # a backlog, after a failed call or two
            self.next_steady = min(self.next_steady, time.monotonic() + self.AGAIN)

    @property
    def crowded(self) -> bool:
        return len(self.waiting) >= self.CROWD

    async def catch_up(self) -> None:
        """A second slow call beside the first, while many balls are waiting: a good answer takes 13 seconds."""
        if self.crowded:
            await self.steady()

    async def _ask(self, batch: list[Ball], use: list[Endpoint], *, timeout: float, hedge: float) -> bool:
        """One call for these balls. Lines that pass every check are shown and stored. False if no model answered."""
        seqs = [b["seq"] for b in batch]
        tries = {seq: self.tries.get(seq, 0) for seq in seqs}
        writer: list[str] = []
        self.asked.update(seqs)
        payload: dict[str, Any] = {
            "balls": [told(b, tries[b["seq"]], simple=tries[b["seq"]] >= self.LIVELY) for b in batch]
        }
        near = [at for at in sorted(self.said) if seqs[0] - self.FRESH <= at <= seqs[-1] + self.FRESH]
        if said := [words for at in near[-self.FRESH :] for words in self.said[at][1]]:
            payload["said"] = said
        try:
            out = await llm.ask_json(SYSTEM, payload, use=use, timeout=timeout, hedge=hedge, room=1400, by=writer)
        finally:
            self.asked.difference_update(seqs)
        if out is None:
            return False
        rows = await self._check(
            out.get("lines") or [],
            {b["seq"]: b for b in batch},
            {seq for seq, n in tries.items() if n >= self.LIVELY or self.crowded},
            ", ".join(writer) or "nobody",
        )
        for seq in self.waiting.keys() & seqs:
            self.tries[seq] = tries[seq] + 1
            if seq in rows or self.tries[seq] >= self.TRIES:
                self._done(seq)
        await self._store(list(rows.values()))
        return True

    async def _check(
        self, lines: list[Any], balls: dict[int, Ball], plain_will_do: set[int], writer: str
    ) -> dict[int, dict[str, Any]]:
        """The lines that may be shown, by seq, and a word in the log about the others."""
        rows: dict[int, dict[str, Any]] = {}
        verdicts: Counter[str] = Counter()
        for row in lines:
            await asyncio.sleep(
                0
            )  # checking 16 lines takes the free server 60 ms, and a live ball must not wait for that
            if not (isinstance(row, dict) and row.get("seq") in balls and isinstance(row.get("text"), str)):
                continue
            text, ball = without_memory(plain(clean(row["text"]))), balls[row["seq"]]
            if why := fault(text, ball):
                verdicts["refused"] += 1
                log.info("refused, %s: %s | %s", why, ball["text"], text[:200])
            # Ask for a better one. A dull or worn AI line is still an AI line, so it is taken in the end.
            elif ball["seq"] not in plain_will_do and echoes(text, ball):
                verdicts["dull"] += 1
            elif self._worn(text, ball) and ball["seq"] not in plain_will_do:
                verdicts["worn"] += 1
            else:
                verdicts["kept"] += 1
                rows[ball["seq"]] = {
                    "seq": ball["seq"],
                    "text": engine.with_milestone(text, ball, self.runner.state.balls),
                    "source": "ai",
                }
        log.info(
            "%d lines by %s: %s",
            len(balls),
            writer,
            ", ".join(f"{n} {what}" for what, n in sorted(verdicts.items())) or "none usable",
        )
        return rows

    def _worn(self, text: str, ball: Ball) -> bool:
        """True if the fan has read these words a few balls ago. If not, they count as read from now on."""
        seq, new = ball["seq"], phrases(text, ball)
        if any(0 < abs(seq - at) <= self.FRESH and new & old for at, (old, _) in self.said.items()):
            return True
        self.said = {at: x for at, x in self.said.items() if at > seq - self.KEEP} | {seq: (new, wording(text, ball))}
        return False

    async def _store(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        async with WriteSession() as s:
            for r in rows:
                await s.execute(
                    update(BallRow)
                    .where(BallRow.match_id == self.runner.id, BallRow.seq == r["seq"])
                    .values(commentary=r["text"], commentary_source=r["source"])
                )
            await s.commit()
        await self.runner.publish({"type": "commentary", "lines": rows})


# ---- innings summary -------------------------------------------------------
SUMMARY_SYSTEM = """You are writing the end-of-innings card for a cricket app. You get JSON with "story" (what has happened so far) and "highlights" (id -> sentence).
Return JSON only: {"headline": "...", "highlights": ["id", "id", "id"]}.
The headline is at most 12 words, has no digits and no number words, and says nothing that the story and the highlights do not show. It must fit the story: whoever batted first
did not chase, nobody has won before the match is over, and a win is only "narrow" or "easy" if the story says so. Choose the 3 highlights that best tell the story."""


def story(b: Ball) -> str:
    """What the headline is about. Before it was spelled out, the side that batted first was praised for its chase."""
    s, bat, bowl = b["score"], TEAMS[b["battingTeam"]].name, TEAMS[b["bowlingTeam"]].name
    if not b["result"]:
        made = "all out for " + str(s["runs"]) if s["wickets"] == 10 else f"{s['runs']}/{s['wickets']}"
        return f"First innings. {bat} batted first: {made}. {bowl} have not batted yet: they will need {s['runs'] + 1} to win."
    if not b["result"].get("winner"):
        return f"The match is over. {bat} were chasing {s['target']} and the scores finished level: a tie."
    how = {"close": "It was a close finish.", "easy": "It was an easy win.", "clear": "It was neither close nor easy."}[
        how_close(b)
    ]
    if s["need"]:
        return f"The match is over. {bat} were chasing {s['target']} and fell {plural(s['need'] - 1)} short, so {bowl} defended their total and won. {how}"
    return f"The match is over. {bat} chased {s['target']} and won with {plural(s['ballsLeft'], 'ball')} and {plural(10 - s['wickets'], 'wicket')} left. {how}"


def highlight_candidates(st: MatchState) -> dict[str, str]:
    all_facts, i = F.build(st), st.current
    keys = [
        f"top_scorer:{i.batting}",
        f"top_bowler:{i.bowling}",
        f"best_partnership:{i.batting}",
        "turning_point",
        f"biggest_over:{i.batting}",
        f"boundaries:{i.batting}",
        f"powerplay:{i.batting}",
        f"extras:{i.batting}",
    ]
    return {k: all_facts[k] for k in keys if k in all_facts}


SUMMARY_TRIES = (0, 20, 60, 180)  # seconds before each


async def summarise(runner: Runner, ball: Ball) -> None:
    """The card at the end of an innings. If the AI does not answer at once, the rules' version goes out, and is replaced when it does."""
    st = runner.state
    if not ball["inningsEnd"] or st.last_seq != ball["seq"]:
        return
    i, options = st.current, highlight_candidates(st)
    simple = (
        f"{ball['result']['text']}" if ball["result"] else f"{TEAMS[i.batting].name} finish on {i.runs}/{i.wickets}"
    )
    for wait in SUMMARY_TRIES:
        await asyncio.sleep(wait)
        chosen = await _ask_for_summary(runner, simple, options, ball)
        if not chosen and wait:
            continue
        headline, keys = chosen or (simple, list(options)[:3])
        summary = {
            "round": ball["round"],
            "innings": ball["innings"],
            "battingTeam": i.batting,
            "headline": headline,
            "score": f"{i.runs}/{i.wickets} ({overs_text(i.balls)})",
            "highlights": [options[k] for k in keys],
            "source": "ai" if chosen else "rules",
        }
        async with WriteSession() as s:
            await s.merge(
                InningsSummary(
                    match_id=runner.id, round=ball["round"], innings=ball["innings"], payload=json.dumps(summary)
                )
            )
            await s.commit()
        await runner.publish({"type": "summary", "summary": summary})
        if chosen:
            return


async def _ask_for_summary(
    runner: Runner, simple: str, options: dict[str, str], ball: Ball
) -> tuple[str, list[str]] | None:
    """(headline, ids of 3 highlights) from the AI, or `simple` for a headline that the checks find fault with."""
    use = llm.story if watched(runner.id) and llm.worth_a_try(llm.story) else llm.bulk
    if not llm.worth_a_try(use):
        return None
    out = (
        await llm.ask_json(
            SUMMARY_SYSTEM, {"story": story(ball), "highlights": options}, use=use, timeout=20, hedge=4, room=800
        )
        or {}
    )
    picks = list(dict.fromkeys(k for k in out.get("highlights") or [] if isinstance(k, str) and k in options))
    text = out.get("headline")
    if len(picks) < 3 or not isinstance(text, str):
        return None
    if why := headline_fault(text, simple, options, ball):
        log.info("headline refused, %s: %s", why, text[:200])
    return simple if why else plain(text), picks[:3]
