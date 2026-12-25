"""The checks that stand between the AI and the fans, on real lines from the live site and on made-up ones."""

import json
import random
import re
from pathlib import Path

import pytest

from app.cricket.engine import MAX_BALLS, MatchState, overs_text, run_rate
from app.cricket.simulator import SHOTS, next_delivery
from app.cricket.squads import FIXTURES, TEAMS
from app.services import commentary
from app.services import commentary_checks as checks

LINES = [
    json.loads(x) for x in (Path(__file__).parent / "commentary_lines.jsonl").read_text(encoding="utf-8").splitlines()
]


def whole(d):
    """The ball of an example, with everything that follows from what is stored of it."""
    bat, bowl = TEAMS[d["battingTeam"]], TEAMS[d["bowlingTeam"]]
    runs, wickets, balls, target = d["score"]
    need, left = (max(0, target - runs) if target else None), MAX_BALLS - balls
    score = {
        "runs": runs,
        "wickets": wickets,
        "balls": balls,
        "overs": overs_text(balls),
        "runRate": run_rate(runs, balls),
        "target": target,
        "need": need,
        "ballsLeft": left,
        "requiredRate": round(need * 6 / left, 2) if need and left else None,
    }
    bat_runs = d.get("batRuns", 0)
    return {
        "seq": 1,
        "extraType": None,
        "overEnd": False,
        "inningsEnd": False,
        "isWicket": "wicket" in d,
        "wicket": None,
        "result": None,
        "runs": 0,
        "extras": 0,
        "overRuns": 0,
        **d,
        "batRuns": bat_runs,
        "isFour": bat_runs == 4,
        "isSix": bat_runs == 6,
        "label": f"{d['over'] - 1}.{d['ball']}",
        "batter": bat.player(d["batterId"]).name,
        "nonStriker": bat.player(d["nonStrikerId"]).name,
        "bowler": bowl.player(d["bowlerId"]).name,
        "batterScore": {"runs": d["bat"][0], "balls": d["bat"][1]},
        "score": score,
        "next": {"strikerId": d["next"]},
        "win": {d["battingTeam"]: 50, d["bowlingTeam"]: 50},
    }


def of(kind):
    return [pytest.param(x["line"], whole(x["ball"]), id=x["line"][:60]) for x in LINES if x["is"] == kind]


@pytest.mark.parametrize("line,ball", of("false"))
def test_false_lines_that_fans_have_seen_are_refused(line, ball):
    assert checks.fault(line, ball), ball["text"]


@pytest.mark.parametrize("line,ball", of("broken"))
def test_notes_that_fans_have_seen_are_refused(line, ball):
    assert checks.fault(line, ball), ball["text"]


@pytest.mark.parametrize("line,ball", of("good"))
def test_good_lines_that_fans_have_seen_are_kept(line, ball):
    assert not checks.fault(line, ball), ball["text"]


# ---- each check, both ways -------------------------------------------------------
def ball(text="Gill to Nash, 1 run, nudged to square leg", bat=(20, 13), score=(143, 7, 94, 196), **more):
    """Gill bowls to Nash. By default Australia need 53 from 26 after a single."""
    runs = {"no": 0, "four": 4, "six": 6}.get(text.split(", ")[1].split()[0], None)
    runs = int(text.split(", ")[1].split()[0]) if runs is None and text.split(", ")[1][0].isdigit() else runs or 0
    extra = next((e for e in ("wide", "no-ball", "leg bye", "bye") if e in text), None)
    over, n = divmod(score[2] - 1, 6)
    d = {
        "text": text,
        "over": over + 1,
        "ball": n + 1,
        "innings": 2 if score[3] else 1,
        "battingTeam": "AUS",
        "bowlingTeam": "IND",
        "batterId": "aus7",
        "nonStrikerId": "aus8",
        "bowlerId": "ind10",
        "runs": runs or (1 if extra else 0),
        "batRuns": 0 if extra else runs,
        "extraType": extra,
        "overRuns": 9,
        "bat": list(bat),
        "next": "aus8" if runs % 2 else "aus7",
        "score": list(score),
    }
    return whole(d | more)


OUT = {
    "text": "Gill to Nash, out! Cooper Nash c Iyer b Gill, 20 (13)",
    "wicket": {
        "kind": "caught",
        "playerId": "aus7",
        "player": "Cooper Nash",
        "fielder": "Kabir Iyer",
        "how": "c Iyer b Gill",
        "runs": 20,
        "balls": 13,
    },
}
DOT, FIRST = "Gill to Nash, no run, defended to cover", (143, 7, 94, None)


@pytest.mark.parametrize(
    "line,b,ok",
    [
        # who did it
        ("Nash nudges it away and the board ticks over.", ball(), True),
        ("Gill nudges it away and the board ticks over.", ball(), False),
        ("Gill has 20 from 13 and looks set.", ball(), False),
        ("Gill's single brings Nash to 20.", ball(), False),
        ("Gill's over is getting away from him.", ball(), True),
        ("Nash bowls a tidy one.", ball(DOT), False),
        ("Nothing wrong with that from Gill.", ball(DOT), True),
        ("A wide from Gill adds one to the total.", ball("Gill to Nash, wide"), True),
        ("Nash punishes Gill with a boundary to reach 20 from 13.", ball("Gill to Nash, four, cut behind point"), True),
        ("Four from the bowler, and Nash is cruising.", ball("Gill to Nash, four, cut behind point"), False),
        # what changed
        ("Nash stays on 20 from 13.", ball(), False),
        ("Nash stays on 20 from 13.", ball(DOT), True),
        ("Nash moves to 20 from 13.", ball(DOT), False),
        ("Nash moves to 20 from 13.", ball(), True),
        ("Nash moves to 20 from 13 with a leg bye.", ball("Gill to Nash, 1 leg bye"), False),
        ("Australia are still 143/7.", ball(), False),
        ("Australia are still 143/7.", ball(DOT), True),
        ("A solid block keeps the scoreboard ticking.", ball(DOT), False),
        ("The scoreboard keeps ticking.", ball(), True),
        ("The run rate climbs.", ball(DOT), False),
        ("The required rate climbs.", ball(DOT), True),
        ("Nash rotates the strike.", ball(), True),
        ("Nash rotates the strike.", ball(next="aus7"), False),
        ("Nash is unable to rotate strike.", ball(DOT), True),
        ("That takes the total to 20.", ball(), False),
        ("That takes the total to 143.", ball(), True),
        # where in the match
        ("The chase is alive.", ball(), True),
        ("The chase is alive.", ball(score=FIRST), False),
        ("Gill hits the target.", ball(DOT, score=FIRST), True),
        ("The fielders do not bother to chase.", ball("Gill to Nash, four, cut behind point", score=FIRST), True),
        ("India will need 144 to win.", ball(score=(143, 7, 120, None), inningsEnd=True, overEnd=True), True),
        ("What a way to end the innings!", ball(), False),
        ("That ends Nash's innings.", ball(**OUT), True),
        ("Victory for Australia!", ball(), False),
        ("Nash arrives with a flourish.", ball(), False),
        ("Nash arrives with a flourish.", ball(bat=(1, 1)), True),
        ("Over done, and Gill breathes out.", ball(), False),
        ("A strong spell from Gill.", ball(DOT), False),
        (
            "Australia win it!",
            ball(
                score=(196, 7, 114, 196),
                inningsEnd=True,
                result={"winner": "AUS", "text": "Australia won by 3 wickets"},
            ),
            True,
        ),
        (
            "India win it!",
            ball(
                score=(196, 7, 114, 196),
                inningsEnd=True,
                result={"winner": "AUS", "text": "Australia won by 3 wickets"},
            ),
            False,
        ),
        # wickets
        ("Nash is bowled, and Gill roars.", ball(DOT), False),
        ("Nash is bowled, and Gill roars.", ball(**OUT), False),
        ("Nash is caught, and Gill roars.", ball(**OUT), True),
        ("Gill strikes!", ball(DOT), False),
        ("Gill strikes!", ball(**OUT), True),
        ("Gill gets his man!", ball(**OUT | {"wicket": OUT["wicket"] | {"kind": "run out"}}), False),
        ("A mix-up, and Nash has to go.", ball(**OUT | {"wicket": OUT["wicket"] | {"kind": "run out"}}), True),
        (
            "Nash has to go.",
            ball(**OUT | {"wicket": OUT["wicket"] | {"kind": "run out", "player": "Ryan Mercer", "playerId": "aus8"}}),
            False,
        ),
        # the shot
        ("Lovely shot from Nash!", ball("Gill to Nash, four, edged past slip"), False),
        ("Lucky, and Nash will take it.", ball("Gill to Nash, four, edged past slip"), True),
        ("Nash nudges it to long-off.", ball("Gill to Nash, 1 run, driven to long-off"), False),
        ("A dot ball for Gill.", ball(), False),
        # sentences
        ("Nash still 20 from 13; 143/7.", ball(DOT), False),
        ("Single to square leg, Nash 20 from 13, over at nine.", ball(), False),
        ("Nash nudges one, 20 off 13, 9.13 an over", ball(), False),
        ("Nash's 20 from 13 keeps it moving.", ball(), False),
        ("It's 53 from 26 now, and Nash knows it.", ball(), True),
        ("The pressure builds up, with 20 from 13 for Nash.", ball(DOT), True),
        ("No luck for Nash here, still on 20 from 13.", ball(DOT), True),
        ("Nash is flying! 20 from 13.", ball(), True),
        ("One run, and Nash has earned it.", ball(), True),
        ("A quick one, and 53 are still needed from 26.", ball(), True),
    ],
)
def test_each_check_refuses_the_false_line_and_keeps_the_true_one(line, b, ok):
    assert (checks.fault(line, b) == "") is ok, checks.fault(line, b) or "nothing found"


BEATEN, PUSHED, SINGLE = (
    "Gill to Nash, no run, beaten outside off stump",
    "Gill to Nash, no run, pushed to mid-off",
    "Gill to Nash, 1 run, driven to long-off",
)


@pytest.mark.parametrize(
    "what,line,ok",
    [
        (BEATEN, "Gill beats the edge, and Nash has no idea.", True),
        (BEATEN, "Gill beats him with that one, just past the edge.", True),
        (BEATEN, "Nash gets an edge, and it runs away.", False),
        (PUSHED, "Sturdy defence from Nash as he pushes it to mid-off.", True),
        (PUSHED, "Nash plays a lovely drive there.", False),
        (SINGLE, "Nash drives it to long-off to take a single from Gill.", True),
        (SINGLE, "A single from Gill, and the crease changes hands.", False),
        ("Gill to Nash, out! Nash b Gill, 20 (13)", "Gone! Gill takes the wicket, and the door is wide open.", True),
        (PUSHED, "Nash is stuck on 20 after that.", True),
        (PUSHED, "Nash remains stuck on 7 after that.", False),  # 7 is how many wickets are down
        (SINGLE, "Australia are chasing 53 more from 26 balls.", True),
        (SINGLE, "One run, with Australia chasing 53.", False),
        (PUSHED, "Mid-off gathers, and Australia stay at 143/7.", True),
        (PUSHED, "Mid-off gathers it as Australia reach 143/7.", False),
        (SINGLE, "Nash drives it away, and Australia reach 143/7.", True),
        (PUSHED, "Nash continues to toil while who remains on 20.", False),
        (SINGLE, "Gill drifts, and that is a wide.", False),
    ],
)
def test_true_lines_that_the_live_site_refused(what, line, ok):
    """Refusing a good line costs a fan a line. These were in the log of 23 December, beside false ones that look alike."""
    b = (
        ball(what)
        if "out!" not in what
        else ball(
            what,
            wicket={
                "player": "Cooper Nash",
                "kind": "bowled",
                "how": "b Gill",
                "runs": 20,
                "balls": 13,
                "fielder": None,
            },
        )
    )
    assert (checks.fault(line, b) == "") is ok, checks.fault(line, b) or "nothing found"


def test_odd_hyphens_and_quotes_hide_nothing():
    """The bowler's "no\u2011run" went past every check, because it was not written with an ordinary hyphen."""
    assert checks.plain("Gill\u2019s no\u2011run \u2013 20\u202ffrom 13") == "Gill's no-run - 20 from 13"
    assert checks.fault("Gill\u2019s single to third man bumps his score to 20.", ball()) and checks.fault(
        "Nash, 20\u202ffrom\u202f13, moves on.", ball()
    )


@pytest.mark.parametrize(
    "what,line,bland",
    [
        # what the fan has just read, and the score
        ("no run, defended to cover", "Nash defends it to cover.", True),
        ("1 run, dabbed to third man", "Nash dabs it away to third man to keep moving.", True),
        ("1 run, dabbed to third man", "Nash dabs it to third man to keep the scoreboard ticking.", True),
        ("2 runs, clipped through midwicket", "Nash clips it well through midwicket for two.", True),
        ("four, driven through the covers", "Beautifully driven through the covers by Nash for four.", True),
        ("no run, pushed to mid-off", "No run here.", True),
        ("1 run, driven to long-off", "A quick single for Australia.", True),
        ("1 run, driven to long-off", "Australia are moving nicely now.", True),
        ("1 run, driven to long-off", "Nash drives it to the deep.", True),
        ("1 run, tucked to fine leg", "Nash works it away nicely.", True),
        ("1 run, tucked to fine leg", "Rotating the strike with ease.", True),
        ("2 runs, placed past cover", "Great placement to find the gap.", True),
        # eight times in 123 lines on 25 December
        ("1 run, tucked to fine leg", "Sensible batting keeps the scoreboard moving along nicely.", True),
        ("1 run, nudged to square leg", "Neat placement ensures the scorecard keeps ticking along quietly.", True),
        ("1 run, dabbed to third man", "Patience pays, and it keeps the total ticking over.", True),
        ("1 run, nudged to square leg", "Nash keeps his composure and ticks the total along nicely.", True),
        ("1 run, tucked to fine leg", "Nash keeps the tally moving with that subtle tickle.", True),
        ("1 run, dabbed to third man", "That was a neat little poke to keep the scoreboard rolling.", True),
        ("1 run, tucked to fine leg", "Nash is making sure the scoreboard keeps dancing.", True),
        # something else
        ("four, cut behind point", "Cracking cut. Point never had a hope.", False),
        ("no run, cut straight to point", "Good shot, wrong address.", False),
        ("no run, defended to cover", "Nash refuses to panic, and Gill has to think again.", False),
        ("1 run, nudged to square leg", "Singles alone won't do it.", False),
        ("1 run, dabbed to third man", "Late and soft from Nash.", False),
        ("wide", "A gift from Gill, who owes one more ball.", False),
        ("six, launched over long-on", "Straight into orbit from Nash.", False),
        ("no run, cut straight to point", "Nash is stuck in the mud there.", False),
        ("1 run, tucked to fine leg", "Nash is making himself at home.", False),
    ],
)
def test_a_line_has_to_say_more_than_the_ball_itself(what, line, bland):
    assert checks.bland(line, ball(f"Gill to Nash, {what}")) is bland


@pytest.mark.parametrize(
    "line,copied",
    [
        ("Cracking cut. Point never had a hope.", True),
        ("A cracking cut! Point never had any hope.", True),
        ("Cut with real venom, and Gill can only shake his head.", False),
        ("Point never even moved.", False),
    ],
)
def test_our_own_words_are_known_again(line, copied):
    models = ["Cracking cut. Point never had a hope.", "Room to cut, and Nash does not need asking twice."]
    assert checks.copied(line, models) is copied


# ---- what the model is told -------------------------------------------------------
def test_the_model_is_told_who_bowled_and_who_batted_and_hardly_ever_a_figure():
    st, rng, with_figure, n = MatchState(FIXTURES[0], 3), random.Random(8), 0, 0
    while not st.finished:
        st, b = st.play(next_delivery(st, rng), at=0)
        for turn in range(3):
            t = commentary.told(b, ["x", "y"], turn)
            fact = t.get("fact", "")
            assert (
                t["batter"] == b["batter"].split()[-1]
                and t["bowler"] == b["bowler"].split()[-1]
                and " to " + t["batter"] not in t["what"]
                and t["what"]
                and t["like"] == ["x", "y"]
            )
            assert set(re.findall(r"\d+", fact)) <= set(
                re.findall(r"\d+", " ".join(map(str, checks.ball_facts(b).values())))
            ), "a number it is told is a number it may use"
            assert "need" not in fact or b["innings"] == 2 or b["inningsEnd"]
            assert fact or not (b["isWicket"] or b["result"] or b["inningsEnd"]), "a turning point"
            with_figure, n = with_figure + bool(fact), n + 1
    assert with_figure / n < 0.35, "a model that always hears the score reads it out"


def test_a_ball_that_got_no_good_line_comes_back_with_something_else():
    over = ball(score=(100, 3, 70, 196), overEnd=True) | {"seq": 40}
    assert len({json.dumps(commentary.told(over, [], turn)) for turn in range(4)}) >= 2


# ---- where the ball went, for everything the simulator can say -----------------------------
WHERE = {
    "fine leg": "fine leg", "square leg": "square leg", "midwicket": "midwicket", "cow corner": "cow corner", "long-on": "long-on", "long-off": "long-off",
    "mid-off": "mid-off", "third man": "third man", "the covers": "cover", "backward point": "point",
}  # fmt: skip


@pytest.mark.parametrize("said,there", WHERE.items())
def test_a_line_may_only_name_the_part_of_the_field_the_ball_went_to(said, there):
    seen = set()
    for runs, shots in SHOTS.items():
        for verb, place in shots:
            what = "no run" if not runs else {1: "1 run", 4: "four", 6: "six"}.get(runs, f"{runs} runs")
            b = ball(f"Gill to Nash, {what}, {verb} {place}")
            wrong = checks.places(f"Nash finds that ball at {said}.", b)
            near = (
                there in place
                or {there, place.split()[-1]} == {"cow corner", "midwicket"}
                or "corner" in place
                and there == "midwicket"
            )
            assert bool(wrong) is not near, f"{said}: {verb} {place}: {wrong or 'passes'}"
            seen.add(near)
    assert seen == {True, False}
    for elsewhere in ("Gill to Nash, wide", "Gill to Nash, 1 bye", "Gill to Nash, out! Nash b Gill, 20 (13)"):
        assert checks.places(f"Gill sends that one to {said}.", ball(elsewhere)), "nobody said where that went"


# ---- the same words again and again ----------------------------------------------------------
def test_a_turn_of_speech_is_known_again_and_facts_are_not_one():
    b, c = ball(), ball("Gill to Nash, four, cut behind point", bat=(24, 14))
    first = checks.phrases("Nash finds the gap and keeps the scoreboard moving.", b)
    assert first >= {"find the gap", "keep the scor", "the scor movi"}
    assert first & checks.phrases("Will Nash find the gap?", c), "find and finds are the same word"
    assert checks.wording("Nash finds the gap! 9 off the over, and Gill needs a plan.", b) == [
        "finds the gap",
        "off the over",
        "needs a plan",
    ]
    for facts in (
        "Australia need 53 from 26.",
        "Nash to square leg.",
        "9 runs in the over so far.",
        "Gill to Nash for a single.",
    ):
        assert not checks.phrases(facts, b), facts


# ---- the headline of an innings --------------------------------------------------------
def last(first, second=None, *, balls=120):
    """The last ball of an innings: India make `first` = (runs, wickets), and then Australia `second`."""
    if second is None:
        return whole(
            {
                "text": "Gill to Nash, 1 run, nudged to square leg",
                "over": 20,
                "ball": 6,
                "innings": 1,
                "battingTeam": "IND",
                "bowlingTeam": "AUS",
                "batterId": "ind1",
                "nonStrikerId": "ind2",
                "bowlerId": "aus9",
                "bat": [9, 9],
                "next": "ind1",
                "score": [*first, 120, None],
                "inningsEnd": True,
            }
        )
    target = first[0] + 1
    won = second[0] >= target
    winner = "AUS" if won else None if second[0] == first[0] else "IND"
    text = (
        "Match tied"
        if not winner
        else f"Australia won by {10 - second[1]} wickets"
        if won
        else f"India won by {first[0] - second[0]} runs"
    )
    return ball(score=(*second, balls, target), inningsEnd=True, result={"winner": winner, "text": text})


HIGHLIGHTS = {
    "a": "India's top scorer is Arjun Rathore with 61 runs.",
    "b": "India's highest partnership is 90 runs between Arjun Rathore and Dev Malhotra.",
}
HALF, CLOSE, CLEAR, EASY, LOST, TIE = (
    last((190, 5)),
    last((190, 5), (191, 8), balls=119),
    last((190, 5), (191, 5), balls=108),
    last((150, 9), (151, 2), balls=90),
    last((197, 5), (171, 6)),
    last((190, 5), (190, 7)),
)


@pytest.mark.parametrize(
    "headline,b,ok",
    [
        # seen on the live site on 23 December 2026
        ("India steady chase ends with strong finish", HALF, False),
        ("India rally as Rathore leads strong chase", HALF, False),
        ("India edge close finish with strong partnership", HALF, False),
        ("India clinches narrow victory", LOST, False),
        ("India dominate with strong batting and key partnerships", HALF, True),
        ("Rathore and Malhotra lead India to a strong total", HALF, True),
        ("Australia clinch win with solid partnership", CLEAR, True),
        ("Australia clinch victory with strong batting display", CLOSE, True),
        # half way
        ("India win it", HALF, False),
        ("India set up a lively chase", HALF, True),
        ("Rathore leads the way for India", HALF, True),
        ("India post a massive total", last((160, 8)), False),
        ("India post a massive total", last((215, 3)), True),
        ("A modest total from India", last((215, 3)), False),
        ("A modest total from India", last((150, 9)), True),
        # the right winner
        ("India defend it in style", LOST, True),
        ("Australia storm home", LOST, False),
        ("Australia storm home", CLEAR, True),
        ("Australia fall short", CLEAR, False),
        ("Australia fall short", LOST, True),
        ("India crumble under pressure", LOST, False),
        ("India beat Australia with room to spare", LOST, True),
        ("Australia secure a dominant victory over India", LOST, False),
        ("Australia fall short against India", LOST, True),
        ("India fall short against Australia", LOST, False),
        ("A win to remember", LOST, True),
        ("India win", TIE, False),
        ("Nothing between India and Australia", TIE, True),
        # how close it was, and who chased
        ("Australia squeeze home in a thriller", CLOSE, True),
        ("Australia squeeze home in a thriller", CLEAR, False),
        ("Australia cruise home", EASY, True),
        ("Australia cruise home", CLOSE, False),
        ("Australia defend their total", CLEAR, False),
        ("Australia chase down the target", CLEAR, True),
        ("India chase down the target", LOST, False),
        # nothing from outside
        ("India win by 34", LOST, False),
        ("Kohli leads India home", LOST, False),
    ],
)
def test_a_headline_fits_the_match(headline, b, ok):
    assert (checks.headline_fault(headline, "India won by some runs over Australia", HIGHLIGHTS, b) == "") is ok, (
        checks.headline_fault(headline, "India won by some runs over Australia", HIGHLIGHTS, b)
    )


@pytest.mark.parametrize(
    "b,parts",
    [
        (HALF, ["First innings", "India batted first: 190/5", "Australia have not batted yet", "191 to win"]),
        (CLOSE, ["Australia chased 191 and won with 1 ball and 2 wickets left", "a close finish"]),
        (EASY, ["won with 30 balls and 8 wickets left", "an easy win"]),
        (CLEAR, ["won with 12 balls and 5 wickets left", "neither close nor easy"]),
        (
            LOST,
            [
                "Australia were chasing 198 and fell 26 runs short, so India defended their total and won",
                "neither close nor easy",
            ],
        ),
        (TIE, ["level: a tie"]),
    ],
)
def test_the_story_says_who_batted_first_and_how_close_it_was(b, parts):
    assert all(p in commentary.story(b) for p in parts), commentary.story(b)
