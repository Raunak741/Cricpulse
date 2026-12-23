"""The template lines: true for every ball, complete, and not the same one twice in a row."""

import json
import random
import re
import time

import pytest
from test_engine import first_free_bowler, play, wicket

from app.cricket.engine import MatchState
from app.cricket.simulator import next_delivery
from app.cricket.squads import FIXTURES, TEAMS
from app.services import commentary
from app.services import commentary_checks as checks
from app.services import commentary_engine as ce

DEMO = FIXTURES[0]
BANK = ce.load_bank()


@pytest.fixture(scope="module")
def matches():
    """Whole matches, as (ball, the match so far, the state after it)."""
    out = []
    for seed in range(14):
        st, rng, balls = MatchState(FIXTURES[seed % 2], seed + 1), random.Random(seed), []
        while not st.finished:
            st, b = st.play(next_delivery(st, rng), at=0)
            balls.append((b, st.balls, st))
        out.append(balls)
    return out


def said(st, balls, at=-1):
    """What a fresh engine makes of the ball, given the whole match."""
    return ce.CommentaryEngine().generate(balls[at], st.balls)


# ---- the bank ----------------------------------------------------------------
def test_every_event_has_enough_lines():
    raw = json.loads(ce.BANK_FILE.read_text(encoding="utf-8"))
    for event, groups in raw.items():
        for group in [groups["any"]] if "any" in groups else groups.values():
            assert len(group) >= 8, event
            assert sum(not ce.NUMBERS & set(ce.FIELD.findall(t)) for t in group) >= 4, (
                f"{event}: too few lines that need no number"
            )
        lines = [t for g in groups.values() for t in g]
        assert len(lines) == len(set(lines)), f"{event} has a line twice"
        assert max(map(len, lines)) <= 100, event


def test_the_bank_covers_everything_the_engine_can_ask_for_and_nothing_else():
    events = {
        *map(str, range(7)),
        "wide",
        "wide_runs",
        "wide_4",
        "noball",
        "noball_runs",
        "noball_4",
        "noball_6",
        "bye",
        "leg_bye",
        *ce.WICKETS.values(),
        "caught_behind",
        "caught_and_bowled",
        "other_wicket",
    }
    assert set(BANK) == events | set(ce.MILESTONES) | set(ce.OVERLAYS)


@pytest.mark.parametrize(
    "bad", [{"0": {"any": ["Hello {batsman}."]}}, {"0": {"anny": ["Hello."]}}, {"0": {"any": ["Hello {batter."]}}]
)
def test_a_misspelled_template_stops_the_server_and_not_a_match(tmp_path, bad):
    (tmp_path / "bank.json").write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ValueError, match="bank.json"):
        ce.load_bank(tmp_path / "bank.json")


# ---- placeholders ------------------------------------------------------------
def test_every_placeholder_is_filled(matches):
    for balls in matches:
        engine = ce.CommentaryEngine()
        for b, history, _ in balls:
            line = engine.generate(b, history)
            assert line.text and len(line.text) <= ce.LONGEST and not re.search(r"[{}]|None|  ", line.text), line.text
            assert line.text[0].isupper() or line.text[0].isdigit()


def test_all_placeholders_at_once():
    bank = {
        "4": [
            ce.Template(
                "4.0",
                "{batter} {non_striker} {bowler} {runs} {batter_score} {bowler_figures} {team_score} {over_runs}",
                "any",
                frozenset(
                    {
                        "batter",
                        "non_striker",
                        "bowler",
                        "runs",
                        "batter_score",
                        "bowler_figures",
                        "team_score",
                        "over_runs",
                    }
                ),
            )
        ]
    }
    st, balls = play([0, 4])
    b = balls[-1]
    out = ce._render(bank["4"][0], ce.read(b, st.balls).values)
    assert out == f"{b['batter'].split()[-1]} {b['nonStriker'].split()[-1]} {b['bowler'].split()[-1]} 4 4 (2) 0/4 4/0 4"


def test_missing_names_have_a_stand_in_and_missing_numbers_are_never_guessed():
    engine = ce.CommentaryEngine()
    for ball in (
        {"runs": 4},
        {"runs": 0},
        {"isWicket": True},
        {"isWicket": True, "wicket": {"kind": "caught"}},
        {"extraType": "wide"},
        {"batRuns": 6, "bowler": "Jaspreet Gill"},
    ):
        texts = {engine.generate(ball | {"seq": n}).text for n in range(80)}
        assert len(texts) >= 8
        for text in texts:
            assert not re.search(r"[{}]|None|\d", text), text
            assert not re.search(r"(^|[.!?] )[a-z]", text), f"a sentence starts small: {text}"
    assert any("Gill" in engine.generate({"batRuns": 6, "bowler": "Jaspreet Gill", "seq": n}).text for n in range(40))


# ---- truth -------------------------------------------------------------------
def test_every_line_that_could_be_said_is_true_of_its_ball(matches, monkeypatch):
    """The checks that police the AI, on all the templates that fit each ball and not just the one that is picked."""
    facts, checked = checks.ball_facts, set()
    monkeypatch.setattr(checks, "ball_facts", lambda b: {**facts(b), "partner": b["nonStriker"]})
    for balls in matches[:6]:
        for b, history, _ in balls:
            r = ce.read(b, history)
            for t in BANK[r.event]:
                if t.tag in r.tags and (t.fields & ce.NUMBERS) <= r.values.keys():
                    text = ce._render(t, r.values)
                    assert not checks.fault(text, b), (
                        f"{t.id} ({t.tag}): {text!r} for {b['text']!r}: {checks.fault(text, b)}"
                    )
                    checked.add(t.id)
    assert len(checked) > 250


def test_milestones_agree_with_the_scorecard(matches):
    """The engine counts from the balls. The scorecard is counted elsewhere, so the two check each other."""
    seen = set()
    for balls in matches:
        for b, history, st in balls:
            r, inn = ce.read(b, history), next(i for i in st.innings if i.number == b["innings"])
            found = set(r.milestones)
            seen |= found
            bat, bowl = inn.bat[b["batterId"]], inn.bowl[b["bowlerId"]]
            assert r.values["bowler_figures"] == f"{bowl.wickets}/{bowl.runs}"
            for mark in (50, 100):
                if f"batter_{mark}" in found:
                    assert bat.runs >= mark > bat.runs - b["batRuns"]
            for n in (3, 4, 5):
                assert (f"bowler_{n}w" in found) == (
                    bowl.wickets == n and b["isWicket"] and b["wicket"]["kind"] != "run out"
                )
            before = history[-2] if len(history) > 1 else None
            maidens = sum(x.maidens for x in inn.bowl.values())
            if found & {"maiden_over", "wicket_maiden"}:
                assert maidens and inn.overs[b["over"] - 1]["conceded"] == 0 and b["overEnd"] and before
            stand = inn.partnerships[-1 if not b["isWicket"] or inn.done else -2]
            assert int(r.values["partnership_runs"]) == stand["runs"], b["text"]
    assert {
        "batter_50",
        "bowler_3w",
        "partnership_50",
        "team_150",
        "innings_break",
        "match_won",
        "golden_duck",
        "set_batter_out",
        "collapse",
    } <= seen


# ---- milestones, by hand -------------------------------------------------------
def test_a_fifty_is_announced_once_when_it_is_crossed():
    st, balls = play([0, *[4, 4, 4, 4, 4], 0, 0, 0, 0, 0, 0])  # the opener has 20, then the other end
    keep = [i for i, b in enumerate(balls) if b["batRuns"] == 4]
    assert keep and not any("batter_50" in ce.read(b, st.balls).milestones for b in balls)
    ball = balls[-1] | {"batRuns": 6, "runs": 6, "isSix": True, "batterScore": {"runs": 54, "balls": 30}}
    assert "batter_50" in ce.read(ball, []).milestones and "50" in ce.read(ball, []).milestones[0]
    assert "batter_50" not in ce.read(ball | {"batRuns": 4, "batterScore": {"runs": 54, "balls": 30}}, []).milestones, (
        "50 to 54 is not a fifty"
    )
    assert "batter_50" in ce.read(ball | {"batRuns": 1, "batterScore": {"runs": 50, "balls": 30}}, []).milestones
    for total in (100, 150, 200):
        assert ce.read(ball | {"batterScore": {"runs": total + 2, "balls": 60}}, []).milestones[0] == f"batter_{total}"


def test_ducks():
    st = MatchState(DEMO)
    a, partner = st.current.striker, st.current.non_striker
    s1, b1 = play([wicket("bowled", a)], st)
    assert "golden_duck" in said(s1, b1).moments
    s2, b2 = play([0, 0, wicket("bowled", a)], st)
    assert "duck" in said(s2, b2).moments and "golden" not in said(s2, b2).text.lower()
    s3, b3 = play([0, wicket("run out", partner)], st)
    line = said(s3, b3)
    assert "diamond_duck" in line.moments
    out, striker = b3[-1]["wicket"]["player"].split()[-1], b3[-1]["batter"].split()[-1]
    for n in range(60):  # it is the batter at the other end who is out, whatever the template
        text = ce.CommentaryEngine().generate(b3[-1] | {"matchId": f"m{n}"}, []).text
        assert striker not in text or out in text, text
    s4, b4 = play([4, wicket("bowled", a)], st)
    assert not {"duck", "golden_duck", "diamond_duck"} & set(said(s4, b4).moments)


def hat_trick(*deliveries):
    """Bowl these, always at whoever is on strike. "W" is a wicket for the bowler, "R" a run out."""
    st, balls = MatchState(DEMO), []
    for d in deliveries:
        kind = {"W": "bowled", "R": "run out"}.get(d) if isinstance(d, str) else None
        st, new = play([wicket(kind, st.current.striker) if kind else d], st)
        balls += new
    return st, balls


def test_hat_tricks():
    st, balls = hat_trick(0, "W", "W", "W")
    assert "hat_trick_ball" in said(st, balls, 2).moments
    line = said(st, balls)
    assert line.moments[0] == "hat_trick_completed" and "collapse" not in line.moments and line.requires_ai_insight
    assert "hat_trick_missed" in ce.read(*(lambda s, b: (b[-1], s.balls))(*hat_trick("W", "W", 1))).milestones
    for spoiled in (
        ("W", "W", {"extraType": "wide", "extras": 1}, "W"),
        ("W", "R", "W", 0),
        ("W", "W", "R"),
        ("W", 0, "W", "W"),
    ):
        s, b = hat_trick(*spoiled)
        assert "hat_trick_completed" not in ce.read(b[-1], s.balls).milestones, spoiled


def test_a_hat_trick_may_be_spread_over_two_overs():
    st = MatchState(DEMO)
    one, two = [p.id for p in TEAMS[st.current.bowling].bowlers][:2]
    st, _ = play([{"batRuns": 0, "bowler": one} for _ in range(4)], st)
    for d in [*[(one, "W")] * 2, *[(two, 0)] * 6, (one, "W")]:
        st, balls = play(
            [{**(wicket("bowled", st.current.striker) if d[1] == "W" else {"batRuns": 0}), "bowler": d[0]}], st
        )
    assert ce.read(balls[-1], st.balls).milestones[0] == "hat_trick_completed"


def test_maidens():
    st, balls = play([0, 0, 0, 0, 0, 0])
    assert "maiden_over" in said(st, balls).moments and "tidy_over" not in said(st, balls).moments
    st, balls = play([0, 0, {"extraType": "legbye", "extras": 1}, 0, 0, 0])
    assert "maiden_over" in said(st, balls).moments, "leg byes are not the bowler's"
    st, balls = play([0, 0, {"extraType": "wide", "extras": 1}, 0, 0, 0, 0])
    assert "maiden_over" not in ce.read(balls[-1], st.balls).milestones
    st, balls = hat_trick(0, 0, "W", 0, 0, 0)
    assert "wicket_maiden" in said(st, balls).moments


def test_figures_are_left_out_when_part_of_the_innings_is_missing():
    """After a restart with half an innings, "3/12" could really be 4/30."""
    st, balls = play([4, 0, 1, 6, 0, 2, 0, 0, 0, 0, 0])
    assert ce.read(balls[-1], st.balls).values.keys() >= {"bowler_figures", "partnership_runs", "streak"}
    for part in (st.balls[3:], [b for b in st.balls if b["seq"] != 5], []):
        assert not ce.read(balls[-1], part).values.keys() & {"bowler_figures", "partnership_runs", "streak"}


def chase(total, wickets, balls, target, last=1, **more):
    """A ball of a chase after which the score is this."""
    left = 120 - balls
    return {
        "type": "ball",
        "matchId": "demo",
        "seq": 500,
        "round": 1,
        "innings": 2,
        "over": (balls - 1) // 6 + 1,
        "ball": (balls - 1) % 6 + 1,
        "battingTeam": "AUS",
        "bowlingTeam": "IND",
        "batterId": "aus7",
        "batter": "Cooper Nash",
        "nonStrikerId": "aus8",
        "nonStriker": "Ryan Mercer",
        "bowlerId": "ind10",
        "bowler": "Jaspreet Gill",
        "runs": last,
        "batRuns": last,
        "extras": 0,
        "extraType": None,
        "isLegal": True,
        "isFour": last == 4,
        "isSix": last == 6,
        "freeHit": False,
        "isWicket": False,
        "wicket": None,
        "batterScore": {"runs": 20, "balls": 13},
        "overRuns": 7,
        "overEnd": balls % 6 == 0,
        "inningsEnd": False,
        "matchEnd": False,
        "next": {"strikerId": "aus8", "nonStrikerId": "aus7"},
        "result": None,
        "text": f"Gill to Nash, {last} runs, driven to long-off",
        "win": {"AUS": 50, "IND": 50},
        "score": {
            "runs": total,
            "wickets": wickets,
            "balls": balls,
            "overs": f"{balls // 6}.{balls % 6}",
            "target": target,
            "need": max(0, target - total),
            "ballsLeft": left,
            "runRate": 8.0,
            "requiredRate": round((target - total) * 6 / left, 2) if left else None,
        },
    } | more


def test_a_close_finish_is_close():
    assert "close_finish_under_10_runs" in ce.read(chase(172, 6, 115, 180), []).overlays
    assert "close_finish_under_10_runs" in ce.read(chase(172, 9, 70, 180), []).overlays, "one wicket left"
    assert not ce.read(chase(172, 2, 70, 180), []).overlays, "8 from 50 balls is a stroll"
    assert "chase_equation" in ce.read(chase(150, 6, 100, 180), []).overlays
    one = {ce.CommentaryEngine().generate(chase(179, 6, 119, 180, matchId=str(n))).text for n in range(60)}
    assert not any("1 runs" in t or "1 balls" in t for t in one) and any("1 run needed from 1 ball" in t for t in one)


def test_the_end_of_innings_and_matches():
    done = {"inningsEnd": True, "overEnd": True}
    first = {**done, "innings": 1}
    break_ = chase(180, 6, 120, 0, **first)
    break_["score"] |= {"target": None, "need": None}
    assert ce.read(break_, []).milestones[0] == "innings_break" and ce.read(break_, []).values["target"] == "181"
    break_["score"]["wickets"] = 10
    assert ce.read(break_, []).milestones[0] == "all_out"
    won = chase(
        180, 6, 114, 180, 6, **done, matchEnd=True, result={"winner": "AUS", "text": "Australia won by 4 wickets"}
    )
    r = ce.read(won, [])
    assert (
        r.milestones[0] == "match_won"
        and (r.values["winner"], r.values["loser"], r.values["margin"]) == ("Australia", "India", "4 wickets")
        and "chased_early" in r.tags
        and not r.overlays
    )
    lost = chase(170, 8, 120, 180, 0, **done, matchEnd=True, result={"winner": "IND", "text": "India won by 9 runs"})
    r = ce.read(lost, [])
    assert r.values["winner"] == "India" and "defended_total" in r.tags and "chased_early" not in r.tags
    tie = chase(179, 8, 120, 180, 0, **done, matchEnd=True, result={"winner": None, "text": "Match tied"})
    assert ce.read(tie, []).milestones[0] == "match_tied"


def test_one_ball_with_everything_says_the_most_important_things_and_no_number_twice():
    ball = chase(
        182,
        4,
        118,
        180,
        6,
        inningsEnd=True,
        matchEnd=True,
        result={"winner": "AUS", "text": "Australia won by 6 wickets"},
        batterScore={"runs": 104, "balls": 55},
    )
    ball["score"]["need"] = 0
    for n in range(80):
        line = ce.CommentaryEngine().generate(ball | {"matchId": str(n)})
        assert line.moments == ("match_won", "batter_100") and line.event == "6" and len(line.text) <= ce.LONGEST
        numbers = re.findall(r"\d+", line.text.replace("Australia won by 6 wickets", ""))
        assert len(numbers) == len(set(numbers)), line.text


def test_a_line_never_gets_too_long():
    """A wicket for the longest names, with a hat-trick chance and a golden duck on the same ball."""
    st, balls = hat_trick(0, "W", "W")
    b = balls[-1] | {"bowlingTeam": "NZ", "battingTeam": "NZ", "bowler": "Otis Wakefield"}
    b["wicket"] = b["wicket"] | {"kind": "caught", "player": "Caleb Rutherford", "fielder": "Harry Pemberton"}
    lines = [ce.CommentaryEngine().generate(b | {"matchId": str(n)}, st.balls) for n in range(1500)]
    assert max(len(x.text) for x in lines) <= ce.LONGEST and {len(x.moments) for x in lines} == {1, 2}
    assert all(x.moments[0] == "hat_trick_ball" for x in lines), "the more important one stays"


def test_free_hits_and_things_only_other_feeds_have():
    for last, tag in ((6, "boundary"), (1, "runs"), (0, "dot")):
        r = ce.read(chase(100, 2, 60, 180, last, freeHit=True), [])
        assert "free_hit_outcome" in r.overlays and tag in r.tags
    assert (
        "free_hit_outcome"
        not in ce.read(chase(100, 2, 60, 180, 1, freeHit=True, extraType="wide", extras=1, batRuns=0), []).overlays
    ), "a wide does not use it up"
    assert said_event(chase(100, 2, 60, 180, 5)) == "5"
    assert "super_over_ball" in ce.CommentaryEngine().generate(chase(104, 2, 60, 180, superOver=True)).moments
    out = {
        "isWicket": True,
        "wicket": {
            "kind": "timed out",
            "player": "Cooper Nash",
            "playerId": "aus7",
            "runs": 0,
            "balls": 0,
            "how": "timed out",
            "fielder": None,
        },
    }
    assert said_event(chase(100, 2, 60, 180, 0, **out)) == "other_wicket"


def test_a_lucky_four_is_not_praised():
    lucky = chase(30, 0, 12, 180, 4, text="Gill to Nash, four, edged past slip")
    r = ce.read(lucky, [])
    assert "edged" in r.tags and "clean" not in r.tags and not r.overlays
    assert "clean" in ce.read(lucky | {"text": "Gill to Nash, four, driven through the covers"}, []).tags
    for n in range(80):
        assert not re.search(
            r"timing|easy|shot|enjoy", ce.CommentaryEngine().generate(lucky | {"matchId": str(n)}).text
        )


def said_event(ball):
    return ce.CommentaryEngine().generate(ball).event


@pytest.mark.parametrize(
    "kind,fielder,event",
    [
        ("bowled", None, "bowled"),
        ("lbw", None, "lbw"),
        ("caught", "Kabir Iyer", "caught"),
        ("caught", "Rohan Deshpande", "caught_behind"),
        ("caught", "Jaspreet Gill", "caught_and_bowled"),
        ("stumped", "Rohan Deshpande", "stumped"),
        ("run out", "Kabir Iyer", "run_out"),
        ("hit wicket", None, "hit_wicket"),
    ],
)
def test_each_way_of_getting_out(kind, fielder, event):
    ball = chase(
        100,
        3,
        60,
        180,
        0,
        isWicket=True,
        wicket={
            "kind": kind,
            "player": "Cooper Nash",
            "playerId": "aus7",
            "runs": 20,
            "balls": 13,
            "how": "x",
            "fielder": fielder,
        },
    )
    assert said_event(ball) == event


@pytest.mark.parametrize(
    "extra,extras,bat,event",
    [
        ("wide", 1, 0, "wide"),
        ("wide", 2, 0, "wide_runs"),
        ("wide", 5, 0, "wide_4"),
        ("noball", 1, 0, "noball"),
        ("noball", 1, 1, "noball_runs"),
        ("noball", 1, 4, "noball_4"),
        ("noball", 1, 6, "noball_6"),
        ("bye", 4, 0, "bye"),
        ("legbye", 2, 0, "leg_bye"),
    ],
)
def test_each_extra(extra, extras, bat, event):
    assert (
        said_event(chase(100, 3, 60, 180, 0, extraType=extra, extras=extras, batRuns=bat, runs=extras + bat)) == event
    )


def test_the_simulator_bowls_a_hit_wicket_the_scorecard_understands():
    st = MatchState(DEMO)
    st, b = st.play(
        {
            "bowlerId": first_free_bowler(st),
            "wicket": {"kind": "hit wicket", "playerId": st.current.striker, "fielder": None},
        },
        at=0,
    )
    assert b["wicket"]["how"].startswith("hit wicket b ") and next(iter(st.current.bowl.values())).wickets == 1


# ---- variety, repeatability, speed ---------------------------------------------
def test_no_line_comes_back_soon(matches):
    for balls in matches:
        engine, order, words = ce.CommentaryEngine(), [], {t.id: t.text for ts in BANK.values() for t in ts}
        for b, history, _ in balls:
            order += [words[i] for i in engine.generate(b, history).templates]
        for i, t in enumerate(order):
            assert t not in order[max(0, i - ce.COOLDOWN) : i], f"{t!r} again within {ce.COOLDOWN}"
        dots = [t for t in order if t in {x.text for x in BANK["0"]}]
        gaps = [i - max(j for j in range(i) if dots[j] == t) for i, t in enumerate(dots) if t in dots[:i]]
        assert min(gaps, default=99) >= 8, "a dot-ball line rests while others take their turn"


def test_even_a_small_group_does_not_repeat_its_last_three():
    engine = ce.CommentaryEngine(
        {"0": [ce.Template(f"0.{n}", f"Line {'abcd'[n]}.", "any", frozenset()) for n in range(4)]}
    )
    order = [engine.generate({"runs": 0, "seq": n}).text for n in range(60)]
    assert all(t not in order[max(0, i - 3) : i] for i, t in enumerate(order))


def test_the_same_match_reads_the_same(matches):
    one, two = ce.CommentaryEngine(), ce.CommentaryEngine()
    assert [one.generate(b, h) for b, h, _ in matches[0]] == [two.generate(b, h) for b, h, _ in matches[0]]
    other = [ce.CommentaryEngine().generate(b | {"matchId": "x"}, h).text for b, h, _ in matches[0]]
    assert (
        sum(
            a.text == b
            for a, b in zip([ce.CommentaryEngine().generate(b, h) for b, h, _ in matches[0]], other, strict=True)
        )
        < len(other) / 3
    )


def test_matches_do_not_share_a_memory(matches):
    engine = ce.CommentaryEngine()
    for b, h, _ in matches[0]:
        engine.generate(b, h)
    assert set(engine.said) == {"demo"} and len(engine.said["demo"]) <= ce.REMEMBER


def test_a_line_takes_no_time_and_the_ai_is_rarely_needed(matches):
    engine, start = ce.CommentaryEngine(), time.process_time()
    lines = [engine.generate(b, h) for balls in matches for b, h, _ in balls]
    assert (time.process_time() - start) / len(lines) < 0.002
    share = sum(x.requires_ai_insight for x in lines) / len(lines)
    assert 0.01 < share < 0.10, f"{share:.0%}"


# ---- beside the AI ---------------------------------------------------------------
def test_the_ai_line_keeps_the_milestone(matches):
    kept = 0
    for balls in matches[:4]:
        engine = ce.CommentaryEngine()
        for b, history, _ in balls:
            line = engine.generate(b, history)
            out = engine.with_milestone("Words by the AI.", b, history)
            assert out == ("Words by the AI. " + line.milestone if line.milestone else "Words by the AI.")
            kept += bool(line.milestone)
            if line.milestone and (n := re.search(r"\d+", line.milestone)):  # the AI has said that number already
                again = engine.with_milestone(f"That is {n[0]} now.", b, history)
                assert again.startswith(f"That is {n[0]} now. ") and len(again) > len(f"That is {n[0]} now. ")
    assert kept > 20


@pytest.mark.parametrize("mode,share", [("all", 1), ("key", 0.10), ("off", 0)])
def test_who_writes_what_is_a_setting(matches, monkeypatch, mode, share):
    import asyncio

    monkeypatch.setattr(commentary.settings, "commentary_ai", mode)
    monkeypatch.setattr(commentary, "engine", ce.CommentaryEngine())
    runner = type("R", (), {"id": "demo"})()
    desk = commentary.Commentator(runner)
    desk.KEEP = 10_000

    async def go():
        for b, _, st in matches[0]:
            runner.state = st
            await desk.add(runner, b)

    asyncio.run(go())
    got = len(desk.waiting) / len(matches[0])
    assert got == share if mode != "key" else 0 < got < share
