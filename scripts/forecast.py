"""Do the forecasts mean what they say?

python scripts/forecast.py [matches]         plays that many new matches (4000, 15 seconds) and compares what the
                                             win chance and the chances of an over say with what happens
python scripts/forecast.py [matches] --fit   also looks for better numbers (pip install numpy scipy; one minute).
                                             Put them into app/cricket/forecast.py by hand if they are better.
"""

import os
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "backend" / d) for d in ("", "tests")]
from test_forecast import play, table  # noqa: E402

from app.cricket import forecast as E  # noqa: E402


def matches(first: int, count: int) -> tuple[list[tuple], list[tuple]]:
    """All balls and all overs of so many matches."""
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 4)) as pool:
        played = list(pool.map(play, range(first, first + count), chunksize=25))
    return [b for balls, _ in played for b in balls], [o for _, overs in played for o in overs]


def show(name: str, rows: list[tuple[float, float]]) -> None:
    boxes, brier = table(rows, 10)
    print(
        f"{name}. Brier score {brier:.4f}\n   said      "
        + "".join(f"{100 * said:5.0f}%" for said, _, _ in boxes)
        + "\n   happened  "
        + "".join(f"{100 * happened:5.0f}%" for _, happened, _ in boxes)
    )


def fit_overs(overs: list[tuple]) -> None:
    import numpy as np
    from scipy.optimize import minimize

    over, wickets, rate = (np.array([o[k] if o[k] is not None else np.nan for o in overs], float) for k in range(3))
    chase, actual = ~np.isnan(rate), np.array([E.BUCKETS.index(o[3]) for o in overs])
    push = np.where(chase, np.clip(np.nan_to_num(rate, nan=9.2) - 9.2, -4.2, 5.4), 0)

    def loss(t):
        pace = t[2] * (over <= 6) + t[3] * (over >= 16) + t[4] * wickets + t[5] * push + t[6] * chase
        low, middle = (1 / (1 + np.exp(-(cut - pace))) for cut in (t[0], t[1]))
        return -np.log(
            np.clip(np.stack([low, middle - low, 1 - middle])[actual, np.arange(len(overs))], 1e-9, 1)
        ).mean()

    t = minimize(loss, [-1.5, 0.4, -0.2, 0.8, -0.1, 0.1, -0.1], method="L-BFGS-B").x
    print(
        "over_chances: cuts {:.2f}, {:.2f}; powerplay {:.2f}, last five {:.2f}, per wicket {:.3f}, per run of required rate {:.2f}, chasing {:.2f}".format(
            *t
        )
    )


def fit(rows: list[tuple]) -> None:
    import numpy as np
    from scipy.optimize import minimize

    n, _, won, balls, wickets, runs, target, total = np.array(
        random.Random(0).sample(rows, min(len(rows), 90_000)), float
    ).T
    wickets, left, first = wickets.astype(int), balls / E.MAX_BALLS, n == 1

    def to_come(t, chasing):
        kept = np.concatenate(
            [[1.0], np.exp(-np.cumsum(np.exp(t[8:]))), [1e-9]]
        )  # each wicket leaves less than the one before
        return t[0 + chasing] * balls * kept[wickets] ** (t[4] + t[5] * left) * (1 + t[2 + chasing] * (1 - left))

    def loss(t):
        chase = np.maximum(0.02, to_come(t, 1))
        z = np.where(
            first,
            (runs + 1 + to_come(t, 0) - t[1] * E.MAX_BALLS) / (t[6] + t[7] * left),
            (chase - target + runs) / (t[6] * np.sqrt(chase / (t[1] * E.MAX_BALLS))),
        )
        # How surprised is it by the winner? And, more lightly, how far off is the projected score?
        return (
            np.logaddexp(0, np.where(won > 0.5, -z, z)).mean()
            + 0.0004 * ((runs + to_come(t, 0) - total)[first] ** 2).mean()
        )

    lost = -np.log(np.array(E.WICKETS[:-1]))
    t = minimize(
        loss,
        [*E.PACE, *E.RISE, 0.15, 1.13, E.SPREAD, 7, *np.log(np.diff(lost))],
        method="L-BFGS-B",
        options={"maxiter": 60},
    ).x
    print(
        f"PACE {t[0]:.2f}, {t[1]:.2f}   RISE {t[2]:.2f}, {t[3]:.2f}   exponent {t[4]:.2f} + {t[5]:.2f} * left   SPREAD {t[6]:.1f} + {t[7]:.1f} * left"
    )
    print("WICKETS", [round(float(x), 2) for x in np.concatenate([[1.0], np.exp(-np.cumsum(np.exp(t[8:]))), [0]])])


if __name__ == "__main__":
    count = next((int(a) for a in sys.argv[1:] if a.isdigit()), 4000)
    balls, overs = matches(10**6, count)
    for innings in (1, 2):
        show(
            f"Win chance of the side batting, innings {innings}", [(p, won) for n, p, won, *_ in balls if n == innings]
        )
    chances = [(E.over_chances(over, wickets, rate), actual) for over, wickets, rate, actual in overs]
    for bucket in E.BUCKETS:
        show(f"An over of {bucket} runs", [(c[bucket], float(actual == bucket)) for c, actual in chances])
    for name, pick in (
        ("the model", E.best_pick),
        ("always 6-10", lambda c: "6-10"),
        ("at random", lambda c: random.choice(E.BUCKETS)),
    ):
        points = [E.points_for(pick(c), actual) for c, actual in chances]
        print(
            f"Predicting overs, {name}: {sum(points) / len(points):.2f} points an over, {100 * points.count(10) / len(points):.0f}% right"
        )
    if "--fit" in sys.argv:
        balls, overs = matches(0, count)
        fit(balls)
        fit_overs(overs)
