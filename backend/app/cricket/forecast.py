"""What is likely to happen next: the runs to come, who wins, and how many runs the next over brings.

Three small formulas over figures that everybody can see on the scoreboard. Their numbers were fitted to simulated
matches and tested on others by scripts/forecast.py, which anybody can run again. They know this simulator, not real
cricket: for real matches the same script would need real scorecards.
"""

from __future__ import annotations

import math
from functools import cache

MAX_OVERS = 20
MAX_BALLS = MAX_OVERS * 6
BUCKETS = ("0-5", "6-10", "11+")  # the ranges of runs in an over that fans predict

# Fitted to 4,000 matches. Where the win chance says 45%, the side goes on to win 45 or 46 of 100. Before, these were
# guesses, and a chasing side won 54 of 100.
PACE = 1.58, 1.62  # runs a ball for a side with everything to come: batting first, and chasing
RISE = 0.33, 0.38  # how much faster than that it goes at the end
WICKETS = 1, 0.97, 0.94, 0.89, 0.83, 0.75, 0.63, 0.52, 0.28, 0.1, 0  # what is left of the pace after 0 to 10 wickets
SPREAD = 18.4  # runs by which a chase of 20 overs tends to miss its forecast
PAR_SCORE = round(PACE[1] * MAX_BALLS)  # a first innings that both sides would take


def _logistic(x: float) -> float:
    return 1 / (1 + math.exp(min(50, -x)))


@cache
def expected_runs(balls_left: int, wickets: int, chasing: bool = False) -> float:
    """Runs a side is likely to add. Lost wickets hurt less when few balls remain, the idea behind the DLS tables."""
    if balls_left <= 0 or wickets >= 10:
        return 0.0
    left = balls_left / MAX_BALLS
    runs = PACE[chasing] * balls_left * WICKETS[wickets] ** (0.15 + 1.13 * left) * (1 + RISE[chasing] * (1 - left))
    return max(
        runs, expected_runs(balls_left - 1, wickets, chasing)
    )  # an extra ball never hurts, not even the last pair


def win_probability(runs: int, wickets: int, balls_left: int, target: int | None) -> float:
    """For the side batting. From runs, balls and wickets left, and nothing else."""
    if target is None:  # with no balls left, this is exactly the other side's chance before the first ball of the chase
        return _logistic(
            (runs + 1 + expected_runs(balls_left, wickets) - PACE[1] * MAX_BALLS)
            / (SPREAD + 7 * balls_left / MAX_BALLS)
        )
    # The spread follows the root of the runs to come, so that a wasted ball can never help.
    to_come = max(0.02, expected_runs(balls_left, wickets, chasing=True))
    return _logistic((to_come - (target - runs)) / (SPREAD * math.sqrt(to_come / (PACE[1] * MAX_BALLS))))


def over_chances(over: int, wickets: int, required_rate: float | None) -> dict[str, float]:
    """How likely each range of runs is in an over that is still to come. Sides start with care, let go in the last
    five overs, slow down with every wicket, and hurry when the rate they need is high."""
    push = max(-4.2, min(5.4, required_rate - 9.2)) if required_rate is not None else 0
    pace = -0.19 * (over <= 6) + 0.85 * (over >= 16) - 0.117 * wickets + 0.12 * push - 0.1 * (required_rate is not None)
    low, middle = _logistic(-1.52 - pace), _logistic(0.37 - pace)
    return dict(zip(BUCKETS, (low, middle - low, 1 - middle), strict=True))


def points_for(picked: str, actual: str) -> int:
    """10 for the right bucket, 3 for the one next to it, otherwise 0."""
    return {0: 10, 1: 3}.get(abs(BUCKETS.index(picked) - BUCKETS.index(actual)), 0)


def best_pick(chances: dict[str, float]) -> str:
    """The range that is worth the most points on average. Not always the likeliest: the middle one is never far off."""
    return max(BUCKETS, key=lambda b: sum(p * points_for(b, actual) for actual, p in chances.items()))
