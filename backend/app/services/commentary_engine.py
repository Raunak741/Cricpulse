"""A line of commentary for every ball, at once and without a network.

The words come from data/commentary_templates.json. This file works out what happened and what it
means, and picks words that are true for this ball. See docs/COMMENTARY.md.
"""

from __future__ import annotations

import json
import random
import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..cricket.engine import Ball, plural
from ..cricket.squads import TEAMS

BANK_FILE = Path(__file__).resolve().parents[1] / "data" / "commentary_templates.json"

# If a name is missing there is still something true to say. A missing number has no stand-in: its templates are skipped.
NAMES = {
    "batter": "the batter",
    "non_striker": "the non-striker",
    "bowler": "the bowler",
    "out": "the batter",
    "fielder": "the fielder",
    "team": "the batting side",
    "bowling_team": "the fielding side",
    "winner": "the winners",
    "loser": "the losers",
}
NUMBERS = {
    "runs",
    "extras",
    "batter_runs",
    "batter_balls",
    "batter_score",
    "team_score",
    "overs",
    "over_runs",
    "over_text",
    "target",
    "runs_needed",
    "balls_left",
    "runs_needed_text",
    "balls_left_text",
    "out_runs",
    "out_balls",
    "out_score",
    "bowler_figures",
    "partnership_runs",
    "streak",
    "collapse_wickets",
    "collapse_balls",
    "result",
    "margin",
}
SHOTS = {
    "defended",
    "pushed",
    "beaten",
    "blocked",
    "cut",
    "yorker",
    "worked",
    "nudged",
    "driven",
    "dabbed",
    "tucked",
    "clipped",
    "placed",
    "pulled",
    "guided",
    "flicked",
    "glanced",
    "lofted",
    "edged",
    "launched",
    "lifted",
    "swept",
    "slogged",
    "upper-cut",
    "straight",
}
TAGS = SHOTS | {
    "any",
    "played",
    "mid_over",
    "over_end",
    "strike_changes",
    "keeps_strike",
    "powerplay",
    "death",
    "chase",
    "chase_hard",
    "chase_easy",
    "new_batter",
    "slow_start",
    "numbers",
    "to_the_rope",
    "boundary",
    "clean",
    "runs",
    "dot",
    "wicket",
    "one_hit",
    "chased_early",
    "chased_last_ball",
    "defended_total",
}

# What a ball can mean besides what happened on it, most important first. A line has room for two of these...
MILESTONES = (
    "match_won",
    "match_tied",
    "hat_trick_completed",
    "batter_200",
    "batter_150",
    "batter_100",
    "bowler_5w",
    "all_out",
    "innings_break",
    "batter_50",
    "bowler_4w",
    "hat_trick_ball",
    "diamond_duck",
    "golden_duck",
    "collapse",
    "bowler_3w",
    "wicket_maiden",
    "maiden_over",
    "partnership_150",
    "partnership_100",
    "partnership_50",
    "partnership_broken",
    "set_batter_out",
    "duck",
    "team_250",
    "team_200",
    "team_150",
    "team_100",
    "team_50",
    "hat_trick_missed",
    "innings_start",
    "chase_start",
)
# ...or, if there is none, for one of these.
OVERLAYS = (
    "super_over_ball",
    "close_finish_under_10_runs",
    "free_hit_outcome",
    "death_over_yorker",
    "big_over",
    "boundary_streak",
    "chase_equation",
    "tidy_over",
    "dot_streak",
    "off_the_mark",
    "powerplay_boundary",
)
RARE = {
    "batter_100",
    "batter_150",
    "batter_200",
    "big_over",
    "collapse",
    "hat_trick_ball",
    "hat_trick_completed",
    "bowler_5w",
}  # worth an AI's thought
WICKETS = {
    "bowled": "bowled",
    "caught": "caught",
    "lbw": "lbw",
    "run out": "run_out",
    "stumped": "stumped",
    "hit wicket": "hit_wicket",
}

FIELD, DIGITS = re.compile(r"{(\w+)}"), re.compile(r"\d+")
LONGEST = 180  # characters, the same as for the AI's lines
COOLDOWN = 3  # the last few templates of a match are never used, whatever else there is to choose from
REMEMBER = 200  # lines kept per match, so that the AI's version can keep the milestone


@dataclass(frozen=True)
class Template:
    id: str
    text: str
    tag: str
    fields: frozenset[str]


@dataclass(frozen=True)
class Line:
    text: str
    event: str  # which event the first part is about: "4", "bowled", "wide"...
    moments: tuple[str, ...]  # milestones and overlays it mentions
    templates: tuple[str, ...]  # ids of the templates used
    milestone: str  # the part about milestones, "" if none
    requires_ai_insight: bool  # rare enough to be worth an AI's thought


@dataclass
class Reading:
    """What there is to say about a ball."""

    values: dict[str, str]
    tags: set[str]
    event: str
    milestones: list[str] = field(default_factory=list)
    overlays: list[str] = field(default_factory=list)
    insight: bool = False


def load_bank(path: Path = BANK_FILE) -> dict[str, list[Template]]:
    """The templates by event. A misspelled tag or placeholder is an error now rather than a silent gap in a match."""
    bank: dict[str, list[Template]] = {}
    for event, groups in json.loads(path.read_text(encoding="utf-8")).items():
        bank[event] = []
        for tag, texts in groups.items():
            for text in texts:
                fields = frozenset(FIELD.findall(text))
                if tag not in TAGS or fields - NAMES.keys() - NUMBERS or "{" in FIELD.sub("", text):
                    raise ValueError(f"{path.name}: {event}/{tag}: {text}")
                bank[event].append(Template(f"{event}.{len(bank[event])}", text, tag, fields))
    return bank


# ---- reading a ball -------------------------------------------------------
def innings_so_far(ball: Ball, history: list[Ball]) -> list[Ball]:
    """This innings up to and including `ball`, or [] if a part is missing: counting from a part gives wrong figures."""
    balls = [ball]
    for b in reversed(history):
        if b["seq"] >= ball["seq"]:
            continue
        if b["seq"] != balls[-1]["seq"] - 1 or (b["round"], b["innings"]) != (ball["round"], ball["innings"]):
            break
        balls.append(b)
    balls.reverse()
    s, opening = balls[0].get("score") or {}, balls[0]
    whole = (s.get("runs"), s.get("balls"), s.get("wickets")) == (
        opening.get("runs"),
        int(opening.get("isLegal", True)),
        int(opening.get("isWicket", False)),
    )
    return balls if whole else []


def _credited(b: Ball) -> bool:
    """A wicket that counts for the bowler."""
    return bool(b["isWicket"] and b["wicket"]["kind"] != "run out")


def _conceded(b: Ball) -> int:
    return 0 if b["extraType"] in ("bye", "legbye") else b["runs"]


def _run_of(balls: list[Ball], test: Any) -> int:
    """How many of the last balls in a row pass."""
    n = 0
    for b in reversed(balls):
        if not test(b):
            break
        n += 1
    return n


def _crossed(after: int, added: int, marks: tuple[int, ...]) -> int | None:
    return next((m for m in marks if after - added < m <= after), None)


def _runs(b: Ball, *names: str) -> int:
    """The first of these figures that the ball has."""
    return next((int(b[n]) for n in names if b.get(n) is not None), 0)


def _event(b: Ball) -> str:
    runs, extra, w = _runs(b, "batRuns", "runs"), b.get("extraType"), b.get("wicket")
    if b.get("isWicket") or w:
        w = w or {}
        kind, fielder, team = (
            WICKETS.get(w.get("kind", ""), "other_wicket"),
            w.get("fielder"),
            TEAMS.get(b.get("bowlingTeam", "")),
        )
        if kind == "caught" and fielder:
            if fielder == b.get("bowler"):
                return "caught_and_bowled"
            if team and any(p.name == fielder and p.role == "keeper" for p in team.players):
                return "caught_behind"
        return kind
    if extra == "wide":
        return {1: "wide", 5: "wide_4"}.get(b.get("extras", 1), "wide_runs")
    if extra == "noball":
        return {0: "noball", 4: "noball_4", 6: "noball_6"}.get(runs, "noball_runs")
    if extra:
        return "bye" if extra == "bye" else "leg_bye"
    return str(runs) if 0 <= runs <= 6 else "6"


def _last_name(name: str | None) -> str | None:
    return name.split()[-1] if name else None


def read(b: Ball, history: list[Ball]) -> Reading:
    """Everything there is to say about a ball. Any part of it may be missing: then less is said, and never something wrong."""
    values, tags = _values(b), _tags(b)
    found = _on_the_ball(b, tags) | _in_the_match(b)
    insight = bool(b.get("inningsEnd") or found & RARE) or (
        bool(b.get("overEnd")) and _chasing(b) and b["score"]["ballsLeft"] <= 12
    )
    if balls := innings_so_far(b, history):
        for look in (_spell, _stand, _streaks):
            more, figures = look(b, balls)
            found |= more
            values |= figures
        insight = insight or bool(found & RARE) or _swing(balls) >= 15
    if "hat_trick_completed" in found:
        found.discard("collapse")  # the same three wickets
    return Reading(
        {k: str(v) for k, v in values.items() if v is not None},
        tags,
        _event(b),
        [m for m in MILESTONES if m in found],
        [o for o in OVERLAYS if o in found],
        insight,
    )


def _chasing(b: Ball) -> bool:
    """There are runs to get, and it is not over."""
    return bool((b.get("score") or {}).get("need")) and not b.get("inningsEnd")


def _off_the_bat(b: Ball) -> int:
    return _runs(b, "batRuns") if b.get("extraType") else _runs(b, "batRuns", "runs")


def _values(b: Ball) -> dict[str, Any]:
    """What the placeholders of a template stand for. None: unknown."""
    s, w, result, bat = b.get("score") or {}, b.get("wicket") or {}, b.get("result") or {}, b.get("batterScore") or {}
    teams = {
        side: TEAMS[b[key]].name
        for side, key in (("team", "battingTeam"), ("bowling_team", "bowlingTeam"))
        if b.get(key) in TEAMS
    }
    values: dict[str, Any] = {
        "batter": _last_name(b.get("batter")),
        "non_striker": _last_name(b.get("nonStriker")),
        "bowler": _last_name(b.get("bowler")),
        **teams,
        "runs": b.get("runs", 0),
        "extras": b.get("extras"),
        "over_runs": b.get("overRuns"),
        "over_text": plural(b["overRuns"]) if "overRuns" in b else None,
        "batter_runs": bat.get("runs"),
        "batter_balls": bat.get("balls"),
        "batter_score": f"{bat['runs']} ({bat['balls']})" if bat else None,
        "team_score": f"{s['runs']}/{s['wickets']}" if s else None,
        "overs": s.get("overs"),
        "target": s.get("target") or (s["runs"] + 1 if s and b.get("inningsEnd") and b.get("innings") == 1 else None),
    }
    if b.get("isWicket"):
        values |= {"out": _last_name(w.get("player")), "fielder": _last_name(w.get("fielder"))}
        if "runs" in w:
            values |= {"out_runs": w["runs"], "out_balls": w["balls"], "out_score": f"{w['runs']} ({w['balls']})"}
    if s.get("ballsLeft") is not None:
        values |= {"balls_left": s["ballsLeft"], "balls_left_text": plural(s["ballsLeft"], "ball")}
    if need := s.get("need"):
        values |= {"runs_needed": need, "runs_needed_text": plural(need)}
    if (winner := result.get("winner")) in TEAMS:
        values |= {
            "result": result["text"],
            "margin": result["text"].split(" won by ")[-1],
            "winner": TEAMS[winner].name,
            "loser": next((n for n in teams.values() if n != TEAMS[winner].name), None),
        }
    return values


def _tags(b: Ball) -> set[str]:
    """Which groups of templates fit this ball."""
    s, bat = b.get("score") or {}, b.get("batterScore") or {}
    runs, over, need, left, rate = (
        b.get("runs", 0),
        b.get("over", 0),
        s.get("need"),  # None in the first innings, which is not the same as 0
        s.get("ballsLeft"),
        s.get("requiredRate") or 0,
    )
    extra, wicket, ended, over_end = (
        b.get("extraType"),
        bool(b.get("isWicket")),
        bool(b.get("inningsEnd")),
        bool(b.get("overEnd")),
    )
    chasing, boundary, facing = _chasing(b), _off_the_bat(b) in (4, 6), (b.get("next") or {}).get("strikerId")
    where = b.get("text", "").partition(",")[2]
    shots = {t for t in SHOTS if re.search(rf"\b{t}\b", where)} if not wicket and not extra else set()
    return (
        {"any", "numbers"}
        | shots
        | {
            tag
            for tag, fits in {
                "played": shots & {"defended", "pushed", "cut"},
                "mid_over": not over_end,
                "over_end": over_end,
                "strike_changes": facing and facing == b.get("nonStrikerId") and not over_end,
                "keeps_strike": facing and facing == b.get("batterId") and over_end and not ended,
                "powerplay": 0 < over <= 6,
                "death": over > 15,
                "chase": chasing,
                "chase_hard": chasing and rate >= 10.5,
                "chase_easy": chasing and 0 < rate <= 6.5,
                "new_batter": bat.get("balls") == 1,
                "slow_start": bat.get("balls", 0) >= 6,
                "to_the_rope": extra in ("bye", "legbye") and runs == 4,
                "one_hit": chasing and (need or 0) <= 6,
                "boundary": boundary,
                "clean": boundary and shots and "edged" not in shots,
                "runs": runs and not boundary and not wicket,
                "dot": not runs and not wicket,
                "wicket": wicket,
                "chased_early": need == 0 and left,
                "chased_last_ball": need == 0 and left == 0,
                "defended_total": (b.get("result") or {}).get("winner") and need,
            }.items()
            if fits
        }
    )


# ---- what it means: from the ball alone ------------------------------------
def _on_the_ball(b: Ball, tags: set[str]) -> set[str]:
    """Moments of the batter, the over and the shot."""
    found, w, bat, runs, wicket = (
        set(),
        b.get("wicket") or {},
        b.get("batterScore") or {},
        _off_the_bat(b),
        bool(b.get("isWicket")),
    )
    if (
        bat
        and not (wicket and w.get("playerId") == b.get("batterId"))
        and (mark := _crossed(bat["runs"], runs, (200, 150, 100, 50)))
    ):
        found.add(f"batter_{mark}")
    if bat and runs and not wicket and bat["runs"] == runs and runs not in (4, 6):
        found.add("off_the_mark")
    if wicket and w.get("runs") == 0 and "balls" in w:
        found.add({0: "diamond_duck", 1: "golden_duck"}.get(w["balls"], "duck"))
    if wicket and w.get("runs", 0) >= 30:
        found.add("set_batter_out")
    if b.get("freeHit") and b.get("extraType") not in ("wide", "noball"):
        found.add("free_hit_outcome")
    if "yorker" in tags and "death" in tags:
        found.add("death_over_yorker")
    if "clean" in tags and "powerplay" in tags:
        found.add("powerplay_boundary")
    if b.get("overEnd") and not b.get("inningsEnd"):
        if b.get("overRuns", 0) >= 15:
            found.add("big_over")
        elif not wicket and b.get("overRuns", 99) <= 4:
            found.add("tidy_over")
    return found


def _in_the_match(b: Ball) -> set[str]:
    """Moments of the team, the chase and the result."""
    found, s, result = set(), b.get("score") or {}, b.get("result") or {}
    ended = bool(b.get("inningsEnd"))
    if s and not ended and (mark := _crossed(s["runs"], b.get("runs", 0), (250, 200, 150, 100, 50))):
        found.add(f"team_{mark}")
    if b.get("matchEnd") or result:
        found.add("match_won" if result.get("winner") in TEAMS else "match_tied")
    elif ended:
        found.add("all_out" if s.get("wickets") == 10 else "innings_break")
    if b.get("superOver"):
        found.add("super_over_ball")
    if _chasing(b):
        if s["need"] < 10 and (s["ballsLeft"] <= 12 or s.get("wickets") == 9):
            found.add("close_finish_under_10_runs")
        elif s["ballsLeft"] <= 30 and b.get("isLegal", True):
            found.add("chase_equation")
    return found


# ---- what it means: from the innings so far ----------------------------------
Found = tuple[set[str], dict[str, Any]]  # moments, and figures for the placeholders


def _spell(b: Ball, balls: list[Ball]) -> Found:
    """The bowler's figures, hat-tricks and maidens."""
    found: set[str] = set()
    spell = [x for x in balls if x["bowlerId"] == b["bowlerId"]]
    wickets = sum(map(_credited, spell))
    if _credited(b):
        if wickets in (3, 4, 5):
            found.add(f"bowler_{wickets}w")
        streak = _run_of(spell, _credited)
        if streak == 3:
            found.add("hat_trick_completed")
        elif streak == 2 and not b["inningsEnd"] and sum(x["isLegal"] for x in spell) < 24:  # with another ball to come
            found.add("hat_trick_ball")
    elif not b["isWicket"] and _run_of(spell[:-1], _credited) == 2:
        found.add("hat_trick_missed")
    over = [x for x in balls if x["over"] == b["over"]]
    if b["overEnd"] and sum(x["isLegal"] for x in over) == 6 and not any(map(_conceded, over)):
        found.add("wicket_maiden" if any(map(_credited, over)) else "maiden_over")
    return found, {"bowler_figures": f"{wickets}/{sum(map(_conceded, spell))}"}


def _stand(b: Ball, balls: list[Ball]) -> Found:
    """The partnership, and what is left of it."""
    found, values = set(), {}
    before = balls[:-1] if b["isWicket"] else balls
    stand = before[len(before) - _run_of(before, lambda x: not x["isWicket"]) :] + ([b] if b["isWicket"] else [])
    together = values["partnership_runs"] = sum(x["runs"] for x in stand)
    if b["isWicket"]:
        if together >= 50:
            found.add("partnership_broken")
        falls = [i for i, x in enumerate(balls) if x["isWicket"]][-3:]
        if len(falls) == 3 and len(balls) - falls[0] <= 12:
            found.add("collapse")
            values |= {"collapse_wickets": 3, "collapse_balls": len(balls) - falls[0]}
    elif mark := _crossed(together, b["runs"], (150, 100, 50)):
        found.add(f"partnership_{mark}")
    return found, values


def _streaks(b: Ball, balls: list[Ball]) -> Found:
    """The first ball, and balls in a row that went the same way."""
    found = {"innings_start" if b["innings"] == 1 else "chase_start"} if len(balls) == 1 else set()
    if (n := _run_of(balls, lambda x: x["isFour"] or x["isSix"])) >= 2:
        return found | {"boundary_streak"}, {"streak": n}
    if (n := _run_of(balls, lambda x: not x["runs"] and not x["isWicket"])) >= 4:
        return found | {"dot_streak"}, {"streak": n}
    return found, {}


def _swing(balls: list[Ball]) -> int:
    """How many points of win chance changed hands on the last ball."""
    if len(balls) < 2 or not (balls[-1].get("win") and balls[-2].get("win")):
        return 0
    team = balls[-1]["battingTeam"]
    return abs(balls[-1]["win"][team] - balls[-2]["win"][team])


# ---- choosing the words ----------------------------------------------------
class CommentaryEngine:
    def __init__(self, bank: dict[str, list[Template]] | None = None) -> None:
        self.bank = bank or load_bank()
        self.last_used: dict[
            str, dict[str, int]
        ] = {}  # match -> words -> when, as a count. By words, because two events may share a sentence
        self.recent: dict[str, deque[str]] = {}
        self.said: dict[str, dict[int, Line]] = {}

    def generate(self, ball: Ball, history: list[Ball] | None = None) -> Line:
        """The line for a ball. `history` is the match so far, with or without the ball itself."""
        match, seq = ball.get("matchId", ""), ball.get("seq", 0)
        reading, rng = read(ball, history or []), random.Random(f"{match}:{seq}")
        moments = reading.milestones[:2] or self._overlay(reading, rng)
        parts: list[tuple[Template, str]] = []
        # Milestones choose first, because their numbers matter most. The event then avoids saying the same ones.
        for key in (*moments, reading.event):
            parts.append(self._pick(match, key, reading, " ".join(text for _, text in parts), rng))
        if len(parts) > 2 and sum(len(text) + 1 for _, text in parts) > LONGEST:
            del parts[1], moments[1]  # the less important of two milestones
        for t, _ in parts:
            self._mark(match, t)
        *after, first = [text for _, text in parts]
        line = Line(
            " ".join([first, *after]),
            reading.event,
            tuple(moments),
            tuple(t.id for t, _ in parts),
            " ".join(after) if reading.milestones else "",
            reading.insight,
        )
        said = self.said.setdefault(match, {})
        said[seq] = line
        while len(said) > REMEMBER:
            del said[next(iter(said))]
        return line

    def line_for(self, ball: Ball, history: list[Ball]) -> Line:
        """The line this ball went out with, or a new one if that was before a restart."""
        return self.said.get(ball["matchId"], {}).get(ball["seq"]) or self.generate(ball, history)

    def examples(self, ball: Ball, history: list[Ball], turn: int) -> list[str]:
        """Two other lines of ours that are true for this ball, without figures: the tone of voice for the AI. `turn` brings others."""
        reading, own = read(ball, history), self.line_for(ball, history).text
        fits = [t for t in self.bank[reading.event] if t.tag in reading.tags and not t.fields & NUMBERS]
        texts = [x for x in dict.fromkeys(_render(t, reading.values) for t in fits) if x not in own]
        random.Random(f"{ball['matchId']}:{ball['seq']}").shuffle(texts)
        return [texts[(2 * turn + i) % len(texts)] for i in range(min(2, len(texts)))]

    def with_milestone(self, text: str, ball: Ball, history: list[Ball]) -> str:
        """Somebody else's words for the ball, with our milestone behind them. The same number is not said twice."""
        line = self.line_for(ball, history)
        if not line.milestone:
            return text
        if not _numbers(text) & _numbers(line.milestone):
            return f"{text} {line.milestone}"
        reading, rng, out = read(ball, history), random.Random(f"{ball['matchId']}:{ball['seq']}:again"), text
        for key in line.moments:
            if key in reading.milestones:
                out += " " + self._pick(ball["matchId"], key, reading, out, rng)[1]
        return out

    def _overlay(self, reading: Reading, rng: random.Random) -> list[str]:
        if not reading.overlays:
            return []
        first = reading.overlays[0]
        return (
            [] if first == "powerplay_boundary" and rng.random() < 0.5 else [first]
        )  # true of every boundary in six overs, so not said each time

    def _pick(self, match: str, event: str, reading: Reading, beside: str, rng: random.Random) -> tuple[Template, str]:
        """A template that is true for this ball and has rested longest, give or take, and its text."""
        used, recent, taken = self.last_used.get(match, {}), self.recent.get(match, ()), _numbers(beside)
        fits = [t for t in self.bank[event] if t.tag in reading.tags and (t.fields & NUMBERS) <= reading.values.keys()]
        fits.sort(key=lambda t: (used.get(t.text, -1), rng.random()))
        rested = fits[: (len(fits) + 1) // 2]
        rng.shuffle(rested)
        order = [t for t in rested + fits[len(rested) :] if t.text not in recent] or fits
        texts = ((t, _render(t, reading.values)) for t in order)
        return next(((t, text) for t, text in texts if not _numbers(text) & taken), None) or (
            order[0],
            _render(order[0], reading.values),
        )

    def _mark(self, match: str, t: Template) -> None:
        used = self.last_used.setdefault(match, {})
        used[t.text] = max(used.values(), default=0) + 1
        self.recent.setdefault(match, deque(maxlen=COOLDOWN)).append(t.text)


def _numbers(text: str) -> set[str]:
    return set(DIGITS.findall(text))


def _render(t: Template, values: dict[str, str]) -> str:
    text = FIELD.sub(lambda m: values.get(m[1]) or NAMES[m[1]], t.text)
    return re.sub(r"(^|[.!?:] )([a-z])", lambda m: m[1] + m[2].upper(), text)  # "the bowler" may open a sentence


engine = CommentaryEngine()
