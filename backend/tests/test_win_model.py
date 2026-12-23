"""Does the win chance mean what it says? Of all balls where it says 70%, that side should win about 70 of 100 matches."""
import random

from app.cricket.engine import PAR_SCORE, MatchState, batting_win_probability, expected_runs
from app.cricket.simulator import next_delivery
from app.cricket.squads import FIXTURES


def play(seed):
    """Every ball of one match: innings, chance of the side batting, whether it went on to win, and the state the chance was made from."""
    st, rng, seen = MatchState(FIXTURES[seed % 2], seed), random.Random(f"win:{seed}"), []
    while not st.finished:
        st._apply(next_delivery(st, rng), 0)
        i = st.current
        if not st.finished:
            seen.append((i.number, batting_win_probability(i), i.batting, 0 if i.done else i.balls_left, i.wickets, i.runs, i.target or 0))
    winner, first = st.result["winner"], st.innings[0].runs
    return [(n, p, .5 if winner is None else float(winner == side), balls, wickets, runs, target, first) for n, p, side, balls, wickets, runs, target in seen]


def table(rows, innings, steps=5):
    """(said, happened, balls) for each fifth of the scale, and the Brier score: the average squared error, 0 to 1."""
    rows = [(p, won) for n, p, won, *_ in rows if n == innings]
    boxes = [[r for r in rows if min(steps - 1, int(r[0] * steps)) == k] for k in range(steps)]
    return [(sum(p for p, _ in b) / len(b), sum(w for _, w in b) / len(b), len(b)) for b in boxes if b], sum((p - w) ** 2 for p, w in rows) / len(rows)


def test_the_win_chance_means_what_it_says():
    rows = [r for seed in range(240) for r in play(seed)]
    for innings, usual in ((1, .24), (2, .16)):  # always saying 50% would score .25
        said_and_done, brier = table(rows, innings)
        assert all(abs(said - happened) < .09 for said, happened, balls in said_and_done if balls > 1500), said_and_done
        assert brier < usual
    first = [(runs + expected_runs(balls, wickets), total) for n, _, _, balls, wickets, runs, _, total in rows if n == 1]
    assert abs(sum(a - b for a, b in first) / len(first)) < 3, "the projected score is right on average"


def test_more_runs_balls_or_wickets_in_hand_never_lower_the_chance():
    st = MatchState(FIXTURES[0])
    for target in (None, 180):
        st.current.target = target

        def chance(runs, wickets, balls):
            st.current.runs, st.current.wickets, st.current.balls = runs, wickets, balls
            return min(99, max(1, round(100 * batting_win_probability(st.current))))  # as shown
        for balls in range(0, 120, 7):
            for wickets in range(10):
                for runs in range(0, 180, 20):
                    assert chance(runs, wickets, balls) <= chance(runs + 1, wickets, balls)
                    assert chance(runs, wickets + 1, balls) <= chance(runs, wickets, balls)
                    assert target is None or chance(runs, wickets, balls + 1) <= chance(runs, wickets, balls)
    assert 185 < PAR_SCORE < 200
