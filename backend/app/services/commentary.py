"""One line of commentary per ball, and the innings summary.

Every ball is saved with a rule-written line. After the ball has gone out, balls are
collected and sent to the model together, a few times a minute, and its line replaces
the plain one only if every number, name and event in it is in that ball's data,
and every number is used for what it is.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
from typing import TYPE_CHECKING, Any

from sqlalchemy import select, update

from ..config import settings
from ..cricket.engine import Ball, MatchState, overs_text, plural
from ..cricket.squads import TEAMS
from ..db import BallRow, InningsSummary, Kv, Session, WriteSession
from ..text import clean
from . import facts as F
from .llm import llm
from .presence import watched

if TYPE_CHECKING:
    from .live import Runner

log = logging.getLogger("cricpulse.commentary")

SYSTEM = """You are the cricket commentator fans in India love: warm, quick and a little cheeky. You get JSON: {"balls": [{"seq": n, "what": "...", ...}]}.
The fan has just read "what" on a phone. For each ball write the one line that goes right under it, 6 to 20 words.
- Never repeat or reword "what". The fan knows who bowled to whom and where the ball went. Say what it means for the batter, the bowler, the over or the chase, with feeling.
- Use only that ball's own facts. No other names or numbers, and nothing about earlier or later balls, spells, form, records, careers, milestones, crowds or weather. So never "again", "another" or "first".
- At most two numbers, as digits, exactly as given and for the same thing. The batter's score in only a few of the lines.
- A ball with "tone": "simple" needs just one plain, true sentence in your own words.
- Do not invent what happened: no misses, edges, drops, yorkers or spin unless "what" says so.
- Vary the openings and the rhythm. No emoji, no hashtags.
Examples, with some of the facts and then the line:
what "Khan to Bose, no run, cut straight to point", batter_now "2 from 7 balls" -> "Good shot, wrong address. Bose is still stuck on 2 from 7."
what "Khan to Bose, six, lifted over long-off", over "21 runs so far" -> "That one is not coming back! 21 off the over, and Khan needs a plan."
what "Khan to Bose, 1 run, nudged to square leg", chase "need 120 from 68 balls" -> "Singles alone won't do it. 120 still needed from 68."
what "Khan to Bose, out! Bose c Roy b Khan, 4 (3)", score "34/3" -> "Gone! Khan gets his man, and at 34/3 somebody has to dig in."
Return JSON only: {"lines": [{"seq": n, "text": "..."}]}."""

WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
BANNED = re.compile(r"\b(records?|career|debut|histor\w*|hat.?trick|century|centuries|hundred|fifty|half.century|maiden|ever|back.to.back|consecutive|in a row|season|tournament|world|captain|crowd|met(re|er)s?|kph|mph|km|"
                    r"again|another|once more|all (day|night|evening|innings))\b", re.I)
# Our players are fictional, so a stray name from the model is nearly always a famous one. Names inside
# a sentence are caught by their capital letter; this catches them at the start of one.
FAMOUS = re.compile(r"\b(kohli|virat|rohit|dhoni|bumrah|sachin|tendulkar|dravid|sehwag|gavaskar|kapil|yuvraj|jadeja|ashwin|pant|rahul|hardik|pandya|shami|siraj|"
                    r"gambhir|ganguly|laxman|kumble|smith|warner|cummins|starc|maxwell|ponting|warne|mcgrath|hazlewood|labuschagne|stokes|buttler|archer|anderson|"
                    r"bairstow|williamson|boult|southee|mccullum|babar|afridi|akram|lara|gayle|de villiers|steyn|rabada|malinga|sangakkara|bradman|richards|khan|bose|roy)\b", re.I)
# Things that happen on a ball. They may only be said if the description says so too.
EVENTS = re.compile(r"\b(beat|miss|edge|nick|dropped|appeal|shout|review|umpire|yorker|bounce|googly|doosra|spin|swing|seam|movement|slower|toss|short|injur|helmet|overthrow|misfield|fumbl|div(?:e|es|ed|ing)\b)", re.I)
SHOTS = {"block": "block|defend", "defen": "block|defend", "cut": "cut", "driv": "driv", "drove": "driv", "pull": "pull", "sweep": "swept", "swept": "swept", "flick": "flick", "glanc": "glanc", "slog": "slog", "hook": "hook", "scoop": "scoop"}
ORDINALS = {w: n for n, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth".split(), 1)}
WICKET_WORDS = re.compile(r"\b(out|gone|wicket|dismiss\w*|bowled him|castled|departs|lbw|stumped)\b", re.I)


def ball_facts(b: Ball) -> dict[str, Any]:
    s, team = b["score"], TEAMS[b["battingTeam"]].name
    out = {"seq": b["seq"], "what": b["text"], "ball": b["label"], "runs": b["runs"],
           "batter": b["batter"], "batter_now": f"{b['batterScore']['runs']} from {plural(b['batterScore']['balls'], 'ball')}", "bowler": b["bowler"],
           "over": f"over {b['over']}, {plural(b['overRuns'], 'run')} {'in all, and it is finished' if b['overEnd'] else 'so far'}",
           "score": f"{team} {s['runs']}/{s['wickets']}, scoring at {s['runRate']} an over",
           "win_chance": ", ".join(f"{TEAMS[c].name} {p}%" for c, p in b["win"].items())}
    if s["need"]:
        out["chase"] = f"need {s['need']} from {plural(s['ballsLeft'], 'ball')}, {s['requiredRate']} an over"
    elif s["need"] is None:
        out["left"] = f"{plural(s['ballsLeft'], 'ball')} left in the innings"
    if b.get("result"):
        out["result"] = b["result"]["text"]
    if b["isWicket"]:
        w = b["wicket"]
        out["wicket"] = f"{w['player']} {w['kind']}, {w['how']}, made {w['runs']} from {w['balls']}"
        if w.get("fielder"):
            out["fielder"] = w["fielder"]
    return out


# What the model is told of a ball. Its free limit counts words, so not everything the checks know.
TOLD = ("seq", "what", "batter_now", "over", "score", "chase", "left", "wicket", "result")
DULL = """a an the to for of off on in at by from with and as is are was be it its that this his he him they no not so but run runs ball over single dot delivery
bowler batter pick picks up take takes collect collects get gets six four 0 1 2 3 4 5 6"""


def without_memory(line: str) -> str:
    """The same line without its claim about earlier balls: "Another four!" is a four, "beats him again" beats him."""
    line = re.sub(r"\b(?:yet )?(a)nother (?!one\b)(?=([a-z]))", lambda m: f"{m[1]}n " if m[2] in "aeiou" else f"{m[1]} ", line, flags=re.I)
    line = re.sub(r",? (?:once |yet )?again(?: and again)?\b", "", line)
    return line[:1].upper() + line[1:]


def echoes(line: str, b: Ball) -> bool:
    """True if the line says hardly more than the description above it."""
    def words(text: str) -> set[str]:
        return {w[:4] for w in re.findall(r"[a-z]{2,}|\d+", text.lower())}  # nudged and nudges are the same word
    return len(words(line) - words(f"{b['text']} {b['batter']} {b['bowler']} {DULL}")) < 3


def misused(line: str, b: Ball) -> bool:
    """True if a number is given a meaning it does not have: "9 needed" when 9 is what the over went for."""
    s, low = b["score"], line.lower()
    need, left, batter = s["need"], s["ballsLeft"], (b["batterScore"]["runs"], b["batterScore"]["balls"])
    scores = {batter} | ({(b["wicket"]["runs"], b["wicket"]["balls"])} if b["isWicket"] else set())
    meanings: list[tuple[str, set[tuple[Any, ...]]]] = [
        (r"(\d+)/(\d+)", {(s["runs"], s["wickets"])}),
        (r"(\d+) (?:runs? )?(?:off|from|in) (?:the|this|that) over", {(b["overRuns"],)}),
        (r"(?:needs?|needing|requires?) (?:just |only |still |a further )?(\d+)(?![.\d]* an over)", {(need,)}),
        (r"(?<!from )(?<!off )\b(\d+) (?:runs? |more |still )*(?:needed|required|to win|to go|to get(?= (?:from|off|in)\b|\W*$))", {(need,)}),
        (r"(?:needed|required|to win|to get|to go) (?:from|off|in) (?:just |only |the last )?(\d+)", {(left,)}),
        (r"(\d+) balls? (?:left|remaining|to go|to play|to get)", {(left,)}),
        (r"(\d+(?:\.\d+)?) an over", {(s["runRate"],), (s["requiredRate"],)}),
    ]
    for pattern, right in meanings:
        allowed = {tuple(map(str, r)) for r in right}
        if any((m if isinstance(m, tuple) else (m,)) not in allowed for m in re.findall(pattern, low)):
            return True
    for clause in re.split(r"[.,;!?](?!\d)", low):  # "20 from 13" is the batter or the chase. The words around it may say which
        chase = re.search(r"\b(need\w*|requir\w*|chas\w*|target|equation|to (win|get|go)|left|remain\w*)\b", clause)
        person = re.search(r"\b(has|have|on|reach\w*|moves?|goes|gets|his|he|made|makes?|departs|races?)\b", clause)
        right_pairs = {(need, left)} if chase and not person else scores if person and not chase else scores | {(need, left)}
        if any((int(x), int(y)) not in right_pairs for x, y in re.findall(r"(\d+) (?:off|from) (\d+)", clause)):
            return True
    named = [p for c, p in b["win"].items() if TEAMS[c].name.lower() in low]
    return any(int(p) not in (named if len(named) == 1 else b["win"].values()) for p in re.findall(r"(\d+) ?(?:%|per ?cent)", low))


def invented(low: str, b: Ball) -> bool:
    """True if the line tells of something that did not happen on this ball, or not at this point."""
    what, bat = b["text"].lower().replace("beaten", "beaten missed"), b["batterScore"]
    if any(e[:4] not in what for e in EVENTS.findall(low)):
        return True
    if any(not re.search(SHOTS[s], what) for s in re.findall(rf"\b({'|'.join(SHOTS)})", low)):  # another shot than the one that was played
        return True
    opening = bat["runs"] == b["batRuns"] > 0  # the batter's first runs
    for word, noun in re.findall(rf"\b({'|'.join(ORDINALS)}) (\w+)", low):
        if noun not in ("man", "slip") and not (noun == "over" and ORDINALS[word] == b["over"]) and not (noun == "ball" and ORDINALS[word] in (b["ball"], bat["balls"])) and not (noun in ("run", "runs") and word == "first" and opening):
            return True
    if "off the mark" in low and not opening:
        return True
    if re.search(r"\b(starts?|started|begins?|began|opens|opened)\b", low) and b["ball"] != 1 and bat["balls"] != 1:
        return True
    if re.search(r"\b(end|finish|clos|complet|wrap)\w*\b.{0,20}\bover\b", low) and not b["overEnd"]:
        return True
    if re.search(r"(?<!not a )(?<!every )\bsingle\b", low) and b["batRuns"] != 1 and not (b["runs"] == 1 and re.search(r"bye|wide|no.?ball", low)):
        return True
    return bool(re.search(r"\b(keeps?|retains?|holds?) (on to )?(the )?strike\b(?! (moving|rotating|ticking|turning))", low)) and b["next"]["strikerId"] != b["batterId"]


def grounded(line: str, b: Ball) -> bool:
    """True if the line claims nothing the ball does not show."""
    if not line or len(line) > 180 or BANNED.search(line) or FAMOUS.search(line) or re.search(r"https?:|[<>{}]", line):
        return False
    facts = " ".join(str(v) for k, v in ball_facts(b).items() if k != "seq")
    allowed = set(re.findall(r"\d+(?:\.\d+)?", facts))
    if not set(re.findall(r"\d+(?:\.\d+)?", line)) <= allowed or misused(line, b):
        return False
    low = line.lower()
    for word, n in WORDS.items():
        if re.search(rf"\b{word}\b", low) and word != "one" and str(n) not in allowed:
            return False
    # Bigger numbers in words cannot be checked digit by digit, so they are not allowed at all.
    if re.search(r"\b(thir|four|fif|six|seven|eigh|nine)teen\b|\b(twen|thir|for|fif|six|seven|eigh|nine)ty\b|\bthousand\b", low):
        return False
    if "duck" in low and not (b["isWicket"] and b["wicket"]["runs"] == 0 and ("golden" not in low or b["wicket"]["balls"] == 1)):
        return False
    # "four down" and "six wickets" count wickets; any other four or six is a claim about the shot.
    shots = re.sub(r"\b(four|six) (down|wickets|(leg.)?byes)\b", "", low)
    if re.search(r"\bsix(es)?\b", shots) and not b["isSix"]:
        return False
    if re.search(r"\b(fours?|boundar(y|ies))\b", shots) and not (b["isFour"] or b["isSix"]):
        return False
    if b["isWicket"] != bool(WICKET_WORDS.search(re.sub(r"\b(not out|out (?:to|of|wide)|outside|without)\b", "", low))) and not b["isWicket"]:
        return False
    if invented(low, b):
        return False
    # Any capitalised word inside a sentence must come from the facts.
    known = {w.lower() for w in re.findall(r"[A-Za-z]+", facts)} | {"i", "that", "what", "no", "free", "hit"}
    inner = re.findall(r"(?<![.!?] )(?<!^)\b([A-Z][a-z]+)", line)
    if any(w.lower() not in known for w in inner):
        return False
    others = {p.surname.lower() for t in (b["battingTeam"], b["bowlingTeam"]) for p in TEAMS[t].players} - known
    return not any(re.search(rf"\b{re.escape(o)}\b", low) for o in others)


def plain_line(b: Ball) -> str:
    """Rule-based line, used whenever the AI is off, late or wrong."""
    bat, bowl, s = b["batter"].split()[-1], b["bowler"].split()[-1], b["score"]
    rng = random.Random(b["seq"])
    now = f"{bat} moves to {b['batterScore']['runs']}"
    if b["isWicket"]:
        w = b["wicket"]
        body = rng.choice([f"{bowl} breaks through! " if w["kind"] != "run out" else "A mix-up, and they pay for it. ", "Big moment. "])
        body += f"{w['player']} goes for {w['runs']}, and {TEAMS[b['battingTeam']].name} are {s['runs']}/{s['wickets']}."
    elif b["isSix"]:
        body = rng.choice([f"All the way! {now}.", f"{bat} gets hold of that one and it sails over the rope. {now}.", f"Clean as you like. That's {b['overRuns']} off the over."])
    elif b["isFour"]:
        body = rng.choice([f"No stopping that. {now}.", f"Races away to the rope. {now}.", f"Found the gap, and {bowl} can only watch. {b['overRuns']} off the over."])
    elif b["extraType"] == "wide":
        body = rng.choice([f"{bowl} loses the line.", f"A gift from {bowl}, and it has to be bowled again."])
    elif b["extraType"] == "noball":
        body = f"{bowl} oversteps, and {bat} gets a free swing at the next one."
    elif b["extraType"]:
        body = "No bat on it, but they pinch the run." if b["extras"] == 1 else "No bat on it, but it still costs them."
    elif b["runs"] == 0:
        body = rng.choice([f"{bowl} wins that one.", f"Nothing doing for {bat}.", "Good, tight bowling.", f"{bat} has to wait. {b['batterScore']['runs']} from {b['batterScore']['balls']} now."])
    else:
        body = rng.choice([f"{now}, and the scoreboard keeps ticking.", f"{b['overRuns']} off the over so far." if b["overRuns"] > b["runs"] else f"Off the mark for the over. {now}.", f"{TEAMS[b['battingTeam']].name} move to {s['runs']}/{s['wickets']}.", f"Easy running. {now}."])
    if s["need"] and s["ballsLeft"] <= 30 and b["isLegal"]:
        body += f" {s['need']} needed from {s['ballsLeft']}."
    return body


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
    """Swaps the rule-written line every ball starts with for the AI's.

    A ball waits here until it has its AI line. A call that fails or comes back incomplete leaves its
    balls waiting for the next one, so coverage does not depend on any single call going well.
    """
    KEEP, BATCH, TRIES, LIVELY = 160, 16, 5, 2  # more than an innings can wait; after two lively tries that failed, a plain true sentence will do
    AGAIN, OVERDUE = 5, 40  # seconds: until the next try after a failure, and how long an audience is kept waiting for one model

    def __init__(self, runner: Runner) -> None:
        self.runner = runner
        self.waiting: dict[int, tuple[Ball, float]] = {}  # by seq, oldest first, with the time it came in
        self.tries: dict[int, int] = {}
        self.wake = asyncio.Event()
        self.next_call = 0.0

    async def add(self, _: Runner, ball: Ball) -> None:
        self.waiting[ball["seq"]] = ball, time.monotonic()
        while len(self.waiting) > self.KEEP:
            self._done(next(iter(self.waiting)))
        self.wake.set()

    def _done(self, seq: int) -> None:
        self.waiting.pop(seq, None)
        self.tries.pop(seq, None)

    async def _resume(self) -> None:
        """Take up the balls that were still waiting when the server last stopped. A free server does so several times a day."""
        async with Session() as s:
            plain = set((await s.execute(select(BallRow.seq).where(BallRow.match_id == self.runner.id, BallRow.seq < next(iter(self.waiting)), BallRow.commentary_source == "rules")
                                         .order_by(BallRow.seq.desc()).limit(self.KEEP - 1))).scalars())
        now = time.monotonic()
        self.waiting = {b["seq"]: (b, now) for b in self.runner.state.balls if b["seq"] in plain} | self.waiting

    async def run(self) -> None:
        resumed = False
        while True:
            await self.wake.wait()
            self.wake.clear()
            try:
                if not resumed:  # at the first ball, so only on the server that is bowling
                    resumed = True
                    await self._resume()
                if self.waiting and time.monotonic() >= self.next_call:
                    await self._write()
            except Exception:
                log.exception("AI commentary failed")
                self.next_call = time.monotonic() + settings.commentary_every

    async def _write(self) -> None:
        """One call for the newest waiting balls, which are the ones on top of everybody's screen."""
        watching, now = watched(self.runner.id), time.monotonic()
        batch = [b for b, _ in list(self.waiting.values())[-self.BATCH:]]
        overdue = now - next(iter(self.waiting.values()))[1] > self.OVERDUE
        use, pause = llm.bulk, settings.commentary_every if watching else settings.commentary_every_unwatched
        if not llm.ready(llm.bulk) or overdue:
            # Borrow the models that questions and chat live on: sparingly, and only for an audience.
            others = [e for e in llm.fast if e not in llm.bulk and not e.decides]
            if watching and overdue and llm.ready(others) and await allowance.take():
                use = others
            elif not llm.ready(llm.bulk):
                self.next_call = now + self.AGAIN
                return
        self.next_call = now + pause
        simple = {b["seq"] for b in batch if self.tries.get(b["seq"], 0) >= self.LIVELY}
        out = await llm.ask_json(SYSTEM, {"balls": [{k: v for k, v in ball_facts(b).items() if k in TOLD} | ({"tone": "simple"} if b["seq"] in simple else {}) for b in batch]}, use=use, timeout=25, hedge=12)
        if out is None:
            self.next_call = time.monotonic() + (self.AGAIN if watching else 2 * self.AGAIN)  # busy is over in seconds as often as not
            return
        by_seq, rows = {b["seq"]: b for b in batch}, {}
        dull = 0
        for row in out.get("lines") or []:
            if isinstance(row, dict) and row.get("seq") in by_seq and isinstance(row.get("text"), str):
                text, ball = without_memory(clean(row["text"])), by_seq[row["seq"]]
                if not grounded(text, ball):
                    log.info("rejected ungrounded line: %s", text[:200])
                elif echoes(text, ball) and ball["seq"] not in simple:
                    dull += 1  # ask for a better one. A dull AI line is still an AI line, so it is taken in the end
                else:
                    rows[ball["seq"]] = {"seq": ball["seq"], "text": text, "source": "ai"}
        if dull:
            log.info("%d of %d lines only repeated the ball, asking again", dull, len(batch))
        for seq in by_seq:
            self.tries[seq] = self.tries.get(seq, 0) + 1
            if seq in rows or self.tries[seq] >= self.TRIES:
                self._done(seq)
        await self._store(list(rows.values()))
        if rows and len(self.waiting) >= self.BATCH // 2:  # a backlog, after a failed call or two
            self.next_call = time.monotonic() + self.AGAIN

    async def _store(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        async with WriteSession() as s:
            for r in rows:
                await s.execute(update(BallRow).where(BallRow.match_id == self.runner.id, BallRow.seq == r["seq"])
                                .values(commentary=r["text"], commentary_source=r["source"]))
            await s.commit()
        await self.runner.publish({"type": "commentary", "lines": rows})


# ---- innings summary -------------------------------------------------------
SUMMARY_SYSTEM = """You are writing the end-of-innings card for a cricket app. You get JSON with "result" and "highlights" (id -> sentence).
Return JSON only: {"headline": "...", "highlights": ["id", "id", "id"]}.
The headline is at most 12 words, has no digits and no number words, and says nothing the sentences do not show. Choose the 3 highlights that best tell the story."""


def highlight_candidates(st: MatchState) -> dict[str, str]:
    all_facts, i = F.build(st), st.current
    keys = [f"top_scorer:{i.batting}", f"top_bowler:{i.bowling}", f"best_partnership:{i.batting}", "turning_point",
            f"biggest_over:{i.batting}", f"boundaries:{i.batting}", f"powerplay:{i.batting}", f"extras:{i.batting}"]
    return {k: all_facts[k] for k in keys if k in all_facts}


SUMMARY_TRIES = (0, 20, 60, 180)  # seconds before each
WINNING = re.compile(r"\b(w[io]ns?|winning|winners?|beats?|victor\w*|storm\w*|seal\w*|triumph\w*|clinch\w*|cruis\w*|home|defend\w*|prevail\w*|conquer\w*)\b", re.I)
LOSING = re.compile(r"\b(los[et]\w*|losing|defeat\w*|short|crumbl\w*|collaps\w*|fail\w*|surrender\w*|bow\w*|fold\w*)\b", re.I)


def headline_fits(text: str, plain: str, options: dict[str, str], ball: Ball) -> bool:
    """True if a headline has no numbers, no names of its own, and the right winner."""
    known = {w.lower() for w in re.findall(r"[A-Za-z]+", " ".join([plain, *options.values()]))}
    if len(text) > 110 or re.search(r"\d|\b(" + "|".join(WORDS) + r")\b", text.lower()) or BANNED.search(text) or FAMOUS.search(text):
        return False
    if any(w.lower() not in known for w in re.findall(r"(?<!^)\b([A-Z][a-z]+)", text)):
        return False
    won, lost, winner = WINNING.search(text), LOSING.search(text), ball["result"] and ball["result"].get("winner")
    if not winner:
        return not (won or lost)  # half way, or a tie: nobody has won anything
    teams = (ball["battingTeam"], ball["bowlingTeam"])
    named = sorted((text.lower().find(TEAMS[c].name.lower()), c) for c in teams if TEAMS[c].name.lower() in text.lower())
    if not (won or lost) or not named:
        return True
    subject = named[0][1]  # "India beat Australia", "Australia fall short against India": the first one does it
    return subject == winner if won else subject != winner


async def summarise(runner: Runner, ball: Ball) -> None:
    """The card at the end of an innings. If the AI does not answer at once, the rules' version goes out, and is replaced when it does."""
    st = runner.state
    if not ball["inningsEnd"] or st.last_seq != ball["seq"]:
        return
    i, options = st.current, highlight_candidates(st)
    plain = f"{ball['result']['text']}" if ball["result"] else f"{TEAMS[i.batting].name} finish on {i.runs}/{i.wickets}"
    for wait in SUMMARY_TRIES:
        await asyncio.sleep(wait)
        chosen = await _ask_for_summary(runner, plain, options, ball)
        if not chosen and wait:
            continue
        headline, keys = chosen or (plain, list(options)[:3])
        summary = {"round": ball["round"], "innings": ball["innings"], "battingTeam": i.batting, "headline": headline,
                   "score": f"{i.runs}/{i.wickets} ({overs_text(i.balls)})", "highlights": [options[k] for k in keys], "source": "ai" if chosen else "rules"}
        async with WriteSession() as s:
            await s.merge(InningsSummary(match_id=runner.id, round=ball["round"], innings=ball["innings"], payload=json.dumps(summary)))
            await s.commit()
        await runner.publish({"type": "summary", "summary": summary})
        if chosen:
            return


async def _ask_for_summary(runner: Runner, plain: str, options: dict[str, str], ball: Ball) -> tuple[str, list[str]] | None:
    """(headline, ids of 3 highlights) from the AI. Its headline is only used if it says nothing the sentences do not."""
    use = llm.smart if watched(runner.id) and llm.worth_a_try(llm.smart) else llm.bulk
    if not llm.worth_a_try(use):
        return None
    out = await llm.ask_json(SUMMARY_SYSTEM, {"result": plain, "highlights": options}, use=use, timeout=20, hedge=4) or {}
    picks = list(dict.fromkeys(k for k in out.get("highlights") or [] if isinstance(k, str) and k in options))
    text = out.get("headline")
    if len(picks) < 3 or not isinstance(text, str):
        return None
    return text if headline_fits(text, plain, options, ball) else plain, picks[:3]
