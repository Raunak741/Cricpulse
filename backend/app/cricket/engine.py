"""The scorecard is a pure fold over the balls.

Nothing else in the system stores a total. `MatchState` is rebuilt by replaying
deliveries, so a restart, a second server and the browser all reach the same
numbers from the same facts.

A *delivery* is what happened (who, runs, extra, wicket). `MatchState.play`
turns it into a *ball*: the delivery plus everything derived from it.
"""
from __future__ import annotations

import copy
import math
import random
from dataclasses import dataclass, field
from functools import cache
from typing import Any

from .squads import TEAMS, Fixture

BALLS_PER_OVER = 6
MAX_OVERS = 20
MAX_BALLS = MAX_OVERS * BALLS_PER_OVER
BUCKETS = ("0-5", "6-10", "11+")

Ball = dict[str, Any]


def bucket_for(runs: int) -> str:
    return BUCKETS[0] if runs <= 5 else BUCKETS[1] if runs <= 10 else BUCKETS[2]


def points_for(picked: str, actual: str) -> int:
    """10 for the right bucket, 3 for the one next to it, otherwise 0."""
    distance = abs(BUCKETS.index(picked) - BUCKETS.index(actual))
    return {0: 10, 1: 3}.get(distance, 0)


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
    bat: dict[str, Batting] = field(default_factory=dict)      # insertion order = batting order
    bowl: dict[str, Bowling] = field(default_factory=dict)
    striker: str | None = None
    non_striker: str | None = None
    bowler: str | None = None          # bowler of the over in progress
    last_bowler: str | None = None     # bowler of the previous over
    overs: list[dict[str, Any]] = field(default_factory=list)
    fow: list[dict[str, Any]] = field(default_factory=list)
    partnerships: list[dict[str, Any]] = field(default_factory=list)
    free_hit: bool = False
    over_open: bool = False            # a ball of the current over has been bowled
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

    def next_batter(self) -> str | None:
        return next((p.id for p in TEAMS[self.batting].players if p.id not in self.bat), None)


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

    def win_chance(self) -> dict[str, int]:
        inn = self.current
        p = batting_win_probability(inn)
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
            "runs": inn.runs, "wickets": inn.wickets, "balls": inn.balls, "overs": overs_text(inn.balls),
            "runRate": run_rate(inn.runs, inn.balls), "target": inn.target, "need": need,
            "ballsLeft": inn.balls_left,
            "requiredRate": round(need * 6 / inn.balls_left, 2) if need and inn.balls_left else (0.0 if need == 0 else None),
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
        dup.innings = [*self.innings[:-1], copy.deepcopy(self.innings[-1])]  # a finished innings never changes, so it is shared
        dup.balls = list(self.balls)
        return dup

    def _apply(self, d: dict[str, Any], at: int) -> Ball:
        if self.finished:
            raise ValueError("match is over")
        if self.current.done:
            prev = self.current
            self.innings.append(Innings(2, prev.bowling, prev.batting, target=prev.runs + 1))
        inn = self.current
        bat_team, bowl_team = TEAMS[inn.batting], TEAMS[inn.bowling]

        extra: str | None = d.get("extraType")
        bat_runs, extras = int(d.get("batRuns", 0)), int(d.get("extras", 0))
        legal = extra not in ("wide", "noball")
        total = bat_runs + extras
        wicket = d.get("wicket")
        striker, partner = inn.striker, inn.non_striker
        over_no = inn.over_number
        ball_no = inn.balls % BALLS_PER_OVER + 1
        was_free_hit = inn.free_hit

        if not inn.over_open:
            inn.over_open = True
            inn.bowler = d["bowlerId"]
            inn.overs.append({"over": over_no, "bowler": inn.bowler, "runs": 0, "wickets": 0, "balls": [], "conceded": 0})
        assert inn.bowler == d["bowlerId"], "bowler cannot change during an over"
        over = inn.overs[-1]

        bat = inn.bat[striker]
        bowl = inn.bowl.setdefault(inn.bowler, Bowling(inn.bowler, bowl_team.player(inn.bowler).name))
        stand = inn.partnerships[-1]

        # totals
        inn.runs += total
        if extra:
            inn.extras[extra] += extras
        conceded = total if extra in (None, "wide", "noball") else 0
        bowl.runs += conceded
        over["runs"] += total
        over["conceded"] += conceded
        stand["runs"] += total
        if extra == "wide":
            bowl.wides += extras
        else:
            bat.balls += 1
            bat.runs += bat_runs
            stand["balls"] += 1
            bat.dots += bat_runs == 0
        if extra == "noball":
            bowl.noballs += 1
        is_four, is_six = bat_runs == 4, bat_runs == 6
        bat.fours += is_four
        bat.sixes += is_six
        if legal:
            inn.balls += 1
            bowl.balls += 1
            bowl.dots += conceded == 0
        inn.free_hit = extra == "noball" or (extra == "wide" and was_free_hit)

        # ends change on every run the batters actually ran
        ran = {None: bat_runs, "noball": bat_runs, "wide": extras - 1}.get(extra, extras)
        on, off = (partner, striker) if ran % 2 else (striker, partner)

        wicket_out = None
        if wicket:
            victim = wicket["playerId"]
            inn.wickets += 1
            over["wickets"] += 1
            if wicket["kind"] != "run out":
                bowl.wickets += 1
            how = describe_dismissal(wicket, bowl.name)
            inn.bat[victim].out = how
            inn.fow.append({"wicket": inn.wickets, "runs": inn.runs, "over": f"{over_no - 1}.{ball_no}",
                            "playerId": victim, "player": inn.bat[victim].name})
            wicket_out = {**wicket, "player": inn.bat[victim].name, "how": how,
                          "runs": inn.bat[victim].runs, "balls": inn.bat[victim].balls}
            incoming = inn.next_batter()
            if incoming:
                inn.bat[incoming] = Batting(incoming, bat_team.player(incoming).name)
            on, off = (incoming if on == victim else on), (incoming if off == victim else off)

        over["balls"].append(ball_symbol(bat_runs, extras, extra, bool(wicket)))
        over_end = legal and inn.balls % BALLS_PER_OVER == 0
        if over_end:
            on, off = off, on
            bowl.maidens += over["conceded"] == 0
            inn.over_open, inn.last_bowler, inn.bowler = False, inn.bowler, None

        inn.striker, inn.non_striker = on, off
        chased = inn.target is not None and inn.runs >= inn.target
        inn.done = inn.wickets == 10 or inn.balls >= MAX_BALLS or chased
        if inn.done:
            inn.over_open = False
        elif wicket:
            inn._new_partnership()
        match_end = inn.done and inn.number == 2
        if match_end:
            self.result = self._result()

        ball: Ball = {
            "type": "ball", "matchId": self.fixture.id, "seq": self.last_seq + 1, "round": self.round,
            "innings": inn.number, "over": over_no, "ball": ball_no, "label": f"{over_no - 1}.{ball_no}",
            "battingTeam": inn.batting, "bowlingTeam": inn.bowling,
            "batterId": striker, "batter": bat.name,
            "nonStrikerId": partner, "nonStriker": inn.bat[partner].name,
            "bowlerId": bowl.id, "bowler": bowl.name,
            "runs": total, "batRuns": bat_runs, "extras": extras, "extraType": extra,
            "isLegal": legal, "isFour": is_four, "isSix": is_six, "freeHit": was_free_hit,
            "isWicket": bool(wicket), "wicket": wicket_out,
            "symbol": over["balls"][-1],
            "batterScore": {"runs": bat.runs, "balls": bat.balls},
            "score": self.score(),
            "overRuns": over["runs"], "overEnd": over_end or inn.done, "inningsEnd": inn.done, "matchEnd": match_end,
            "next": {"strikerId": on, "nonStrikerId": off},
            "result": self.result, "at": at,
        }
        ball["text"] = instant_text(ball, d)
        self.balls.append(ball)
        ball["win"] = self.win_chance()
        self.last_seq = ball["seq"]
        return ball

    def _result(self) -> dict[str, Any]:
        first, second = self.innings
        if second.runs > first.runs:
            left = 10 - second.wickets
            return {"winner": second.batting,
                    "text": f"{TEAMS[second.batting].name} won by {left} wicket{'s' if left != 1 else ''}"}
        if second.runs == first.runs:
            return {"winner": None, "text": "Match tied"}
        margin = first.runs - second.runs
        return {"winner": first.batting, "text": f"{TEAMS[first.batting].name} won by {margin} run{'s' if margin != 1 else ''}"}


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
        return f"{who}, no-ball" + (f" and {plural(b['batRuns'])} off the bat" if b["batRuns"] else "") + ". Free hit next"
    if extra:
        return f"{who}, {plural(b['extras'], 'bye' if extra == 'bye' else 'leg bye')}"
    where = f", {d['shot']} {d['zone']}" if d.get("shot") else ""
    head = {0: "no run", 4: "four", 6: "six"}.get(b["batRuns"], plural(b["batRuns"]))
    return f"{who}, {head}{where}"


def plural(n: int, word: str = "run") -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


# ---- win probability -----------------------------------------------------
# The numbers were fitted to 4,000 simulated matches and tested on 4,000 others, by scripts/win_model.py. Where it says
# 45%, the side goes on to win 45 or 46 of 100 matches. Before, they were guesses, and a chasing side won 54 of 100.
PACE = 1.58, 1.62    # runs a ball for a side with everything to come: batting first, and chasing
RISE = .33, .38      # how much faster than that it goes at the end
WICKETS = 1, .97, .94, .89, .83, .75, .63, .52, .28, .1, 0  # what is left of the pace after 0 to 10 wickets
SPREAD = 18.4        # runs by which a chase of 20 overs tends to miss its forecast
PAR_SCORE = round(PACE[1] * MAX_BALLS)  # a first innings that both sides would take


@cache
def expected_runs(balls_left: int, wickets: int, chasing: bool = False) -> float:
    """Runs a side is likely to add. Lost wickets hurt less when few balls remain, the idea behind the DLS tables."""
    if balls_left <= 0 or wickets >= 10:
        return 0.0
    left = balls_left / MAX_BALLS
    runs = PACE[chasing] * balls_left * WICKETS[wickets] ** (.15 + 1.13 * left) * (1 + RISE[chasing] * (1 - left))
    return max(runs, expected_runs(balls_left - 1, wickets, chasing))  # an extra ball never hurts, not even the last pair


def batting_win_probability(inn: Innings) -> float:
    """From runs, balls and wickets left, and nothing else."""
    balls_left = 0 if inn.done else inn.balls_left
    left = balls_left / MAX_BALLS
    if inn.target is None:  # at the end of the innings this is exactly the other side's chance before the first ball of the chase
        margin, spread = inn.runs + 1 + expected_runs(balls_left, inn.wickets) - PACE[1] * MAX_BALLS, SPREAD + 7 * left
    else:  # the spread follows the root of the runs to come, so that a wasted ball can never help
        to_come = max(.02, expected_runs(balls_left, inn.wickets, chasing=True))
        margin, spread = to_come - (inn.target - inn.runs), SPREAD * math.sqrt(to_come / (PACE[1] * MAX_BALLS))
    return 1 / (1 + math.exp(min(50, -margin / spread)))
