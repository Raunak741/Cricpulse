"""Every figure of "Ask the match", counted a second time from nothing but the list of balls.

The AI cannot make up a number, because it only chooses among these sentences. So the sentences have to be right: all of
them, after every ball. The server counts them from its running scorecard, this file from the balls, in another way.
Written after 28 small mistakes had been planted in `facts.py` one by one, and 13 of them had gone unnoticed.
"""

import random
import re
from collections import Counter
from itertools import pairwise

import pytest

from app.cricket.engine import MatchState
from app.cricket.simulator import next_delivery
from app.cricket.squads import FIXTURES, TEAMS
from app.services import facts

EVERY = 3  # balls between two counts, and another first ball for every match


def rate(runs, balls):
    return round(runs * 6 / balls, 2)


def overs(balls):
    return f"{balls // 6}.{balls % 6}"


def many(n, one, more=None):
    return f"{n} {one if n == 1 else more or one + 's'}"


def left(balls):
    return f"{many(balls, 'ball')} {'is' if balls == 1 else 'are'} left"


def overs_to_go(balls):
    if balls < 12:
        return left(balls)
    return f"{overs(balls).removesuffix('.0')} overs ({balls} balls) are left"


def last(balls):
    return "the last ball" if balls == 1 else f"the last {balls} balls"


def fall(w):
    return f"{w['player']}, {w['how']}, at {w['at']['score']['runs']}/1 in over {w['at']['label']}"


class Side:
    """One innings, from its balls."""

    def __init__(self, balls):
        self.balls, self.last = balls, balls[-1]
        self.name, self.other = TEAMS[self.last["battingTeam"]].name, TEAMS[self.last["bowlingTeam"]].name
        self.bat, self.bowl = self.last["battingTeam"], self.last["bowlingTeam"]
        self.over = {}
        for b in balls:
            self.over.setdefault(b["over"], []).append(b)
        self.full = {n: o for n, o in self.over.items() if sum(b["isLegal"] for b in o) == 6}
        self.runs, self.legal = sum(b["runs"] for b in balls), sum(b["isLegal"] for b in balls)
        self.falls = [b["wicket"] | {"at": b} for b in balls if b["isWicket"]]

    def batters(self):
        """name -> (runs, balls faced)"""
        out = {}
        for b in self.balls:
            runs, faced = out.get(b["batter"], (0, 0))
            out[b["batter"]] = runs + b["batRuns"], faced + (b["extraType"] != "wide")
        return out

    def bowlers(self):
        """name -> (runs conceded, legal balls, wickets, dots, maidens)"""
        out = {}
        for b in self.balls:
            cost = b["batRuns"] + (b["extras"] if b["extraType"] in ("wide", "noball") else 0)
            runs, legal, wickets, dots, _ = out.get(b["bowler"], (0, 0, 0, 0, 0))
            own = b["isWicket"] and b["wicket"]["kind"] != "run out"
            out[b["bowler"]] = runs + cost, legal + b["isLegal"], wickets + own, dots + (cost == 0), 0
        for o in self.full.values():
            if all(b["batRuns"] == 0 and b["extraType"] not in ("wide", "noball") for b in o):
                out[o[0]["bowler"]] = (*out[o[0]["bowler"]][:4], out[o[0]["bowler"]][4] + 1)
        return out


def matches(seeds):
    """Match states to look at, and the innings so far as this file sees them."""
    for seed in seeds:
        st, rng = MatchState(FIXTURES[seed % 2], seed + 1), random.Random(100 + seed)
        while not st.finished:
            st, b = st.play(next_delivery(st, rng), at=len(st.balls) * 2500)
            if (len(st.balls) + seed) % EVERY == 0 or b["inningsEnd"]:
                yield st, [Side([x for x in st.balls if x["innings"] == n]) for n in range(1, b["innings"] + 1)]


@pytest.mark.parametrize("seed", range(6))
def test_the_innings(seed):
    for st, sides in matches([seed]):
        f = facts.build(st)
        for s in sides:
            early = [b for b in s.balls if b["over"] <= 6]
            lost = sum(b["isWicket"] for b in early)
            now = s is sides[-1] and len(s.over) <= 6
            n = min(6, len(s.over))
            assert f[f"powerplay:{s.bat}"] == (
                f"{s.name} {'are' if now else 'were'} {sum(b['runs'] for b in early)}/{lost} in the powerplay ({many(n, 'over')})."
            )
            told = re.findall(r"(\d+)/(\d+) in the (powerplay|middle|death)", f[f"phases:{s.bat}"])
            want = []
            for name, a, z in (("powerplay", 1, 6), ("middle", 7, 15), ("death", 16, 20)):
                if part := [b for b in s.balls if a <= b["over"] <= z]:
                    want.append((str(sum(b["runs"] for b in part)), str(sum(b["isWicket"] for b in part)), name))
            assert told == want
            cost = {n: sum(b["runs"] for b in o) for n, o in s.over.items()}
            top = max(cost.values())
            said = re.fullmatch(
                r".* most productive over was over (\d+), (\d+) runs? off (.*)\.", f[f"biggest_over:{s.bat}"]
            )
            assert cost[int(said[1])] == int(said[2]) == top and s.over[int(said[1])][0]["bowler"] == said[3]
            low = f[f"cheapest_over:{s.bat}"]
            if s.full:
                said = re.fullmatch(r".* innings was over (\d+), (\d+) runs? off (.*)\.", low)
                assert int(said[1]) in s.full, f"over {said[1]} was never finished"
                assert int(said[2]) == cost[int(said[1])] == min(cost[n] for n in s.full)
                assert s.over[int(said[1])][0]["bowler"] == said[3]
            else:
                assert "Not one over" in low
            extra = Counter()
            for b in s.balls:
                extra[b["extraType"]] += b["extras"]
            given = (
                f"{many(sum(extra.values()), 'extra')}: {many(extra['wide'], 'wide')}, "
                f"{many(extra['noball'], 'no-ball')}, {many(extra['bye'], 'bye')} and {many(extra['legbye'], 'leg bye')}."
            )
            assert f[f"extras:{s.bat}"] == f"{s.name}'s total includes {given}"
            assert f[f"gave:{s.bowl}"] == f"{s.other}'s bowlers have given away {given}"
            falls = [
                f"{w['at']['score']['runs']}/{i} ({w['player']} {w['how']}, {w['at']['label']})"
                for i, w in enumerate(s.falls, 1)
            ]
            lost = f"{s.name} have lost {many(len(falls), 'wicket')}{': ' * bool(falls)}{', '.join(falls)}."
            assert f[f"wickets:{s.bat}"] == lost
            assert f[f"first_wicket:{s.bat}"] == (
                f"{s.name}'s first wicket was {fall(s.falls[0])}." if falls else f"{s.name} have not lost a wicket yet."
            )
            got = {}
            for b in s.balls:
                for mark in range(50, 301, 50):
                    if sum(x["runs"] for x in s.balls if x["seq"] <= b["seq"]) >= mark:
                        got.setdefault(mark, sum(x["isLegal"] for x in s.balls if x["seq"] <= b["seq"]))
            told = re.findall(r"(\d+) after (\d+\.\d) overs \((\d+) balls\)", f[f"marks:{s.bat}"])
            assert {int(m): (o, int(n)) for m, o, n in told} == {m: (overs(n), n) for m, n in got.items()}
            how = Counter(w["kind"] for w in s.falls)
            assert dict(
                (kind, int(n)) for n, kind in re.findall(r"(\d+) ([a-z ]+?)(?=,|\.)", f[f"ways_out:{s.bat}"])
            ) == dict(how)
            ends = [w["at"]["seq"] for w in s.falls]
            pairs = [[b for b in s.balls if sum(e < b["seq"] for e in ends) == n] for n in range(len(ends) + 1)]
            runs = [sum(b["runs"] for b in p) for p in pairs]
            assert f" put on {many(runs[0], 'run')} from " in f[f"opening_stand:{s.bat}"]
            best = f[f"best_partnership:{s.bat}"]
            assert f" highest partnership is {many(max(runs), 'run')} between " in best or not max(runs)
            fell = {n: sum(b["isWicket"] for b in s.balls if b["over"] == n) for n in {b["over"] for b in s.balls}}
            told = f[f"wicket_over:{s.bat}"]
            if max(fell.values()) < 2:
                assert told.startswith("No over ")
            else:
                assert {int(n) for n in re.findall(r"over (\d+)", told)} == {
                    n for n, w in fell.items() if w == max(fell.values())
                }
                assert f" {max(fell.values())} wickets" in told
            recent = [s.full[n] for n in sorted(s.full)[-5:]]
            if s is sides[-1] and recent:
                scored, lost = (sum(b[k] for o in recent for b in o) for k in ("runs", "isWicket"))
                assert f["last_5_overs"].endswith(
                    f" {s.name} scored {many(scored, 'run')} and lost {many(lost, 'wicket')}."
                )
                for n in (1, 2, 3, 7, 25):
                    part = [s.full[k] for k in sorted(s.full)[-n:]]
                    scored, lost = (sum(b[k] for o in part for b in o) for k in ("runs", "isWicket"))
                    told = facts.last_overs(st, n)["last_overs"]
                    assert told.endswith(f" {s.name} scored {many(scored, 'run')} and lost {many(lost, 'wicket')}.")


@pytest.mark.parametrize("seed", range(6))
def test_the_players(seed):
    for st, sides in matches([seed]):
        f = facts.build(st)
        bat = {k: v for s in sides for k, v in s.batters().items()}
        bowl = {k: v for s in sides for k, v in s.bowlers().items()}
        ids = {p.name: p.id for c in (st.fixture.home, st.fixture.away) for p in TEAMS[c].players}
        for name, (runs, faced) in bat.items():
            if faced:
                line = f[f"bat:{ids[name]}"]
                assert line.startswith(f"{name} has {many(runs, 'run')} from {many(faced, 'ball')} for "), line
                fours, sixes = (sum(b[k] for b in st.balls if b["batter"] == name) for k in ("isFour", "isSix"))
                state = next(
                    (
                        f"out ({w['how']}) at {w['at']['score']['runs']}/{n} in over {w['at']['label']}"
                        for s in sides
                        for n, w in enumerate(s.falls, 1)
                        if w["player"] == name
                    ),
                    "not out",
                )
                assert line.endswith(
                    f", {state}, with {many(fours, 'four')} and {many(sixes, 'six', 'sixes')}. "
                    f"Strike rate {round(runs * 100 / faced, 1)}."
                )
        for name, (runs, legal, wickets, dots, _) in bowl.items():
            line = f[f"bowl:{ids[name]}"]
            assert line.startswith(
                f"{name} has {many(wickets, 'wicket')} for {many(runs, 'run')} in {overs(legal)} overs"
            )
            assert (
                line.endswith(f"with {many(dots, 'dot ball')}.")
                and f"economy {rate(runs, legal) if legal else 0.0}" in line
            )
            assert f[f"quota:{ids[name]}"] == (
                f"{name} has bowled {overs(legal)} of the 4 overs a bowler may bowl, so {left(24 - legal) if legal < 24 else 'none are left'}."
            )

        for s in sides:
            best = max(s.batters().values(), key=lambda x: (x[0], -x[1]))
            line = f[f"top_scorer:{s.bat}"]
            assert (
                line.endswith(f" with {many(best[0], 'run')} from {many(best[1], 'ball')}.")
                if best[0]
                else line == f"Nobody has scored a run for {s.name} yet."
            )
            best = max(s.bowlers().values(), key=lambda x: (x[2], -x[0]))
            line = f[f"top_bowler:{s.bowl}"]
            assert line.startswith(f"{s.other}'s best bowler is ") and f" with {best[2]}/{best[0]} in " in line
        if len(sides) == 1:
            s = sides[0]
            assert f[f"top_scorer:{s.bowl}"] == f"{s.other} have not batted yet in this match."
            assert f[f"top_bowler:{s.bat}"] == f"{s.name} have not bowled yet in this match."
        most = max(runs for runs, _ in bat.values())
        assert f"is the top scorer with {many(most, 'run')} from " in f["top_scorer"] or not most
        wickets, cost = max((x[2], -x[0]) for x in bowl.values())
        assert f"has the best figures: {wickets}/{-cost} in " in f["top_bowler"] or not wickets

        for fact, key in (("most_sixes", "isSix"), ("most_fours", "isFour")):
            if hits := Counter(b["batter"] for b in st.balls if b[key]):
                said = re.fullmatch(r"(.*) of .* has hit the most (?:sixes|fours): (\d+)\.", f[fact])
                assert hits[said[1]] == int(said[2]) == max(hits.values())
            else:
                assert f[fact].startswith("Nobody has hit a ")
        said = re.fullmatch(r"(.*) of .* has faced the most balls: (\d+), for (\d+) runs?\.", f["most_balls"])
        assert bat[said[1]] == (int(said[3]), int(said[2])) and int(said[2]) == max(n for _, n in bat.values())
        if any(x[3] for x in bowl.values()):
            said = re.fullmatch(r"(.*) of .* has bowled the most dot balls: (\d+)\.", f["most_dots"])
            assert bowl[said[1]][3] == int(said[2]) == max(x[3] for x in bowl.values())
        quick = {k: round(r * 100 / n, 1) for k, (r, n) in bat.items() if n >= 10}
        if quick:
            said = re.fullmatch(r"(.*?) of .*: strike rate ([\d.]+), (\d+) from (\d+)\.", f["best_strike_rate"])
            assert quick[said[1]] == float(said[2]) == max(quick.values()) and bat[said[1]] == (
                int(said[3]),
                int(said[4]),
            )
        else:
            assert "Nobody has faced 10 balls" in f["best_strike_rate"]
        cost = {k: rate(x[0], x[1]) for k, x in bowl.items() if x[1] >= 6}
        for fact, best in (("best_economy", min), ("most_expensive_bowler", max)):
            if cost:
                said = re.fullmatch(r"(.*) of .* bowler, at ([\d.]+) an over.*\.", f[fact])
                assert cost[said[1]] == float(said[2]) == best(cost.values())
            else:
                assert "Nobody has bowled a full over" in f[fact]


@pytest.mark.parametrize("seed", range(6))
def test_the_rare_things(seed):
    for st, sides in matches([seed]):
        f, now = facts.build(st), sides[-1]
        out = [w for s in sides for w in s.falls]
        ducks = [w["player"] for w in out if sum(b["batRuns"] for b in st.balls if b["batter"] == w["player"]) == 0]
        assert sorted(ducks) == sorted(
            re.sub(r"^Out without scoring: |\.$", "", f["ducks"]).split(", ") if ducks else []
        )
        assert ducks or "Nobody has been out for a duck" in f["ducks"]
        caught = Counter(w["fielder"] for w in out if w["kind"] == "caught")
        told = dict((n, int(c)) for n, c in re.findall(r"([A-Z][\w ]+?) \((\d+)\)", f["catches"]))
        assert all(caught[n] == c for n, c in told.items()) and len(told) == min(3, len(caught))
        assert sorted(told.values(), reverse=True) == sorted(caught.values(), reverse=True)[:3]
        quiet = {k: x[4] for s in sides for k, x in s.bowlers().items() if x[4]}
        assert dict((n, int(c)) for n, c in re.findall(r"([A-Z][\w ]+?) \((\d+)\)", f["maidens"])) == quiet

        fifty, runs, faced = {}, Counter(), Counter()
        for b in st.balls:
            runs[b["batter"]] += b["batRuns"]
            faced[b["batter"]] += b["extraType"] != "wide"
            if runs[b["batter"]] >= 50:
                fifty.setdefault(b["batter"], faced[b["batter"]])
        told = re.findall(r"([A-Z][a-z]+ [A-Z][a-z]+) (\d+) from (\d+) \(fifty in (\d+) balls?\)", f["fifties"])
        assert {n: (int(r), int(b), int(at)) for n, r, b, at in told} == {
            n: (runs[n], faced[n], at) for n, at in fifty.items()
        }
        assert ("Nobody has made a hundred" in f["fifties"]) is (bool(fifty) and max(runs.values()) < 100)
        near = [
            (mark - runs[n], n, word)
            for n in ([] if now.last["inningsEnd"] else [now.last["batter"], now.last["nonStriker"]])
            for mark, word in ((50, "fifty"), (100, "hundred"))
            if 0 < mark - runs[n] <= 15 and n not in [w["player"] for w in out]
        ]
        said = re.search(r"([A-Z][a-z]+ [A-Z][a-z]+) needs (\d+) runs? more for a (\w+)\.", f["fifties"])
        if said:
            assert (int(said[2]), said[1], said[3]) in near and int(said[2]) == min(near)[0]
        else:
            assert not near


@pytest.mark.parametrize("seed", range(6))
def test_what_happened_lately(seed):
    for st, sides in matches([seed]):
        f, s = facts.build(st), sides[-1]
        recent = s.balls[-12:]
        assert f["last_12_balls"] == (
            f"{last(len(recent)).capitalize()} brought {many(sum(b['runs'] for b in recent), 'run')} "
            f"and {many(sum(b['isWicket'] for b in recent), 'wicket')}."
        ), "the innings before is another story"
        if s.full:
            n = max(s.full)
            assert f["last_over"].startswith(
                f"The last completed over, over {n}, bowled by {s.full[n][0]['bowler']}, went for "
            )
            assert f" went for {many(sum(b['runs'] for b in s.full[n]), 'run')}: " in f["last_over"]
            above = sum(b["runs"] for b in s.full[n]) - rate(s.runs, s.legal)
            verdict = f"a good one for {s.name if above > 0 else s.other}" if abs(above) >= 2 else "an ordinary one"
            assert f" That makes it {verdict}: {s.name} score at {rate(s.runs, s.legal)} an over." in f["last_over"]
        else:
            assert "is still being bowled" in f["last_over"]
        hits = {
            kind: next((b for b in reversed(s.balls) if b[k]), None)
            for kind, k in (("four", "isFour"), ("six", "isSix"))
        }
        found = [(b["seq"], kind, b) for kind, b in hits.items() if b]
        if found:
            _, kind, b = max(found)
            assert f["last_boundary"].startswith(
                f"The last boundary was a {kind} by {b['batter']} off {b['bowler']} at {b['label']}."
            )
            rest, b = next((k, b) for k, b in hits.items() if k != kind)
            end = (
                f"The last {rest} was by {b['batter']} off {b['bowler']} at {b['label']}."
                if b
                else f"have not hit a {rest} yet."
            )
            assert f["last_boundary"].endswith(end)
        else:
            assert f["last_boundary"] == f"{s.name} have not hit a boundary yet."
        if s.falls:
            w = s.falls[-1]
            assert (
                f"{w['player']}, {w['how']}, at {w['at']['score']['runs']}/{len(s.falls)} in over {w['at']['label']}."
                in f["last_wicket"]
            )
        chance = [b["win"][s.bat] for b in st.balls][-13:]  # that belongs to the match, and goes on through the break
        moves = [b["win"][s.bat] - a["win"][s.bat] for a, b in pairwise(st.balls[-13:]) if a["innings"] == b["innings"]]
        if moves:
            told = [int(n) for n in re.findall(r"(\d+)%", f["win_shift"])]
            assert (told[0], told[-1]) == (chance[0], chance[-1]), f["win_shift"]
            assert f" over {last(len(chance) - 1)}." in f["win_shift"]
            most = max(moves, key=abs)
            if most:
                said = re.search(r"The biggest move was ([+−])(\d+) points", f["win_shift"])
                assert int(said[2]) == abs(most)
                assert (1 if said[1] == "+" else -1) * int(said[2]) in moves


@pytest.mark.parametrize("seed", range(6))
def test_where_the_match_stands(seed):
    for st, sides in matches([seed]):
        f, s, first = facts.build(st), sides[-1], sides[0]
        over = s.last["inningsEnd"]
        to_come = 0 if s.last["result"] else (0 if over else 120 - s.legal) + (120 if s is first else 0)
        assert f["time_left"].startswith(f"At most {left(to_come)} in this match." if to_come else "This match is over")
        pace = 2.5 if len(st.balls) > 1 else st.fixture.interval  # one ball has no pace yet
        minutes = many(max(1, round(to_come * pace / 60)), "minute")
        assert not to_come or f"At one every {pace:g} seconds that is about {minutes}, and" in f["time_left"]
        assert (
            f["overs_left"].startswith(f"{overs_to_go(120 - s.legal)} in {s.name}'s innings, with ")
            and f"{many(10 - len(s.falls), 'wicket')} in hand" in f["overs_left"]
        )
        assert f"({many(s.runs, 'run')} from {overs(s.legal)} overs)" in f["run_rate"]
        if s is not first:
            whole = f"{first.runs}/{len(first.falls)} in {overs(first.legal)} overs"
            assert f["first_innings"] == (
                f"First innings: {first.name} {whole}, {rate(first.runs, first.legal)} an over."
            )
            level = round((first.runs + 1) * s.legal / 120)
            assert f["par"].endswith(f" {s.name} would be on {level} by now. They have {s.runs}.")
            if not over:
                asked = rate(first.runs + 1 - s.runs, 120 - s.legal)
                assert f["why"].endswith(
                    f" {s.name} need {asked} an over and have scored at {rate(s.runs, s.legal)}, with {many(10 - len(s.falls), 'wicket')} in hand."
                )
            then = [b for b in first.balls if b["score"]["balls"] <= s.legal]
            if then:
                assert f["comparison"] == (
                    f"At this stage {first.name} were {sum(b['runs'] for b in then)}/{sum(b['isWicket'] for b in then)}; "
                    f"{s.name} are {s.runs}/{len(s.falls)}."
                )
            if not over:
                need = first.runs + 1 - s.runs
                assert f["chase"].startswith(
                    f"{s.name} need {many(need, 'run')} from {many(120 - s.legal, 'ball')}, chasing {first.runs + 1}."
                )
        if not over:
            since = [b for b in s.balls if not s.falls or b["seq"] > s.falls[-1]["at"]["seq"]]
            assert re.search(r" is (\d+) runs? from", f["partnership"])[1] == str(sum(b["runs"] for b in since))


def test_a_players_catches():
    seen = set()
    for st, _ in matches(range(4)):
        for c in (st.fixture.home, st.fixture.away):
            for p in TEAMS[c].players:
                n = sum(
                    b["isWicket"] and b["wicket"]["kind"] == "caught" and b["wicket"]["fielder"] == p.name
                    for b in st.balls
                )
                said = facts.held(st, p.id)[f"held:{p.id}"]
                assert said == f"{p.name} has taken {many(n, 'catch', 'catches') if n else 'no catch'} in this match."
                seen.add(min(n, 2))
    assert seen == {0, 1, 2}


@pytest.mark.parametrize("seed", range(6))
def test_one_player_against_another(seed):
    for st, sides in matches([seed]):
        f, s = facts.build(st), sides[-1]
        if s.last["inningsEnd"]:
            assert f["matchup"] == f"Nobody is at the crease: {s.name}'s innings is over."
            continue
        a = next(p.name for p in TEAMS[s.bat].players if p.id == s.last["next"]["strikerId"])
        rival = re.match(rf"{a} has (?:not faced|faced \d+ balls? from) (.*?) (?:for|yet) ", f["matchup"])[1]
        met = [b for b in s.balls if (b["batter"], b["bowler"]) == (a, rival) and b["extraType"] != "wide"]
        runs, dots = sum(b["batRuns"] for b in met), sum(b["batRuns"] == 0 for b in met)
        hits = sum(b["isFour"] or b["isSix"] for b in met)
        assert rival in [p.name for p in TEAMS[s.bowl].players] and f["matchup"] == (
            f"{a} has faced {many(len(met), 'ball')} from {rival} for {many(runs, 'run')}, "
            f"with {many(dots, 'dot')} and {many(hits, 'boundary', 'boundaries')}."
            if met
            else f"{a} has not faced {rival} yet in this innings."
        )
        wickets = sum(b["isWicket"] and b["wicket"]["kind"] != "run out" and b["wicket"]["player"] == a for b in met)
        assert facts.matchup(st)["wickets"] == wickets


def test_every_duel_of_whole_matches():
    for seed in range(4):
        *_, (st, _) = matches([seed])
        for a, b in {(b["batterId"], b["bowlerId"]) for b in st.balls}:
            all_ = [x for x in st.balls if (x["batterId"], x["bowlerId"]) == (a, b)]
            faced = [x for x in all_ if x["extraType"] != "wide"]
            out = any(x["isWicket"] and x["wicket"]["kind"] != "run out" and x["wicket"]["playerId"] == a for x in all_)
            said = facts.between(st, a, b)[f"duel:{a}:{b}"]
            assert said == facts.between(st, b, a)[f"duel:{a}:{b}"] and said == (
                f"{all_[0]['batter']} has faced {many(len(faced), 'ball')} from {all_[0]['bowler']} for "
                f"{many(sum(x['batRuns'] for x in faced), 'run')}, with {many(sum(x['isFour'] for x in faced), 'four')}, "
                f"{many(sum(x['isSix'] for x in faced), 'six', 'sixes')} and "
                f"{many(sum(x['batRuns'] == 0 for x in faced), 'dot ball')}, "
                f"and {'got out to that bowler' if out else 'has not got out to that bowler'}."
            )


@pytest.mark.parametrize("seed", range(6))
def test_the_win_chance(seed):
    for st, sides in matches([seed]):
        f, s, codes = facts.build(st), sides[-1], (st.fixture.home, st.fixture.away)
        win = st.balls[-1]["win"]
        assert sum(win.values()) == 100 and sorted(int(n) for n in re.findall(r"(\d+)%", f["win_chance"])) == sorted(
            win.values()
        )
        assert all(f"{TEAMS[c].name} {win[c]}%" in f["win_chance"] for c in codes)
        swings = [
            (b["win"][c] - a["win"][c], TEAMS[c].name, b["win"][c], b)
            for a, b in pairwise(st.balls)
            if a["innings"] == b["innings"]
            for c in codes
        ]
        if not swings:
            continue
        said = re.fullmatch(
            r"The biggest swing so far came at (\d+\.\d) in innings (\d): (.*?) went from (\d+)% to (\d+)%\. (.*)\.",
            f["turning_point"],
        )
        gain, after = int(said[5]) - int(said[4]), int(said[5])
        assert gain == max(x[0] for x in swings)
        assert any(
            (x, name, end, b["label"], b["innings"], b["text"])
            == (gain, said[3], after, said[1], int(said[2]), said[6])
            for x, name, end, b in swings
        )
        runs, wickets = s.runs, len(s.falls)
        top = max(r for r, _ in s.batters().values())
        assert re.search(rf" has {many(top, 'run')}, ", f["summary"])
        if s is sides[0]:
            verb, word = ("made", "in") if s.last["inningsEnd"] else ("are", "after")
            assert f["summary"].startswith(
                f"{s.name} {verb} {runs}/{wickets} {word} {overs(s.legal)} overs, batting first."
            )
        elif not s.last["inningsEnd"]:
            assert f["summary"].startswith(
                f"{s.name} need {many(sides[0].runs + 1 - runs, 'run')} from {many(120 - s.legal, 'ball')} with {many(10 - wickets, 'wicket')} in hand."
            )
        else:
            assert (
                f["summary"].startswith(f"{st.result['text']}: ") and f"{s.name} {runs}/{wickets} in " in f["summary"]
            )


def test_overs_that_have_not_come():
    for seed, n in ((0, 9), (1, 30), (2, 60)):
        st, sides = list(matches([seed]))[n]
        s = sides[-1]
        for over in range(-1, 24):
            come = not 1 <= over <= 20 or over in s.over
            text = f"Over {over} of {s.name}'s innings has not been bowled yet."
            assert facts.not_bowled(st, over, s.bat) == ({} if come else {f"over:{len(sides)}:{over}": text})
            if len(sides) == 1 and 1 <= over <= 20:
                assert facts.not_bowled(st, over, s.bowl) == {
                    f"over:2:{over}": f"{s.other} have not batted yet in this match."
                }


@pytest.mark.parametrize("seed", range(6))
def test_right_now(seed):
    for st, sides in matches([seed]):
        f, s = facts.build(st), sides[-1]
        last, over = s.last, s.over[s.last["over"]]
        assert (
            f["score"] == f"{s.name} are {s.runs}/{len(s.falls)} after {overs(s.legal)} overs in innings {len(sides)}."
        )
        assert f["last_ball"] == f"Last ball, {last['label']}: {last['text']}."
        assert f["this_over"] == (
            f"Over {last['over']} so far: {', '.join(b['symbol'] for b in over)} "
            f"({many(sum(b['runs'] for b in over), 'run')}), bowled by {last['bowler']}."
        )
        if not last["inningsEnd"]:
            name = {p.id: p.name for p in TEAMS[s.bat].players}
            a, b = (name[last["next"][k]] for k in ("strikerId", "nonStrikerId"))
            (runs, faced), (more, met) = (s.batters().get(x, (0, 0)) for x in (a, b))
            assert f["crease"] == f"At the crease: {a} {runs} ({faced}) on strike and {b} {more} ({met})."


def test_the_match_before():
    *_, (st, _) = matches([0])
    over = {"round": st.round - 1, "result": {"text": "India won by 4 runs"}, "innings": []}
    over["innings"] = [{"battingTeam": c, "runs": 150 - n, "wickets": 5 + n} for n, c in enumerate(("IND", "AUS"))]
    said = "Previous match: India won by 4 runs. India made 150/5 and Australia made 149/6."
    assert facts.build(st, over)["previous_match"] == said
    assert "previous_match" not in facts.build(st) and "previous_match" not in facts.build(
        st, over | {"round": st.round}
    )


@pytest.mark.parametrize("seed", range(6))
def test_the_whole_match(seed):
    """What is said to a fan who names no side: the highest, the dearest, the cheapest and the first of both innings."""
    for st, sides in matches([seed]):
        f = facts.build(st)
        stands = []
        for s in sides:
            ends = [w["at"]["seq"] for w in s.falls]
            stands += [
                sum(b["runs"] for b in s.balls if sum(e < b["seq"] for e in ends) == n) for n in range(len(ends) + 1)
            ]
        assert f" of the match is {many(max(stands), 'run')} between " in f["best_partnership"] or not max(stands)
        cost = {(s.name, n): sum(b["runs"] for b in o) for s in sides for n, o in s.over.items()}
        full = {(s.name, n): cost[s.name, n] for s in sides for n in s.full}
        for fact, word, those, best in (
            ("biggest_over", "most expensive", cost, max),
            ("cheapest_over", "cheapest", full, min),
        ):
            if not those:
                assert f[fact] == "Not one over of this match is finished yet."
                continue
            said = re.fullmatch(
                rf"The {word} over of the match was over (\d+) of (.*)'s innings, (\d+) runs? off .*\.", f[fact]
            )
            assert those[said[2], int(said[1])] == int(said[3]) == best(those.values())
        first = next((s for s in sides if s.falls), None)
        assert f["first_wicket"] == (
            f"The first wicket of the match was {fall(first.falls[0])}, when {first.name} were batting."
            if first
            else "No wicket has fallen in this match yet."
        )
        for kind, key in (("four", "isFour"), ("six", "isSix")):
            b = next((b for b in st.balls if b[key]), None)
            assert (
                f"The first {kind} of the match was hit by {b['batter']} off {b['bowler']} at {b['label']}."
                if b
                else f"Nobody has hit a {kind} in this match yet."
            ) in f["first_boundary"]
        assert f["toss"].endswith(f"{sides[0].name} bat first.") or f["toss"] == (
            f"{sides[0].name} won the toss and chose to bat first."
        )
