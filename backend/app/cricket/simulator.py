"""Decides what happens on the next delivery. The engine works out what it means."""

from __future__ import annotations

import random
from typing import Any

from .engine import MAX_OVERS, MatchState
from .squads import TEAMS, Player

SHOTS = {
    0: [
        ("defended to", "cover"),
        ("pushed to", "mid-off"),
        ("beaten outside", "off stump"),
        ("blocked back to", "the bowler"),
        ("cut straight to", "point"),
    ],
    1: [
        ("worked to", "midwicket"),
        ("nudged to", "square leg"),
        ("driven to", "long-off"),
        ("dabbed to", "third man"),
        ("tucked to", "fine leg"),
    ],
    2: [
        ("clipped through", "midwicket"),
        ("driven wide of", "long-on"),
        ("placed past", "cover"),
        ("pulled to", "deep square leg"),
    ],
    3: [("driven through", "extra cover"), ("guided past", "backward point")],
    4: [
        ("driven through", "the covers"),
        ("pulled past", "square leg"),
        ("cut behind", "point"),
        ("flicked through", "midwicket"),
        ("glanced past", "fine leg"),
        ("lofted over", "mid-off"),
        ("edged past", "slip"),
    ],
    6: [
        ("launched over", "long-on"),
        ("pulled over", "deep midwicket"),
        ("lifted over", "long-off"),
        ("swept over", "square leg"),
        ("slogged over", "cow corner"),
        ("upper-cut over", "third man"),
        ("hit straight over", "the bowler"),
    ],
}
OUTCOMES = (0, 1, 2, 3, 4, 6)
FORCED = {"0", "1", "2", "3", "4", "6", "W", "wd", "nb"}


def choose_bowler(state: MatchState, rng: random.Random) -> str:
    inn = state.current
    # A finished first innings means the next ball opens the second.
    bowling, bowled, last, over = (
        (inn.batting, {}, None, 1) if inn.done else (inn.bowling, inn.bowl, inn.last_bowler, inn.over_number)
    )
    options = TEAMS[bowling].bowlers
    left = {p.id: MAX_OVERS // 5 - (bowled[p.id].balls // 6 if p.id in bowled else 0) for p in options}
    remaining = MAX_OVERS - over + 1

    def feasible(pick: str) -> bool:
        """After this over, can the rest still be bowled without anyone bowling twice running?"""
        after = {**left, pick: left[pick] - 1}
        rest = remaining - 1
        if sum(after.values()) < rest:
            return False
        others = sum(min(v, (rest + 1) // 2) for k, v in after.items() if k != pick)
        return others + min(after[pick], rest // 2) >= rest

    able = [p for p in options if left[p.id] > 0 and p.id != last]
    pool = [p for p in able if feasible(p.id)] or able
    death = over > 15
    return rng.choices(pool, [(p.bowl / 100) ** (7 if death or over <= 3 else 2) for p in pool])[0].id


def _weights(
    bat: Player, bowl: Player, faced: int, over: int, req: float | None, wickets: int
) -> tuple[list[float], float]:
    skill = (bat.bat - bowl.bowl) / 100
    settled = min(faced, 20) / 20
    w: list[float]
    if over <= 6:
        w, wk = [38, 34, 5, 1, 15, 5], 0.046
    elif over <= 15:
        w, wk = [30, 44, 8, 1, 10, 5], 0.043
    else:
        w, wk = [24, 37, 9, 1, 15, 12], 0.078
    attack = 0.0
    if req is not None:
        attack = max(-0.35, min(0.45, (req - 9.2) / 12))
    boost = 1 + 0.55 * skill + 0.25 * settled + attack
    w = [w[0] * (1 - 0.35 * skill - 0.2 * settled - 0.3 * attack), w[1], w[2], w[3], w[4] * boost, w[5] * boost]
    wk *= (1 - 0.75 * skill) * (1.2 - 0.4 * settled) * (1 + 1.6 * max(0, attack)) * (1 - 0.02 * wickets)
    return [max(0.5, x) for x in w], max(0.012, min(0.22, wk))


def next_delivery(state: MatchState, rng: random.Random, force: str | None = None) -> dict[str, Any]:
    inn = state.current
    opening = inn.done
    if opening:  # first ball of the second innings
        batting, bowling = inn.bowling, inn.batting
        order = TEAMS[batting].players
        striker, partner, faced, over, wickets, free_hit, req = order[0], order[1], 0, 1, 0, False, (inn.runs + 1) / 20
    else:
        batting, bowling = inn.batting, inn.bowling
        striker, partner = (TEAMS[batting].player(x.id) for x in inn.crease)
        faced, over, wickets, free_hit = inn.bat[striker.id].balls, inn.over_number, inn.wickets, inn.free_hit
        req = state.score()["requiredRate"]
    bowler_id = (inn.bowler if inn.over_open and not opening else None) or choose_bowler(state, rng)
    bowler = TEAMS[bowling].player(bowler_id)
    d: dict[str, Any] = {"bowlerId": bowler_id, "batRuns": 0, "extras": 0, "extraType": None}
    weights, wicket_p = _weights(striker, bowler, faced, over, req, wickets)

    roll = rng.random()
    if force == "wd" or (force is None and roll < 0.032):
        return {**d, "extraType": "wide", "extras": rng.choices([1, 2, 5], [90, 6, 4])[0]}
    if force == "nb" or (force is None and roll < 0.037):
        return {**d, "extraType": "noball", "extras": 1, "batRuns": rng.choices([0, 1, 4, 6], [45, 30, 15, 10])[0]}
    if force is None and roll < 0.055:
        return {
            **d,
            "extraType": rng.choice(["bye", "legbye", "legbye"]),
            "extras": rng.choices([1, 2, 4], [80, 10, 10])[0],
        }

    if force == "W" or (force is None and rng.random() < wicket_p):
        return {**d, **_wicket(TEAMS[bowling].players, striker, partner, bowler, free_hit, rng)}

    runs = int(force) if force else rng.choices(OUTCOMES, weights)[0]
    shot, zone = rng.choice(SHOTS[runs])
    if runs == 0 and over > 15 and rng.random() < 0.35:
        shot, zone = "yorker, dug out to", "the bowler"
    return {**d, "batRuns": runs, "shot": shot, "zone": zone}


def _wicket(
    fielders: tuple[Player, ...], striker: Player, partner: Player, bowler: Player, free_hit: bool, rng: random.Random
) -> dict[str, Any]:
    kind = (
        "run out"
        if free_hit
        else rng.choices(["caught", "bowled", "lbw", "stumped", "run out", "hit wicket"], [58, 19, 11, 4, 7, 1])[0]
    )
    keeper = next(p for p in fielders if p.role == "keeper")
    victim, runs, fielder = striker, 0, None
    if kind == "caught":
        fielder = rng.choices(fielders, [3 if p.role == "keeper" else 1 for p in fielders])[0]
    elif kind == "stumped":
        fielder = keeper
    elif kind == "run out":
        fielder = rng.choice(fielders)
        runs = rng.choices([0, 1], [55, 45])[0]
        victim = rng.choice([striker, partner])
    return {
        "batRuns": runs,
        "wicket": {"kind": kind, "playerId": victim.id, "fielder": fielder.name if fielder else None},
    }
