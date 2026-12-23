"""Does the win chance mean what it says?

    python scripts/win_model.py [matches]         plays that many new matches (4000, 15 seconds) and compares what the
                                                  model says with what happens
    python scripts/win_model.py [matches] --fit   also looks for better numbers (pip install numpy scipy; one minute).
                                                  Put them into app/cricket/engine.py by hand if they are better.
"""
import os
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "backend" / d) for d in ("", "tests")]
from test_win_model import play, table  # noqa: E402

from app.cricket import engine as E  # noqa: E402


def matches(first: int, count: int) -> list[tuple]:
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 4)) as pool:
        return [r for m in pool.map(play, range(first, first + count), chunksize=25) for r in m]


def fit(rows: list[tuple]) -> None:
    import numpy as np
    from scipy.optimize import minimize
    n, _, won, balls, wickets, runs, target, total = np.array(random.Random(0).sample(rows, min(len(rows), 90_000)), float).T
    wickets, left, first = wickets.astype(int), balls / E.MAX_BALLS, n == 1

    def to_come(t, chasing):
        kept = np.concatenate([[1.0], np.exp(-np.cumsum(np.exp(t[8:]))), [1e-9]])  # each wicket leaves less than the one before
        return t[0 + chasing] * balls * kept[wickets] ** (t[4] + t[5] * left) * (1 + t[2 + chasing] * (1 - left))

    def loss(t):
        chase = np.maximum(.02, to_come(t, 1))
        z = np.where(first, (runs + 1 + to_come(t, 0) - t[1] * E.MAX_BALLS) / (t[6] + t[7] * left), (chase - target + runs) / (t[6] * np.sqrt(chase / (t[1] * E.MAX_BALLS))))
        # How surprised is it by the winner? And, more lightly, how far off is the projected score?
        return np.logaddexp(0, np.where(won > .5, -z, z)).mean() + .0004 * ((runs + to_come(t, 0) - total)[first] ** 2).mean()
    lost = -np.log(np.array(E.WICKETS[:-1]))
    t = minimize(loss, [*E.PACE, *E.RISE, .15, 1.13, E.SPREAD, 7, *np.log(np.diff(lost))], method="L-BFGS-B", options={"maxiter": 60}).x
    print(f"PACE {t[0]:.2f}, {t[1]:.2f}   RISE {t[2]:.2f}, {t[3]:.2f}   exponent {t[4]:.2f} + {t[5]:.2f} * left   SPREAD {t[6]:.1f} + {t[7]:.1f} * left")
    print("WICKETS", [round(float(x), 2) for x in np.concatenate([[1.0], np.exp(-np.cumsum(np.exp(t[8:]))), [0]])])


if __name__ == "__main__":
    count = next((int(a) for a in sys.argv[1:] if a.isdigit()), 4000)
    seen = matches(10**6, count)
    for innings in (1, 2):
        rows, brier = table(seen, innings, 10)
        print(f"innings {innings}, chance of the side batting. Brier score {brier:.4f} (always 50% scores 0.25)")
        print("   said      " + "".join(f"{100 * said:5.0f}%" for said, _, _ in rows) + "\n   happened  " + "".join(f"{100 * happened:5.0f}%" for _, happened, _ in rows))
    if "--fit" in sys.argv:
        fit(matches(0, count))
