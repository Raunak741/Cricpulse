"""The scorecard is a pure fold over the balls.

Nothing else in the system stores a total. `MatchState` is rebuilt by replaying
deliveries, so a restart, a second server and the browser all reach the same
numbers from the same facts.

A *delivery* is what happened (who, runs, extra, wicket). `MatchState.play`
turns it into a *ball*: the delivery plus everything derived from it.
"""

from __future__ import annotations

import copy
import random
from dataclasses import dataclass, field
from typing import Any

from .forecast import BUCKETS, MAX_BALLS, MAX_OVERS, best_pick, over_chances, points_for, win_probability
from .squads import TEAMS, Fixture

BALLS_PER_OVER = 6

Ball = dict[str, Any]


def bucket_for(runs: int) -> str:
    return BUCKETS[0] if runs <= 5 else BUCKETS[1] if runs <= 10 else BUCKETS[2]


def overs_text(balls: int) -> str:
    return f"{balls // BALLS_PER_OVER}.{balls % BALLS_PER_OVER}"


def run_rate(runs: int, balls: int) -> float:
    return round(runs * BALLS_PER_OVER / balls, 2) if balls else 0.0


def strike_rate(runs: int, balls: int) -> float:
    return round(runs * 100 / balls, 1) if balls else 0.0


@dataclass
class Batting:
    id: str
    name: str
    runs: int = 0
    balls: int = 0
    fours: int = 0
    sixes: int = 0
    dots: int = 0
    out: str | None = None


@dataclass
class Bowling:
    id: str
    name: str
    balls: int = 0
    runs: int = 0
    wickets: int = 0
    dots: int = 0
    wides: int = 0
    noballs: int = 0
    maidens: int = 0


@dataclass(frozen=True)
class Delivery:
    """What happened, before anybody has counted anything."""

    bowler_id: str
    bat_runs: int
    extras: int
    extra: str | None  # wide, noball, bye or legbye
    wicket: dict[str, Any] | None

    @classmethod
    def read(cls, d: dict[str, Any]) -> Delivery:
        return cls(
            d["bowlerId"], int(d.get("batRuns", 0)), int(d.get("extras", 0)), d.get("extraType"), d.get("wicket")
        )

    @property
    def runs(self) -> int:
        return self.bat_runs + self.extras

    @property
    def legal(self) -> bool:
        """Counts as one of the six."""
        return self.extra not in ("wide", "noball")

    @property
    def conceded(self) -> int:
        """Byes and leg byes are not the bowler's fault."""
        return 0 if self.extra in ("bye", "legbye") else self.runs

    @property
    def ran(self) -> int:
        """Runs the batters ran, which decide who faces next. The first run of a wide is a gift."""
        return {None: self.bat_runs, "noball": self.bat_runs, "wide": self.extras - 1}.get(self.extra, self.extras)


@dataclass
class Innings:
    number: int
    batting: str
    bowling: str
    target: int | None = None
    runs: int = 0
    wickets: int = 0
    balls: int = 0
    extras: dict[str, int] = field(default_factory=lambda: {"wide": 0, "noball": 0, "bye": 0, "legbye": 0})
    bat: dict[str, Batting] = field(default_factory=dict)  # insertion order = batting order
    bowl: dict[str, Bowling] = field(default_factory=dict)
    striker: str | None = None
    non_striker: str | None = None
    bowler: str | None = None  # bowler of the over in progress
    last_bowler: str | None = None  # bowler of the previous over
    overs: list[dict[str, Any]] = field(default_factory=list)
    fow: list[dict[str, Any]] = field(default_factory=list)
    partnerships: list[dict[str, Any]] = field(default_factory=list)
    free_hit: bool = False
    over_open: bool = False  # a ball of the current over has been bowled
    done: bool = False

    def __post_init__(self) -> None:
        if not self.bat:
            order = TEAMS[self.batting].players
            for p in order[:2]:
                self.bat[p.id] = Batting(p.id, p.name)
            self.striker, self.non_striker = order[0].id, order[1].id
            self._new_partnership()

    def _new_partnership(self) -> None:
        self.partnerships.append({"batters": [self.striker, self.non_striker], "runs": 0, "balls": 0})

    @property
    def over_number(self) -> int:
        """1-based number of the over in progress, or about to start."""
        return self.balls // BALLS_PER_OVER + 1

    @property
    def balls_left(self) -> int:
        return MAX_BALLS - self.balls

    @property
    def crease(self) -> tuple[Batting, Batting]:
        """The two in the middle, the one on strike first. Nobody is there once the innings is over."""
        assert self.striker and self.non_striker
        return self.bat[self.striker], self.bat[self.non_striker]

    def next_batter(self) -> str | None:
        return next((p.id for p in TEAMS[self.batting].players if p.id not in self.bat), None)

    # ---- one delivery, step by step ---------------------------------------
    def start_over(self, bowler_id: str) -> None:
        self.over_open, self.bowler = True, bowler_id
        self.overs.append(
            {"over": self.over_number, "bowler": bowler_id, "runs": 0, "wickets": 0, "balls": [], "conceded": 0}
        )
        self.bowl.setdefault(bowler_id, Bowling(bowler_id, TEAMS[self.bowling].player(bowler_id).name))

    def count(self, d: Delivery) -> None:
        """The runs, to everybody they belong to."""
        assert self.bowler
        bat, bowl, over, stand = self.crease[0], self.bowl[self.bowler], self.overs[-1], self.partnerships[-1]
        self.runs += d.runs
        over["runs"] += d.runs
        stand["runs"] += d.runs
        bowl.runs += d.conceded
        over["conceded"] += d.conceded
        if d.extra:
            self.extras[d.extra] += d.extras
        if d.extra == "wide":
            bowl.wides += d.extras
        else:  # nobody faces a wide
            bat.balls += 1
            stand["balls"] += 1
            bat.runs += d.bat_runs
            bat.dots += d.bat_runs == 0
        bat.fours += d.bat_runs == 4
        bat.sixes += d.bat_runs == 6
        bowl.noballs += d.extra == "noball"
        if d.legal:
            self.balls += 1
            bowl.balls += 1
            bowl.dots += d.conceded == 0
        self.free_hit = d.extra == "noball" or (d.extra == "wide" and self.free_hit)

    def take_wicket(self, wicket: dict[str, Any], when: str) -> dict[str, Any]:
        """The wicket with its story: who is out, how, and for how many."""
        assert self.bowler
        victim, bowl = self.bat[wicket["playerId"]], self.bowl[self.bowler]
        self.wickets += 1
        self.overs[-1]["wickets"] += 1
        bowl.wickets += wicket["kind"] != "run out"
        victim.out = describe_dismissal(wicket, bowl.name)
        self.fow.append(
            {"wicket": self.wickets, "runs": self.runs, "over": when, "playerId": victim.id, "player": victim.name}
        )
        return {**wicket, "player": victim.name, "how": victim.out, "runs": victim.runs, "balls": victim.balls}

    def change_ends(self, d: Delivery) -> None:
        """Who faces the next ball: the ends change with every run that was run, and the next batter takes the end of the one who is out."""
        if d.ran % 2:
            self.striker, self.non_striker = self.non_striker, self.striker
        if d.wicket:
            incoming, out = self.next_batter(), d.wicket["playerId"]
            if incoming:
                self.bat[incoming] = Batting(incoming, TEAMS[self.batting].player(incoming).name)
            self.striker, self.non_striker = (incoming if x == out else x for x in (self.striker, self.non_striker))

    def finish_over(self) -> None:
        assert self.bowler
        self.bowl[self.bowler].maidens += self.overs[-1]["conceded"] == 0
        self.striker, self.non_striker = self.non_striker, self.striker
        self.over_open, self.last_bowler, self.bowler = False, self.bowler, None

    def finish_if_done(self) -> None:
        self.done = (
            self.wickets == 10 or self.balls >= MAX_BALLS or (self.target is not None and self.runs >= self.target)
        )
        self.over_open = self.over_open and not self.done


class MatchState:
    """One round (one full match) of a fixture."""

    def __init__(self, fixture: Fixture, round_no: int = 1) -> None:
        self.fixture = fixture
        self.round = round_no
        self.last_seq = 0
        rng = random.Random(f"{fixture.id}:{round_no}")
        first = rng.choice([fixture.home, fixture.away])
        second = fixture.away if first == fixture.home else fixture.home
        won_toss = rng.choice([first, second])
        self.toss = {"winner": won_toss, "decision": "bat" if won_toss == first else "bowl"}
        self.innings: list[Innings] = [Innings(1, first, second)]
        self.result: dict[str, Any] | None = None
        self.balls: list[Ball] = []

    # ---- reading -------------------------------------------------------
    @property
    def current(self) -> Innings:
        return self.innings[-1]

    @property
    def finished(self) -> bool:
        return self.result is not None

    def open_over(self) -> tuple[int, int, int]:
        """(round, innings, over) that fans may predict now: the next over that has not started."""
        if self.finished:
            return self.round + 1, 1, 1
        inn = self.current
        if inn.done:
            return self.round, 2, 1
        over = inn.over_number + (1 if inn.over_open else 0)
        if over <= MAX_OVERS:
            return self.round, inn.number, over
        return (self.round, 2, 1) if inn.number == 1 else (self.round + 1, 1, 1)

    def model_pick(self, innings: int, over: int) -> str:
        """The model's own prediction for an over of this match, made when fans could first make theirs: at the first
        ball of the over before. They may wait five balls longer, so they know more."""
        return self._model_picks().get((innings, over)) or best_pick(over_chances(1, 0, None))

    def _model_picks(self) -> dict[tuple[int, int], str]:
        picks: dict[tuple[int, int], str] = {}
        for b in self.balls:
            if (b["innings"], b["over"] + 1) not in picks:
                picks[b["innings"], b["over"] + 1] = best_pick(
                    over_chances(b["over"] + 1, b["score"]["wickets"], b["score"]["requiredRate"])
                )
        return picks

    def model_record(self) -> dict[str, int]:
        """How the model has done in this match so far."""
        picks, first = self._model_picks(), best_pick(over_chances(1, 0, None))
        points = [
            points_for(picks.get((i.number, o["over"]), first), bucket_for(o["runs"]))
            for i in self.innings
            for o in i.overs
            if i.done or o["over"] < i.over_number
        ]
        return {"played": len(points), "correct": points.count(10), "points": sum(points)}

    def win_chance(self) -> dict[str, int]:
        inn = self.current
        p = win_probability(inn.runs, inn.wickets, 0 if inn.done else inn.balls_left, inn.target)
        if self.result:
            winner = self.result["winner"]
            p = 0.5 if winner is None else float(winner == inn.batting)
        pct = round(p * 100)
        if not self.result:
            pct = min(99, max(1, pct))
        return {inn.batting: pct, inn.bowling: 100 - pct}

    def score(self) -> dict[str, Any]:
        inn = self.current
        need = max(0, inn.target - inn.runs) if inn.target else None
        return {
            "runs": inn.runs,
            "wickets": inn.wickets,
            "balls": inn.balls,
            "overs": overs_text(inn.balls),
            "runRate": run_rate(inn.runs, inn.balls),
            "target": inn.target,
            "need": need,
            "ballsLeft": inn.balls_left,
            "requiredRate": round(need * 6 / inn.balls_left, 2)
            if need and inn.balls_left
            else (0.0 if need == 0 else None),
        }

    # ---- writing -------------------------------------------------------
    def play(self, d: dict[str, Any], *, at: int) -> tuple[MatchState, Ball]:
        """Return the state after delivery `d` and the full ball. `self` is not changed."""
        nxt = self.copy()
        return nxt, nxt._apply(d, at)

    def replay(self, ball: Ball) -> None:
        """Fold a stored ball into this state (used on restart and on follower servers)."""
        self._apply(ball, ball["at"])
        self.last_seq = ball["seq"]
        self.balls[-1] = ball

    def copy(self) -> MatchState:
        dup = copy.copy(self)
        dup.innings = [
            *self.innings[:-1],
            copy.deepcopy(self.innings[-1]),
        ]  # a finished innings never changes, so it is shared
        dup.balls = list(self.balls)
        return dup

    def _apply(self, delivery: dict[str, Any], at: int) -> Ball:
        """Count one delivery in, and return the ball with everything that follows from it."""
        if self.finished:
            raise ValueError("match is over")
        if self.current.done:
            first = self.current
            self.innings.append(Innings(2, first.bowling, first.batting, target=first.runs + 1))
        inn, d = self.current, Delivery.read(delivery)
        (bat, partner), was_free_hit = inn.crease, inn.free_hit
        over_no, ball_no = inn.over_number, inn.balls % BALLS_PER_OVER + 1
        if not inn.over_open:
            inn.start_over(d.bowler_id)
        assert inn.bowler == d.bowler_id, "bowler cannot change during an over"

        inn.count(d)
        wicket = inn.take_wicket(d.wicket, f"{over_no - 1}.{ball_no}") if d.wicket else None
        inn.overs[-1]["balls"].append(ball_symbol(d.bat_runs, d.extras, d.extra, bool(d.wicket)))
        inn.change_ends(d)
        over_end = d.legal and inn.balls % BALLS_PER_OVER == 0
        if over_end:
            inn.finish_over()
        inn.finish_if_done()
        if d.wicket and not inn.done:
            inn._new_partnership()
        if inn.done and inn.number == 2:
            self.result = self._result()

        bowl = inn.bowl[d.bowler_id]
        ball: Ball = {
            "type": "ball",
            "matchId": self.fixture.id,
            "seq": self.last_seq + 1,
            "round": self.round,
            "innings": inn.number,
            "over": over_no,
            "ball": ball_no,
            "label": f"{over_no - 1}.{ball_no}",
            "battingTeam": inn.batting,
            "bowlingTeam": inn.bowling,
            "batterId": bat.id,
            "batter": bat.name,
            "nonStrikerId": partner.id,
            "nonStriker": partner.name,
            "bowlerId": bowl.id,
            "bowler": bowl.name,
            "runs": d.runs,
            "batRuns": d.bat_runs,
            "extras": d.extras,
            "extraType": d.extra,
            "isLegal": d.legal,
            "isFour": d.bat_runs == 4,
            "isSix": d.bat_runs == 6,
            "freeHit": was_free_hit,
            "isWicket": bool(d.wicket),
            "wicket": wicket,
            "symbol": inn.overs[-1]["balls"][-1],
            "batterScore": {"runs": bat.runs, "balls": bat.balls},
            "score": self.score(),
            "overRuns": inn.overs[-1]["runs"],
            "overEnd": over_end or inn.done,
            "inningsEnd": inn.done,
            "matchEnd": self.finished,
            "next": {"strikerId": inn.striker, "nonStrikerId": inn.non_striker},
            "result": self.result,
            "at": at,
        }
        ball["text"] = instant_text(ball, delivery)
        self.balls.append(ball)
        ball["win"] = self.win_chance()
        self.last_seq = ball["seq"]
        return ball

    def _result(self) -> dict[str, Any]:
        first, second = self.innings
        if second.runs > first.runs:
            left = 10 - second.wickets
            return {
                "winner": second.batting,
                "text": f"{TEAMS[second.batting].name} won by {left} wicket{'s' if left != 1 else ''}",
            }
        if second.runs == first.runs:
            return {"winner": None, "text": "Match tied"}
        margin = first.runs - second.runs
        return {
            "winner": first.batting,
            "text": f"{TEAMS[first.batting].name} won by {margin} run{'s' if margin != 1 else ''}",
        }


# ---- words ---------------------------------------------------------------
def ball_symbol(bat_runs: int, extras: int, extra: str | None, wicket: bool) -> str:
    if wicket:
        return "W"
    if extra == "wide":
        return "wd" if extras == 1 else f"{extras}wd"
    if extra == "noball":
        return "nb" if not bat_runs else f"{bat_runs}nb"
    if extra in ("bye", "legbye"):
        return f"{extras}{'b' if extra == 'bye' else 'lb'}"
    return str(bat_runs)


def describe_dismissal(w: dict[str, Any], bowler: str) -> str:
    fielder = w.get("fielder")
    b = bowler.split()[-1]
    return {
        "bowled": f"b {b}",
        "lbw": f"lbw b {b}",
        "caught": f"c & b {b}" if fielder == bowler else f"c {(fielder or '').split(' ')[-1]} b {b}",
        "stumped": f"st {(fielder or '').split(' ')[-1]} b {b}",
        "run out": f"run out ({(fielder or '').split(' ')[-1]})",
        "hit wicket": f"hit wicket b {b}",
    }[w["kind"]]


def instant_text(b: Ball, d: dict[str, Any]) -> str:
    """The plain description that travels with the ball itself. Where it was hit is only in the delivery."""
    who = f"{b['bowler'].split()[-1]} to {b['batter'].split()[-1]}"
    if b["isWicket"]:
        w = b["wicket"]
        return f"{who}, out! {w['player']} {w['how']}, {w['runs']} ({w['balls']})"
    extra = b["extraType"]
    if extra == "wide":
        return f"{who}, wide" + (f", {b['extras']} runs" if b["extras"] > 1 else "")
    if extra == "noball":
        return (
            f"{who}, no-ball" + (f" and {plural(b['batRuns'])} off the bat" if b["batRuns"] else "") + ". Free hit next"
        )
    if extra:
        return f"{who}, {plural(b['extras'], 'bye' if extra == 'bye' else 'leg bye')}"
    where = f", {d['shot']} {d['zone']}" if d.get("shot") else ""
    head = {0: "no run", 4: "four", 6: "six"}.get(b["batRuns"], plural(b["batRuns"]))
    return f"{who}, {head}{where}"


def plural(n: int, word: str = "run") -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"
