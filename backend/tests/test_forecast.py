"""Do the forecasts mean what they say? Of all balls where the win chance is 70%, that side should win about 70 of 100."""

import random

from app.cricket.engine import MatchState, bucket_for
from app.cricket.forecast import BUCKETS, PAR_SCORE, best_pick, expected_runs, over_chances, points_for, win_probability
from app.cricket.simulator import next_delivery
from app.cricket.squads import FIXTURES


def play(seed):
    """One match. Every ball: innings, chance of the side batting, whether it went on to win, and the state behind it.
    And every over: its number, wickets and required rate when it could first be predicted, and the range it ended in."""
    st, rng, balls, opened, overs = MatchState(FIXTURES[seed % 2], seed), random.Random(f"win:{seed}"), [], {}, []
    while not st.finished:
        b = st._apply(next_delivery(st, rng), 0)
        i, s = st.current, b["score"]
        opened.setdefault((b["innings"], b["over"] + 1), (s["wickets"], s["requiredRate"]))
        if b["overEnd"]:
            overs.append((b["over"], *opened.get((b["innings"], b["over"]), (0, None)), bucket_for(b["overRuns"])))
        if not st.finished:
            left = 0 if i.done else i.balls_left
            balls.append(
                (
                    i.number,
                    win_probability(i.runs, i.wickets, left, i.target),
                    i.batting,
                    left,
                    i.wickets,
                    i.runs,
                    i.target or 0,
                )
            )
    winner, first = st.result["winner"], st.innings[0].runs
    return [
        (n, p, 0.5 if winner is None else float(winner == side), left, wickets, runs, target, first)
        for n, p, side, left, wickets, runs, target in balls
    ], overs


def table(said_and_done, steps=5):
    """(said, happened, how often) for each part of the scale, and the Brier score: the average squared error, 0 to 1."""
    boxes = [[r for r in said_and_done if min(steps - 1, int(r[0] * steps)) == k] for k in range(steps)]
    return [(sum(p for p, _ in b) / len(b), sum(y for _, y in b) / len(b), len(b)) for b in boxes if b], sum(
        (p - y) ** 2 for p, y in said_and_done
    ) / len(said_and_done)


def test_the_forecasts_mean_what_they_say():
    matches = [play(seed) for seed in range(240)]
    balls, overs = [b for m, _ in matches for b in m], [o for _, m in matches for o in m]
    for innings, usual in ((1, 0.24), (2, 0.16)):  # always saying 50% would score .25
        rows, brier = table([(p, won) for n, p, won, *_ in balls if n == innings])
        assert all(abs(said - happened) < 0.09 for said, happened, n in rows if n > 1500), rows
        assert brier < usual
    first = [(runs + expected_runs(left, wickets), total) for n, _, _, left, wickets, runs, _, total in balls if n == 1]
    assert abs(sum(a - b for a, b in first) / len(first)) < 3, "the projected score is right on average"

    chances = [(over_chances(over, wickets, rate), actual) for over, wickets, rate, actual in overs]
    for bucket in BUCKETS:
        rows, _ = table([(c[bucket], float(actual == bucket)) for c, actual in chances])
        assert all(abs(said - happened) < 0.07 for said, happened, n in rows if n > 700), (bucket, rows)
    worth = [
        sum(points_for(pick(c), actual) for c, actual in chances) / len(chances)
        for pick in (best_pick, lambda c: "6-10", lambda c: random.choice(BUCKETS))
    ]
    assert worth[0] > worth[1] + 0.1 > worth[2] + 1, f"the model has to be worth beating: {worth}"


def test_more_runs_balls_or_wickets_in_hand_never_lower_the_chance():
    for target in (None, 180):

        def chance(runs, wickets, bowled, target=target):
            return min(99, max(1, round(100 * win_probability(runs, wickets, 120 - bowled, target))))  # as shown

        for bowled in range(0, 120, 7):
            for wickets in range(10):
                for runs in range(0, 180, 20):
                    assert chance(runs, wickets, bowled) <= chance(runs + 1, wickets, bowled)
                    assert chance(runs, wickets + 1, bowled) <= chance(runs, wickets, bowled)
                    assert target is None or chance(runs, wickets, bowled + 1) <= chance(runs, wickets, bowled)
    assert 185 < PAR_SCORE < 200


def test_the_chances_of_an_over_add_up_and_move_the_right_way():
    for over in range(1, 21):
        for wickets in range(10):
            for rate in (None, 0.0, 4.0, 9.0, 14.0, 60.0):
                c = over_chances(over, wickets, rate)
                assert abs(sum(c.values()) - 1) < 1e-9 and min(c.values()) > 0
    big = lambda *a: over_chances(*a)["11+"]
    assert big(18, 3, None) > big(10, 3, None) > big(10, 7, None) and big(10, 3, 13.0) > big(10, 3, 8.0)


def test_the_models_pick_is_fixed_when_the_over_opens():
    """Whoever predicts on the last ball before an over faces the same pick as whoever did on the first."""
    rng, st, seen, ended = random.Random(4), MatchState(FIXTURES[0]), {}, 0
    while not st.finished:
        st, b = st.play(next_delivery(st, rng), at=0)
        ended += b["overEnd"] or b["inningsEnd"]
        assert st.model_record()["played"] == ended, "an over that is still being bowled does not count yet"
        round_no, innings, over = st.open_over()
        if round_no == st.round:
            seen.setdefault((innings, over), set()).add(st.model_pick(innings, over))
    assert all(len(picks) == 1 for picks in seen.values()) and len({p for picks in seen.values() for p in picks}) > 1
    record = st.model_record()
    done = [(i.number, o["over"], o["runs"]) for i in st.innings for o in i.overs]
    points = [points_for(next(iter(seen.get((i, o), {st.model_pick(i, o)}))), bucket_for(runs)) for i, o, runs in done]
    assert record == {"played": len(done), "correct": points.count(10), "points": sum(points)} and record[
        "points"
    ] > 3 * len(done)
