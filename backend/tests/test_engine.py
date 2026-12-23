"""The scorecard, checked by hand and then by invariants over whole simulated matches."""

import json
import random

import pytest

from app.cricket.engine import MAX_BALLS, MatchState, bucket_for, strike_rate
from app.cricket.forecast import expected_runs, points_for
from app.cricket.simulator import next_delivery
from app.cricket.squads import FIXTURES, TEAMS

DEMO = FIXTURES[0]


def play(deliveries, state=None):
    st = state or MatchState(DEMO)
    balls = []
    for d in deliveries:
        if isinstance(d, int):
            d = {"batRuns": d}
        bowler = d.pop("bowler", None) or st.current.bowler or first_free_bowler(st)
        st, b = st.play({"bowlerId": bowler, **d}, at=0)
        balls.append(b)
    return st, balls


def first_free_bowler(st):
    return next(p.id for p in TEAMS[st.current.bowling].bowlers if p.id != st.current.last_bowler)


def wicket(kind, st_or_id, fielder="Someone Else", **kw):
    return {"wicket": {"kind": kind, "playerId": st_or_id, "fielder": fielder}, **kw}


def test_one_over_by_hand():
    # 1, 4, wide, 6, no-ball + 1, dot, 2 leg byes, 3 -> 6 legal balls, 19 runs
    st, balls = play(
        [
            1,
            4,
            {"extraType": "wide", "extras": 1},
            6,
            {"extraType": "noball", "extras": 1, "batRuns": 1},
            0,
            {"extraType": "legbye", "extras": 2},
            3,
        ]
    )
    inn = st.current
    p1, p2 = list(inn.bat.values())
    assert (inn.runs, inn.wickets, inn.balls) == (19, 0, 6)
    assert balls[-1]["score"]["overs"] == "1.0" and balls[-1]["score"]["runRate"] == 19.0
    assert [b["label"] for b in balls] == ["0.1", "0.2", "0.3", "0.3", "0.4", "0.4", "0.5", "0.6"]
    assert [b["isLegal"] for b in balls] == [True, True, False, True, False, True, True, True]
    # opener: 1, then back on strike after the single off the no-ball: 0, 2 leg byes, 3
    assert (p1.runs, p1.balls) == (4, 4)
    assert (p2.runs, p2.balls, p2.fours, p2.sixes) == (11, 3, 1, 1)
    # leg byes are not the bowler's fault; wides and no-balls are
    bowler = next(iter(inn.bowl.values()))
    assert (bowler.runs, bowler.balls, bowler.wides, bowler.noballs) == (17, 6, 1, 1)
    assert inn.extras == {"wide": 1, "noball": 1, "bye": 0, "legbye": 2}
    assert balls[-1]["overEnd"] and balls[-1]["overRuns"] == 19


def test_strike_changes_on_odd_runs_and_at_the_end_of_the_over():
    st, balls = play([1])
    a, b = balls[0]["batterId"], balls[0]["nonStrikerId"]
    assert balls[0]["next"] == {"strikerId": b, "nonStrikerId": a}
    st, balls = play([0, 0, 0, 0, 1], st)  # b faces; single off the last ball, then ends swap: b keeps strike
    assert balls[-1]["overEnd"] and balls[-1]["next"]["strikerId"] == b
    st, balls = play([{"extraType": "wide", "extras": 2}], st)  # they ran one on the wide
    assert balls[-1]["next"]["strikerId"] == a


def test_wickets_partnerships_and_credit():
    st = MatchState(DEMO)
    a, b = st.current.striker, st.current.non_striker
    st, balls = play([4, wicket("caught", a)], st)
    inn = st.current
    third = list(inn.bat)[2]
    assert balls[-1]["next"]["strikerId"] == third
    assert inn.fow[0] | {} == {"wicket": 1, "runs": 4, "over": "0.2", "playerId": a, "player": inn.bat[a].name}
    st, balls = play([wicket("run out", b, batRuns=1)], st)  # one completed, non-striker short of his ground
    inn = st.current
    bowler = next(iter(inn.bowl.values()))
    assert (inn.runs, inn.wickets, bowler.wickets) == (5, 2, 1), "a run out is not the bowler's wicket"
    assert [p["runs"] for p in inn.partnerships] == [4, 1, 0]
    assert b not in balls[-1]["next"].values()


def test_maiden_needs_nothing_conceded_but_allows_byes():
    st, _ = play([0, 0, {"extraType": "bye", "extras": 1}, 0, 0, 0])
    assert next(iter(st.current.bowl.values())).maidens == 1


def test_all_out_ends_innings_and_chase_stops_at_target():
    st = MatchState(DEMO)
    st, _ = play([6], st)
    while not st.current.done:
        st, balls = play([wicket("bowled", st.current.striker)], st)
    assert balls[-1]["inningsEnd"] and st.innings[0].runs == 6 and st.innings[0].wickets == 10
    assert balls[-1]["next"]["strikerId"] is None or balls[-1]["score"]["wickets"] == 10
    bowler = TEAMS[st.innings[0].batting].bowlers[0].id
    st, b = st.play({"bowlerId": bowler, "batRuns": 6}, at=0)
    assert b["innings"] == 2 and b["score"]["target"] == 7 and b["score"]["need"] == 1 and not st.finished
    st, b = st.play({"bowlerId": bowler, "batRuns": 1}, at=0)
    assert b["matchEnd"] and b["score"]["need"] == 0 and st.result["text"].endswith("won by 10 wickets")
    assert b["win"][st.result["winner"]] == 100


@pytest.mark.parametrize("runs,bucket", [(0, "0-5"), (5, "0-5"), (6, "6-10"), (10, "6-10"), (11, "11+"), (36, "11+")])
def test_buckets(runs, bucket):
    assert bucket_for(runs) == bucket


def test_points_are_10_3_0():
    assert [points_for("0-5", x) for x in ("0-5", "6-10", "11+")] == [10, 3, 0]
    assert [points_for("6-10", x) for x in ("0-5", "6-10", "11+")] == [3, 10, 3]
    assert [points_for("11+", x) for x in ("0-5", "6-10", "11+")] == [0, 3, 10]


def test_open_over_moves_when_the_over_starts():
    st = MatchState(DEMO)
    assert st.open_over() == (1, 1, 1)
    st, _ = play([{"extraType": "wide", "extras": 1}], st)
    assert st.open_over() == (1, 1, 2), "a wide starts the over too"
    st, _ = play([0] * 5, st)
    assert st.open_over() == (1, 1, 2)
    st, _ = play([0], st)
    assert st.current.balls == 6 and st.open_over() == (1, 1, 2), "over 2 stays open until its first ball"
    st, _ = play([0], st)
    assert st.open_over() == (1, 1, 3)


def test_the_open_over_crosses_into_the_next_innings_and_the_next_match():
    seen = set()
    for seed in range(12):
        rng, st = random.Random(seed), MatchState(DEMO, 4)
        while not st.finished:
            st, b = st.play(next_delivery(st, rng), at=0)
            if b["inningsEnd"] and not b["result"]:
                assert st.open_over() == (4, 2, 1), "the first innings is over"
                seen.add("innings")
            elif b["over"] == 20 and not b["inningsEnd"]:
                assert st.open_over() == ((4, 2, 1) if b["innings"] == 1 else (5, 1, 1)), "no over 21"
                seen.add(("last over", b["innings"]))
        assert st.open_over() == (5, 1, 1), "the match is over"
    assert len(seen) == 3


@pytest.mark.parametrize(
    "delivery,said",
    [
        ({"batRuns": 0}, "no run"),
        ({"batRuns": 0, "shot": "defended to", "zone": "cover"}, "no run, defended to cover"),
        ({"batRuns": 1}, "1 run"),
        ({"batRuns": 3}, "3 runs"),
        ({"batRuns": 4, "shot": "cut behind", "zone": "point"}, "four, cut behind point"),
        ({"batRuns": 6}, "six"),
        ({"extraType": "wide", "extras": 1}, "wide"),
        ({"extraType": "wide", "extras": 2}, "wide, 2 runs"),
        ({"extraType": "bye", "extras": 1}, "1 bye"),
        ({"extraType": "bye", "extras": 4}, "4 byes"),
        ({"extraType": "legbye", "extras": 1}, "1 leg bye"),
        ({"extraType": "legbye", "extras": 2}, "2 leg byes"),
        ({"extraType": "noball", "extras": 1}, "no-ball. Free hit next"),
        ({"extraType": "noball", "extras": 1, "batRuns": 1}, "no-ball and 1 run off the bat. Free hit next"),
        ({"extraType": "noball", "extras": 1, "batRuns": 4}, "no-ball and 4 runs off the bat. Free hit next"),
    ],
)
def test_every_kind_of_ball_is_described_as_what_it_was(delivery, said):
    _, [b] = play([delivery])
    assert b["text"] == f"{b['bowler'].split()[-1]} to {b['batter'].split()[-1]}, {said}"
    assert (b["isFour"], b["isSix"]) == (delivery.get("batRuns") == 4, delivery.get("batRuns") == 6)


def test_whole_matches_hold_every_invariant():
    rng, seen_open = random.Random(11), 0
    for n in range(60):
        st = MatchState(DEMO, n + 1)
        balls = []
        while not st.finished:
            before = st.open_over()
            st, b = st.play(next_delivery(st, rng), at=0)
            # A ball never belongs to an over that is still open afterwards.
            assert (b["round"], b["innings"], b["over"]) != st.open_over()
            seen_open += before == (b["round"], b["innings"], b["over"])
            assert sum(b["win"].values()) == 100 and all(0 <= v <= 100 for v in b["win"].values())
            balls.append(b)
        for i in st.innings:
            mine = [b for b in balls if b["innings"] == i.number]
            assert (
                i.runs == sum(b["runs"] for b in mine) == sum(x.runs for x in i.bat.values()) + sum(i.extras.values())
            )
            assert i.balls == sum(b["isLegal"] for b in mine) == sum(x.balls for x in i.bowl.values()) <= MAX_BALLS
            assert (
                i.wickets
                == sum(b["isWicket"] for b in mine)
                == len(i.fow)
                == sum(x.out is not None for x in i.bat.values())
                <= 10
            )
            assert i.runs == sum(o["runs"] for o in i.overs) == sum(p["runs"] for p in i.partnerships)
            assert all(x.balls <= 24 for x in i.bowl.values()), "nobody bowls more than 4 overs"
            order = [o["bowler"] for o in i.overs]
            assert all(x != y for x, y in zip(order, order[1:])), "nobody bowls two overs running"
            for pid, x in i.bowl.items():  # every figure of a bowler, counted again from the balls
                his = [b for b in mine if b["bowlerId"] == pid]
                cost = [b["batRuns"] + (b["extras"] if b["extraType"] in ("wide", "noball") else 0) for b in his]
                got = [b for b in his if b["isWicket"] and b["wicket"]["kind"] != "run out"]
                assert (x.runs, x.wickets, x.balls) == (sum(cost), len(got), sum(b["isLegal"] for b in his))
                assert x.dots == cost.count(0), "a bye is no run off the bowler"
        # Replaying stored balls (as a restart does) gives the identical scorecard.
        again = MatchState(DEMO, n + 1)
        for b in balls:
            again.replay(json.loads(json.dumps(b)))
        assert [vars(i) for i in again.innings] == [vars(i) for i in st.innings] and again.result == st.result
    assert seen_open > 1000


def test_rates_by_hand():
    assert strike_rate(49, 28) == 175.0 and strike_rate(1, 3) == 33.3 and strike_rate(0, 0) == 0.0
    st = MatchState(DEMO)
    assert st.play({"bowlerId": first_free_bowler(st), "batRuns": 1}, at=0)[1]["seq"] == 1, "balls are numbered from 1"
    st.innings[0].target, st.innings[0].runs, st.innings[0].balls = 196, 143, 94
    assert st.score()["requiredRate"] == 12.23, "53 from 26, with two decimals"


def test_expected_runs_fall_with_wickets_and_balls():
    assert (
        expected_runs(120, 0)
        > expected_runs(120, 5)
        > expected_runs(60, 5)
        > expected_runs(60, 9)
        > expected_runs(0, 0)
        == 0
    )


def test_win_chance_does_not_jump_when_the_sides_change_over():
    rng = random.Random(8)
    for n in range(40):
        st, last = MatchState(DEMO, n + 1), None
        while not st.finished:
            st, b = st.play(next_delivery(st, rng), at=0)
            if last and last["innings"] == 1 and b["innings"] == 2 and b["runs"] <= 1 and not b["isWicket"]:
                assert abs(b["win"]["IND"] - last["win"]["IND"]) <= 4
            last = b
