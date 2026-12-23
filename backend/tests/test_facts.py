"""The sentences of "Ask the match", counted again from the balls by other means."""

import random
import re

import pytest
from test_ai import match_at

from app.cricket.engine import MatchState
from app.cricket.simulator import next_delivery
from app.cricket.squads import FIXTURES, TEAMS
from app.services import ask, facts


def numbers(text):
    return [int(n) for n in re.findall(r"(?<![\d.])\d+(?![\d.]*\d)", text)]


def played(seed, fixture=0, balls=400):
    st, rng = MatchState(FIXTURES[fixture], seed), random.Random(seed)
    while not st.finished and len(st.balls) < balls:
        st, _ = st.play(next_delivery(st, rng), at=len(st.balls) * 2500)
        yield st


@pytest.mark.parametrize("seed", range(6))
def test_every_ball_of_whole_matches_has_all_its_facts(seed):
    ids = set()
    for st in played(seed, seed % 2):
        f = facts.build(st, {"round": 0, "result": {"text": "India won by 4 runs"}, "innings": []})
        gone = {i for i in ids - f.keys() if i not in ("result",)}
        assert not gone, "an answer that was there a ball ago"
        ids = set(f)
        for i, text in f.items():
            assert text.endswith((".", "?")) and not re.search(
                r"None|\.\.|[{}]|  |-\d|\b1 (?:runs|balls|wickets|fours|sixes)\b|\b1 ball are\b|\blast 1 ", text
            ), (i, text)


@pytest.mark.parametrize("seed", range(6))
def test_figures_agree_with_a_recount(seed):
    *_, st = played(seed, balls=60 + 35 * seed)
    f = facts.build(st)
    for i in st.innings:
        c, balls = i.batting, [b for b in st.balls if b["innings"] == i.number]
        faced = [b for b in balls if b["extraType"] != "wide"]
        assert numbers(f[f"dots:{c}"])[:2] == [sum(not b["batRuns"] for b in faced), len(faced)]
        fours, sixes = sum(b["isFour"] for b in balls), sum(b["isSix"] for b in balls)
        assert numbers(f[f"boundaries:{c}"])[:4] == [fours, sixes, 4 * fours + 6 * sixes, sum(b["runs"] for b in balls)]
        stands = [
            facts_id for facts_id in f if facts_id.startswith("stand:") and set(facts_id.split(":")[1:]) <= set(i.bat)
        ]
        assert len(stands) == len(i.partnerships) and sum(numbers(f[s])[0] for s in stands) == i.runs
        batted = {b["batterId"] for b in balls} | {b["nonStrikerId"] for b in balls} | {i.striker, i.non_striker}
        waiting = [p.name for p in TEAMS[c].players if p.id not in batted]
        assert (f[f"yet_to_bat:{c}"] == f"Still to bat for {TEAMS[c].name}: {', '.join(waiting)}.") is (
            bool(waiting) and not i.done
        )
        for bowler in {b["bowler"] for b in balls}:
            mine = [b for b in balls if b["bowler"] == bowler]
            wickets = sum(b["isWicket"] and b["wicket"]["kind"] != "run out" for b in mine)
            assert (
                f"{bowler} {wickets}/{sum(b['runs'] for b in mine if b['extraType'] not in ('bye', 'legbye'))} ("
                in f[f"attack:{i.bowling}"]
            )
        after = {}
        for b in balls:
            after[b["over"]] = f"{b['score']['runs']}/{b['score']['wickets']}"
        assert all(f[f"over:{i.number}:{n}"].endswith(f"That took them to {score}.") for n, score in after.items())
    whole = {}
    for b in balls:
        whole.setdefault(b["over"], []).append(b)
    five = [o for o in whole.values() if sum(b["isLegal"] for b in o) == 6][-5:]
    if five:
        assert numbers(f["last_5_overs"])[-2:] == [
            sum(b["runs"] for o in five for b in o),
            sum(b["isWicket"] for o in five for b in o),
        ]


def test_two_players_together_and_against_each_other():
    st = match_at(230)
    known = facts.build(st)
    assert facts.between(st, "aus1", "aus2") == {} and "stand:aus1:aus2" in known, "the pair is already among the facts"
    assert facts.between(st, "aus1", "aus9") == {
        "stand:aus1:aus9": "Jack Whitmore and Dylan Frost have not batted together in this match."
    }
    met = [(b["batterId"], b["bowlerId"]) for b in st.balls]
    batter, bowler = max(set(met), key=met.count)
    text = facts.between(st, bowler, batter)[f"duel:{batter}:{bowler}"]
    faced = [b for b in st.balls if (b["batterId"], b["bowlerId"]) == (batter, bowler) and b["extraType"] != "wide"]
    assert numbers(text)[:2] == [len(faced), sum(b["batRuns"] for b in faced)]
    assert "have not met" in next(iter(facts.between(st, "ind11", "aus11").values()))


def test_an_over_that_has_not_come_is_said_to_be_missing():
    st = match_at(150)
    now, before = st.current.batting, st.innings[0].batting
    assert facts.not_bowled(st, 3, None) == {} and facts.not_bowled(st, 19, None) == {}, (
        "the first side had a 19th over"
    )
    assert facts.not_bowled(st, 19, now) == {
        "over:2:19": f"Over 19 of {TEAMS[now].name}'s innings has not been bowled yet."
    }
    assert (
        facts.not_bowled(st, 19, before) == {}
        and facts.not_bowled(st, 35, None) == {}
        and facts.not_bowled(match_at(9), 4, now)
        == {"over:2:4": f"{TEAMS[now].name} have not batted yet in this match."}
    )
    assert ask.by_rules(
        f"what happened in over 19 for {TEAMS[now].name}", st, facts.build(st) | facts.not_bowled(st, 19, now)
    ) == ["over:2:19"]


def test_a_hat_trick_is_three_wickets_of_the_bowlers_own_in_a_row():
    rng = random.Random(1)

    def bowl(kinds):
        st = MatchState(FIXTURES[0])
        for kind in kinds:
            d = next_delivery(st, rng, "W" if kind != "0" else "0")
            while kind != "0" and (d["wicket"]["kind"] == "run out") != (kind == "run out"):
                d = next_delivery(st, rng, "W")
            st, _ = st.play(d, at=0)
        return st

    st = bowl(["0", "W", "W", "W"])
    assert (
        len(facts.hat_tricks(st)) == 1
        and facts.build(st)["hat_trick"] == f"There has been a hat-trick: {st.balls[-1]['bowler']} at 0.4 in innings 1."
    )
    for almost in (["W", "0", "W", "W"], ["W", "W", "run out", "W"], ["W", "W"]):
        assert (
            facts.hat_tricks(bowl(almost)) == []
            and "Nobody has taken a hat-trick" in facts.build(bowl(almost))["hat_trick"]
        )


def test_time_left_follows_the_pace_of_the_match():
    *_, st = played(2, balls=30)  # a ball every 2.5 seconds
    assert "At one every 2.5 seconds" in facts.build(st)["time_left"]
    for n, b in enumerate(st.balls):
        b["at"] = n * 500
    assert "At one every 0.5 seconds" in facts.build(st)["time_left"]


def test_why_says_who_is_ahead_even_if_the_question_has_it_wrong():
    for n in (30, 100, 160, 210, 400):
        st = match_at(n)
        lead = max(st.balls[-1]["win"], key=st.balls[-1]["win"].get)
        for q in ("Why is India losing?", "why are australia losing", "why is india ahead"):
            f = facts.build(st)
            assert ask.by_rules(q, st, f) == ["why"]
            assert re.match(rf"{TEAMS[lead].name} are (just )?ahead" if not st.result else st.result["text"], f["why"])


def test_nobody_is_ahead_at_fifty_fifty():
    """A fan was told: "Australia are ahead in the win model, 50% to 50%."""
    *_, st = played(1, balls=40)
    home, away = st.fixture.home, st.fixture.away
    name = TEAMS[home].name
    for win, why, short in (
        (50, "Neither side is ahead: the win model gives both 50%.", "The win model has it level."),
        (53, f"{name} are just ahead in the win model, 53% to 47%.", f"The win model says {name}, 53%."),
        (80, f"{name} are ahead in the win model, 80% to 20%.", f"The win model says {name}, 80%."),
    ):
        st.balls[-1]["win"] = {home: win, away: 100 - win}
        f = facts.build(st)
        assert f["why"].startswith(why) and short in f["summary"]
