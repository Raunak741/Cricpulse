"""Turns the match into short, complete, true sentences.

These are the only things "Ask the match" can say. Names and numbers are joined here, by code, from
stored balls. `build` puts the sentences together from the parts below, each about one subject. The
word before a colon in an id is its kind, what follows says about whom: "bat:ind3", "over:2:14".
What only a question about two players needs is made when it is asked, by `between`.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from itertools import pairwise
from statistics import median
from typing import Any

from ..cricket.engine import (
    BALLS_PER_OVER,
    Ball,
    Batting,
    Bowling,
    Innings,
    MatchState,
    overs_text,
    plural,
    run_rate,
    strike_rate,
)
from ..cricket.forecast import MAX_BALLS, MAX_OVERS, PAR_SCORE, expected_runs
from ..cricket.squads import TEAMS

Facts = dict[str, str]
QUOTA = 24  # balls one bowler may bowl


def T(code: str) -> str:
    return TEAMS[code].name


def _left(balls: int) -> str:
    return f"{plural(balls, 'ball')} {'is' if balls == 1 else 'are'} left"


def _overs_left(balls: int) -> str:
    whole, rest = divmod(balls, BALLS_PER_OVER)
    return f"{overs_text(balls) if rest else whole} overs ({balls} balls) are left" if whole > 1 else _left(balls)


def _last(n: int, what: str = "ball") -> str:
    return f"the last {what}" if n == 1 else f"the last {plural(n, what)}"


# ---- figures that others use as well ------------------------------------------------
def win_swings(st: MatchState, team: str, last: int | None = None) -> list[tuple[int, Ball, int, int]]:
    """(change, ball, before, after) in `team`'s win chance, ball by ball, within an innings."""
    balls = st.balls if last is None else st.balls[-(last + 1) :]
    return [
        (b["win"][team] - a["win"][team], b, a["win"][team], b["win"][team])
        for a, b in pairwise(balls)
        if a["innings"] == b["innings"]
    ]


def turning_point(st: MatchState) -> dict[str, Any] | None:
    swings = win_swings(st, st.fixture.home)
    if not swings:
        return None
    change, ball, before, after = max(swings, key=lambda x: abs(x[0]))
    gainer = st.fixture.home if change > 0 else st.fixture.away
    lo, hi = (before, after) if change > 0 else (100 - before, 100 - after)
    return {
        "seq": ball["seq"],
        "label": ball["label"],
        "innings": ball["innings"],
        "team": gainer,
        "from": lo,
        "to": hi,
        "text": ball["text"],
    }


def matchup(st: MatchState) -> dict[str, Any] | None:
    """The batter on strike against the bowler with the ball."""
    if not st.balls or st.current.done:
        return None
    inn, last = st.current, st.balls[-1]
    batter, bowler = inn.crease[0].id, inn.bowler or last["bowlerId"]
    faced = [
        b
        for b in st.balls
        if b["innings"] == inn.number
        and b["batterId"] == batter
        and b["bowlerId"] == bowler
        and b["extraType"] != "wide"
    ]
    return {
        "batterId": batter,
        "batter": inn.bat[batter].name,
        "bowlerId": bowler,
        "bowler": inn.bowl[bowler].name,
        "balls": len(faced),
        "runs": sum(b["batRuns"] for b in faced),
        "dots": sum(b["batRuns"] == 0 for b in faced),
        "boundaries": sum(b["isFour"] or b["isSix"] for b in faced),
        "wickets": sum(
            b["isWicket"] and b["wicket"]["playerId"] == batter and b["wicket"]["kind"] != "run out" for b in faced
        ),
    }


def hat_tricks(st: MatchState) -> list[Ball]:
    """The third ball of every hat-trick: three wickets of a bowler's own with three deliveries running."""
    found, running = [], Counter[tuple[int, str]]()
    for b in st.balls:
        spell = b["innings"], b["bowlerId"]
        running[spell] = running[spell] + 1 if b["isWicket"] and b["wicket"]["kind"] != "run out" else 0
        if running[spell] == 3:
            found.append(b)
    return found


# ---- the match as a whole -----------------------------------------------------------
def _about(st: MatchState, previous: dict[str, Any] | None) -> Facts:
    fx = st.fixture
    f = {
        "teams": f"This is {T(fx.home)} against {T(fx.away)}, a simulated 20-over match at {fx.venue}.",
        "toss": f"{T(st.toss['winner'])} won the toss and chose to "
        + ("bat first." if st.toss["decision"] == "bat" else f"bowl, so {T(st.innings[0].batting)} bat first."),
    }
    if previous and previous["round"] != st.round:
        made = " and ".join(f"{T(i['battingTeam'])} made {i['runs']}/{i['wickets']}" for i in previous["innings"])
        f["previous_match"] = f"Previous match: {previous['result']['text']}. {made}."
    if st.balls:
        for c in (fx.home, fx.away):
            f[f"squad:{c}"] = f"{T(c)}: {', '.join(p.name for p in TEAMS[c].players)}."
    return f


def _score(st: MatchState) -> Facts:
    inn, sc = st.current, st.score()
    f = {
        "score": f"{T(inn.batting)} are {inn.runs}/{inn.wickets} after {overs_text(inn.balls)} overs in innings {inn.number}.",
        "run_rate": f"{T(inn.batting)} are scoring at {sc['runRate']} an over ({plural(inn.runs)} from {overs_text(inn.balls)} overs).",
        "overs_left": f"{_overs_left(inn.balls_left)} in {T(inn.batting)}'s innings, with {plural(10 - inn.wickets, 'wicket')} in hand.",
        "projected": f"With their wickets and balls left, {T(inn.batting)} are on course for about {_projected(inn)}. That is an estimate.",
    }
    left, pace = (
        0 if st.finished else (0 if inn.done else inn.balls_left) + (MAX_BALLS if inn.number == 1 else 0),
        _seconds_a_ball(st),
    )
    f["time_left"] = (
        f"At most {_left(left)} in this match. At one every {pace:g} seconds that is about {plural(max(1, round(left * pace / 60)), 'minute')}, and the next match starts right after."
        if left
        else "This match is over, and the next one starts in a moment."
    )
    if st.result:
        f["result"] = f"Result: {st.result['text']}."
    return f


def _seconds_a_ball(st: MatchState) -> float:
    """The pace of the last few balls: the admin can change it."""
    gaps = [(b["at"] - a["at"]) / 1000 for a, b in pairwise(st.balls[-10:])]
    return round(median(gaps), 1) if gaps and median(gaps) > 0.05 else st.fixture.interval


def _projected(inn: Innings) -> int:
    return round(inn.runs + expected_runs(inn.balls_left, inn.wickets, chasing=bool(inn.target)))


def _chase(st: MatchState) -> Facts:
    inn, sc, bat = st.current, st.score(), T(st.current.batting)
    if not inn.target:
        return {
            "chase": f"No target yet: this is the first innings. {bat} are on course for about {_projected(inn)}.",
            "par": f"The win model treats about {PAR_SCORE} as an even first-innings score here. {bat} are on course for about {_projected(inn)}.",
        }
    f = {
        "first_innings": f"First innings: {_innings_line(st.innings[0])}, {run_rate(st.innings[0].runs, st.innings[0].balls)} an over.",
        "par": f"To be level with an even-paced chase of {inn.target}, {bat} would be on {round(inn.target * inn.balls / MAX_BALLS)} by now. They have {inn.runs}.",
        "chase": f"{bat} were chasing {inn.target}."
        if inn.done
        else f"{bat} need {plural(sc['need'])} from {plural(inn.balls_left, 'ball')}, chasing {inn.target}. Required rate {sc['requiredRate']}, current rate {sc['runRate']}.",
    }
    if same_stage := [b for b in st.balls if b["innings"] == 1 and b["score"]["balls"] <= inn.balls]:
        then = same_stage[-1]["score"]
        f["comparison"] = (
            f"At this stage {T(st.innings[0].batting)} were {then['runs']}/{then['wickets']}; {bat} are {inn.runs}/{inn.wickets}."
        )
    return f


def _innings_line(i: Innings) -> str:
    return f"{T(i.batting)} {i.runs}/{i.wickets} in {overs_text(i.balls)} overs"


# ---- who is ahead, and why ------------------------------------------------------------
def _win(st: MatchState) -> Facts:
    inn, win = st.current, st.balls[-1]["win"]
    lead = max(win, key=win.get)
    other = next(c for c in win if c != lead)
    if win[lead] == win[other]:
        ahead = "Neither side is ahead: the win model gives both 50%."
    else:
        ahead = (
            f"{T(lead)} are {'just ' if win[lead] < 55 else ''}ahead in the win model, {win[lead]}% to {win[other]}%."
        )
    f = {
        "win_chance": f"The win model gives {T(lead)} {win[lead]}% and {T(other)} {win[other]}%. It is an estimate from runs, balls and wickets left.",
        "why": f"{st.result['text'] + '.' if st.result else ahead} {_reason(st)}",
        "win_shift": "The match has only just begun, so the win chance has not moved yet.",
    }
    f["turning_point"] = f["win_shift"]
    if recent := win_swings(st, inn.batting, 12):
        window = st.balls[-13:]  # the ball before the last twelve, and those
        start, end = window[0]["win"][inn.batting], window[-1]["win"][inn.batting]
        change, ball, *_ = max(recent, key=lambda x: abs(x[0]))
        move = "held at" if start == end else f"{'rose' if end > start else 'fell'} from {start}% to"
        f["win_shift"] = f"{T(inn.batting)}'s win chance {move} {end}% over {_last(len(window) - 1)}." + (
            f" The biggest move was {'+' if change > 0 else '−'}{abs(change)} points at {ball['label']}: {ball['text']}."
            if change
            else ""
        )
    if tp := turning_point(st):
        f["turning_point"] = (
            f"The biggest swing so far came at {tp['label']} in innings {tp['innings']}: {T(tp['team'])} went from {tp['from']}% to {tp['to']}%. {tp['text']}."
        )
    return f


def _reason(st: MatchState) -> str:
    """The figures behind the win chance, in words."""
    inn, sc, bat = st.current, st.score(), T(st.current.batting)
    if not inn.target:
        so_far = (
            f"{bat} made {inn.runs}/{inn.wickets}"
            if inn.done
            else f"{bat} are {inn.runs}/{inn.wickets} and on course for about {_projected(inn)}"
        )
        return f"{so_far}, where about {PAR_SCORE} is an even score."
    asked = run_rate(inn.target, MAX_BALLS)
    if inn.done:
        return f"{bat} needed {asked} an over for {inn.target} and scored at {sc['runRate']}, losing {plural(inn.wickets, 'wicket')}."
    return f"{bat} need {sc['requiredRate']} an over and have scored at {sc['runRate']}, with {plural(10 - inn.wickets, 'wicket')} in hand."


# ---- right now --------------------------------------------------------------------------
def _middle(st: MatchState) -> Facts:
    inn, bowler = st.current, st.current.bowl[st.balls[-1]["bowlerId"]]
    f = {"current_bowler": f"{bowler.name} bowled the last ball. " + _bowling_line(bowler, inn.bowling)}
    if inn.done:
        over = f"Nobody is at the crease: {T(inn.batting)}'s innings is over."
        return f | {"crease": over, "partnership": over, "matchup": over}
    (a, b), stand = inn.crease, inn.partnerships[-1]
    f["crease"] = f"At the crease: {a.name} {a.runs} ({a.balls}) on strike and {b.name} {b.runs} ({b.balls})."
    f["partnership"] = (
        f"The current partnership between {a.name} and {b.name} is {plural(stand['runs'])} from {plural(stand['balls'], 'ball')}."
    )
    if m := matchup(st):
        f["matchup"] = (
            (
                f"{m['batter']} has faced {plural(m['balls'], 'ball')} from {m['bowler']} for {plural(m['runs'])}, "
                f"with {plural(m['dots'], 'dot')} and {m['boundaries']} {'boundary' if m['boundaries'] == 1 else 'boundaries'}."
            )
            if m["balls"]
            else f"{m['batter']} has not faced {m['bowler']} yet in this innings."
        )
    return f


def _finished(i: Innings) -> list[dict[str, Any]]:
    """The overs with six balls. The last one of a side that is all out may have fewer, and is no "cheapest over"."""
    return [o for o in i.overs if o["over"] <= i.balls // BALLS_PER_OVER]


def _last_of_the_first(st: MatchState) -> str:
    i = st.innings[0]
    if i is st.current or not i.fow:
        return ""
    w = i.fow[-1]
    return f" {T(i.batting)}'s last one was {w['player']}, {i.bat[w['playerId']].out}, at {w['runs']}/{w['wicket']} in over {w['over']}."


def last_overs(st: MatchState, n: int) -> Facts:
    """The last `n` overs that are complete, or as many as there are."""
    inn = st.current
    if not (part := _finished(inn)[-n:]):
        return {"last_overs": f"The first over of {T(inn.batting)}'s innings is still being bowled."}
    runs, wickets = (sum(o[k] for o in part) for k in ("runs", "wickets"))
    which = _last(len(part), "completed over")
    return {"last_overs": f"In {which} {T(inn.batting)} scored {plural(runs)} and lost {plural(wickets, 'wicket')}."}


def _lately(st: MatchState) -> Facts:
    inn, last, now = st.current, st.balls[-1], st.current.overs[-1]
    recent = [b for b in st.balls[-12:] if b["innings"] == last["innings"]]  # the other side's balls are another story
    f = {
        "last_ball": f"Last ball, {last['label']}: {last['text']}.",
        "this_over": f"Over {last['over']} so far: {', '.join(now['balls'])} ({plural(now['runs'])}), bowled by {last['bowler']}.",
        "last_12_balls": f"{_last(len(recent)).capitalize()} brought {plural(sum(x['runs'] for x in recent))} and {plural(sum(x['isWicket'] for x in recent), 'wicket')}.",
        "last_over": f"The first over of {T(inn.batting)}'s innings is still being bowled.",
        "last_wicket": f"{T(inn.batting)} have not lost a wicket yet in this innings." + _last_of_the_first(st),
    }
    if finished := _finished(inn):
        o, rate = finished[-1], run_rate(inn.runs, inn.balls)
        better = T(inn.batting) if o["runs"] >= rate + 2 else T(inn.bowling) if o["runs"] <= rate - 2 else None
        verdict = f"a good one for {better}" if better else "an ordinary one"
        f["last_over"] = (
            f"The last completed over, over {o['over']}, bowled by {inn.bowl[o['bowler']].name}, went for {plural(o['runs'])}: {', '.join(o['balls'])}. That makes it {verdict}: {T(inn.batting)} score at {rate} an over."
        )
    f["last_5_overs"] = last_overs(st, 5)["last_overs"]
    hit = next((b for b in reversed(st.balls) if b["innings"] == inn.number and (b["isFour"] or b["isSix"])), None)
    f["last_boundary"] = f"{T(inn.batting)} have not hit a boundary yet."
    if hit:  # and the last of the other kind, for "when was the last six"
        kind, other = ("six", "isFour") if hit["isSix"] else ("four", "isSix")
        old = next((b for b in reversed(st.balls) if b["innings"] == inn.number and b[other]), None)
        before = (
            f" The last {'four' if kind == 'six' else 'six'} was by {old['batter']} off {old['bowler']} at {old['label']}."
            if old
            else ""
        )
        none = "" if old else f" {T(inn.batting)} have not hit a {'four' if kind == 'six' else 'six'} yet."
        f["last_boundary"] = (
            f"The last boundary was a {kind} by {hit['batter']} off {hit['bowler']} at {hit['label']}.{before or none}"
        )
    if inn.fow:
        w = inn.fow[-1]
        f["last_wicket"] = (
            f"The last wicket to fall was {w['player']}, {inn.bat[w['playerId']].out}, at {w['runs']}/{w['wicket']} in over {w['over']}."
        )
    return f


# ---- each side's innings -------------------------------------------------------------------
def _sides(st: MatchState) -> Facts:
    f: Facts = {}
    for i in st.innings:
        f |= _totals(i) | _stands(i) | _overs(i, running=i is st.current) | _marks(st, i) | _phases(i)
    if len(st.innings) == 1:  # nobody has seen the other side yet
        bat, bowl = st.current.batting, st.current.bowling
        f[f"top_scorer:{bowl}"] = f"{T(bowl)} have not batted yet in this match."
        f[f"top_bowler:{bat}"] = f[f"gave:{bat}"] = f"{T(bat)} have not bowled yet in this match."
    return f


_HOW = (
    ("run out", "run out"),
    ("c ", "caught"),
    ("st ", "stumped"),
    ("lbw ", "lbw"),
    ("hit wicket", "hit wicket"),
    ("b ", "bowled"),
)


def _ways_out(i: Innings) -> str:
    """Three caught, one bowled: how the wickets fell."""
    ways = Counter(next(kind for start, kind in _HOW if b.out.startswith(start)) for b in i.bat.values() if b.out)
    if not ways:
        return f"{T(i.batting)} have not lost a wicket yet."
    told = [f"{n} {kind}" for kind, n in ways.most_common()]
    never = [kind for kind in ("caught", "bowled", "lbw", "stumped", "run out") if not ways[kind]]
    return f"How {T(i.batting)}'s wickets fell: {', '.join(told)}." + (
        f" Nobody was {' or '.join(never)}." if never else ""
    )


def _totals(i: Innings) -> Facts:
    c, team, top, e = i.batting, T(i.batting), _top(i), i.extras
    fours, sixes = sum(x.fours for x in i.bat.values()), sum(x.sixes for x in i.bat.values())
    fell = [f"{w['runs']}/{w['wicket']} ({w['player']} {i.bat[w['playerId']].out}, {w['over']})" for w in i.fow]
    given = f"{plural(sum(e.values()), 'extra')}: {plural(e['wide'], 'wide')}, {plural(e['noball'], 'no-ball')}, {plural(e['bye'], 'bye')} and {plural(e['legbye'], 'leg bye')}."
    waiting = [p.name for p in TEAMS[c].players if p.id not in i.bat]
    best = _best_bowler(i)
    dots = sum(x.dots for x in i.bat.values())
    return {
        f"top_scorer:{c}": f"{team}'s top scorer is {top.name} with {plural(top.runs)} from {plural(top.balls, 'ball')}."
        if top.runs
        else f"Nobody has scored a run for {team} yet.",
        f"top_bowler:{i.bowling}": f"{T(i.bowling)}'s best bowler is {best.name} with {best.wickets}/{best.runs} in {overs_text(best.balls)} overs.",
        f"extras:{c}": f"{team}'s total includes {given}",
        f"gave:{i.bowling}": f"{T(i.bowling)}'s bowlers have given away {given}",
        f"boundaries:{c}": f"{team} have hit {plural(fours, 'four')} and {_sixes(sixes)}: {4 * fours + 6 * sixes} of their {plural(i.runs)}.",
        f"dots:{c}": f"{team}'s batters have faced {plural(dots, 'dot ball')} so far, out of {plural(sum(x.balls for x in i.bat.values()), 'ball')}.",
        f"wickets:{c}": f"{team} have lost {plural(i.wickets, 'wicket')}{': ' * bool(fell)}{', '.join(fell)}.",
        f"first_wicket:{c}": f"{team}'s first wicket was {_fell(i)}."
        if i.fow
        else f"{team} have not lost a wicket yet.",
        f"yet_to_bat:{c}": f"Still to bat for {team}: {', '.join(waiting)}."
        if waiting and not i.done
        else f"Nobody is left to bat for {team} in this innings.",
        f"ways_out:{c}": _ways_out(i),
        f"attack:{i.bowling}": f"{T(i.bowling)}'s bowling: "
        + ", ".join(f"{b.name} {b.wickets}/{b.runs} ({overs_text(b.balls)})" for b in i.bowl.values())
        + ".",
    }


def _fell(i: Innings) -> str:
    w = i.fow[0]
    return f"{w['player']}, {i.bat[w['playerId']].out}, at {w['runs']}/1 in over {w['over']}"


PHASES = (("the powerplay", 1, 6), ("the middle overs (7 to 15)", 7, 15), ("the death overs (16 to 20)", 16, 20))


def _phases(i: Innings) -> Facts:
    """Runs and wickets in the three parts of an innings, as commentators divide it."""
    told = []
    for name, first, last in PHASES:
        if part := [o for o in i.overs if first <= o["over"] <= last]:
            told.append(f"{sum(o['runs'] for o in part)}/{sum(o['wickets'] for o in part)} in {name}")
    return {f"phases:{i.batting}": f"{T(i.batting)}, part by part: {', '.join(told)}."}


def _marks(st: MatchState, i: Innings) -> Facts:
    """When a side got to 50, 100 and so on."""
    scores = [b["score"] for b in st.balls if b["innings"] == i.number]
    at = [(mark, next((s for s in scores if s["runs"] >= mark), None)) for mark in range(50, 301, 50)]
    told = [f"{mark} after {s['overs']} overs ({s['balls']} balls)" for mark, s in at if s]
    return {
        f"marks:{i.batting}": f"{T(i.batting)} reached {', '.join(told[:-1])}{' and ' * (len(told) > 1)}{told[-1]}."
        if told
        else f"{T(i.batting)} {'did not reach 50' if i.done else 'have not reached 50 yet'}."
    }


def _top(i: Innings) -> Batting:
    return max(i.bat.values(), key=lambda x: (x.runs, -x.balls))


def _best_bowler(i: Innings) -> Bowling:
    return max(i.bowl.values(), key=lambda x: (x.wickets, -x.runs))


def _sixes(n: int) -> str:
    return f"{n} {'six' if n == 1 else 'sixes'}"


def _stands(i: Innings) -> Facts:
    """Every pair that has batted together, the first of them and the best."""
    c, team, f = i.batting, T(i.batting), {}

    def pair(p: dict[str, Any]) -> str:
        return " and ".join(i.bat[x].name for x in p["batters"])

    for p in i.partnerships:
        f["stand:" + ":".join(sorted(p["batters"]))] = (
            f"{pair(p)} added {plural(p['runs'])} from {plural(p['balls'], 'ball')} together for {team}."
        )
    first, best = i.partnerships[0], max(i.partnerships, key=lambda p: p["runs"])
    going = " so far" if len(i.partnerships) == 1 and not i.done else ""
    f[f"opening_stand:{c}"] = (
        f"{team}'s opening pair, {pair(first)}, put on {plural(first['runs'])} from {plural(first['balls'], 'ball')}{going}."
    )
    f[f"best_partnership:{c}"] = (
        f"{team}'s highest partnership is {plural(best['runs'])} between {pair(best)}."
        if best["runs"]
        else f"No pair has scored together for {team} yet."
    )
    return f


def _overs(i: Innings, running: bool) -> Facts:
    c, team, f, runs, wickets = i.batting, T(i.batting), {}, 0, 0
    for o in i.overs:
        runs, wickets = runs + o["runs"], wickets + o["wickets"]
        f[f"over:{i.number}:{o['over']}"] = (
            f"Over {o['over']} of {team}'s innings, bowled by {i.bowl[o['bowler']].name}, went for {plural(o['runs'])}: {', '.join(o['balls'])}. That took them to {runs}/{wickets}."
        )
    big, early = max(i.overs, key=lambda o: o["runs"]), [o for o in i.overs if o["over"] <= 6]
    f[f"biggest_over:{c}"] = (
        f"{team}'s most productive over was over {big['over']}, {plural(big['runs'])} off {i.bowl[big['bowler']].name}."
    )
    most = max(o["wickets"] for o in i.overs)
    where = " and ".join(
        f"over {o['over']}, bowled by {i.bowl[o['bowler']].name}" for o in i.overs if o["wickets"] == most
    )
    f[f"wicket_over:{c}"] = (
        f"The most wickets in one over of {team}'s innings: {most} wickets in {where}."
        if most > 1
        else f"No over of {team}'s innings has brought more than one wicket."
    )
    f[f"cheapest_over:{c}"] = f"Not one over of {team}'s innings is finished yet."
    if finished := _finished(i):
        small = min(finished, key=lambda o: o["runs"])
        f[f"cheapest_over:{c}"] = (
            f"The over that cost the fewest runs in {team}'s innings was over {small['over']}, {plural(small['runs'])} off {i.bowl[small['bowler']].name}."
        )
    f[f"powerplay:{c}"] = (
        f"{team} {'are' if running and len(i.overs) <= 6 else 'were'} {sum(o['runs'] for o in early)}/{sum(o['wickets'] for o in early)} "
        f"in the powerplay ({plural(len(early), 'over')})."
    )
    return f


# ---- each player ----------------------------------------------------------------------------
def _batting_line(b: Batting, i: Innings) -> str:
    if b.balls == 0 and not b.out:
        return f"{b.name} is at the crease for {T(i.batting)} but has not faced a ball yet."
    fell = next((w for w in i.fow if w["playerId"] == b.id), None)
    state = f"out ({b.out}) at {fell['runs']}/{fell['wicket']} in over {fell['over']}" if fell else "not out"
    return f"{b.name} has {plural(b.runs)} from {plural(b.balls, 'ball')} for {T(i.batting)}, {state}, with {plural(b.fours, 'four')} and {_sixes(b.sixes)}. Strike rate {strike_rate(b.runs, b.balls)}."


def _bowling_line(b: Bowling, team: str) -> str:
    return (
        f"{b.name} has {plural(b.wickets, 'wicket')} for {plural(b.runs)} in {overs_text(b.balls)} overs for {T(team)}, "
        f"economy {run_rate(b.runs, b.balls)}, with {plural(b.dots, 'dot ball')}."
    )


def _players(st: MatchState) -> Facts:
    f: Facts = {}
    for i in st.innings:
        for x in i.bat.values():
            f[f"bat:{x.id}"] = _batting_line(x, i)
        for y in i.bowl.values():
            f[f"bowl:{y.id}"] = _bowling_line(y, i.bowling)
            left = "none are left" if y.balls >= QUOTA else _left(QUOTA - y.balls)
            f[f"quota:{y.id}"] = (
                f"{y.name} has bowled {overs_text(y.balls)} of the 4 overs a bowler may bowl, so {left}."
            )
    batted = {i.batting for i in st.innings if i.done}  # sides whose turn to bat, or to bowl, is over
    bowled = {i.bowling for i in st.innings if i.done}
    for c in (st.fixture.home, st.fixture.away):
        for p in TEAMS[c].players:
            f.setdefault(f"bat:{p.id}", f"{p.name} has not batted in this match{'' if c in batted else ' yet'}.")
            f.setdefault(f"bowl:{p.id}", f"{p.name} has not bowled in this match{'' if c in bowled else ' yet'}.")
    return f


# ---- the best of both sides, and what does not happen every day ---------------------------------
def _everyone(st: MatchState) -> Iterator[tuple[Batting, str]]:
    return ((x, i.batting) for i in st.innings for x in i.bat.values())


def _best(st: MatchState) -> Facts:
    batters, bowlers = list(_everyone(st)), [(x, i.bowling) for i in st.innings for x in i.bowl.values()]
    top, side = max(batters, key=lambda x: (x[0].runs, -x[0].balls))
    ace, ace_side = max(bowlers, key=lambda x: (x[0].wickets, -x[0].runs))
    six, six_side = max(batters, key=lambda x: x[0].sixes)
    four, four_side = max(batters, key=lambda x: x[0].fours)
    long, long_side = max(batters, key=lambda x: x[0].balls)
    quiet, quiet_side = max(bowlers, key=lambda x: x[0].dots)
    f = {
        "top_scorer": f"{top.name} of {T(side)} is the top scorer with {plural(top.runs)} from {plural(top.balls, 'ball')}."
        if top.runs
        else "Nobody has scored a run in this match yet, so there is no top scorer.",
        "top_bowler": f"{ace.name} of {T(ace_side)} has the best figures: {ace.wickets}/{ace.runs} in {overs_text(ace.balls)} overs.",
        "most_sixes": f"{six.name} of {T(six_side)} has hit the most sixes: {six.sixes}."
        if six.sixes
        else "Nobody has hit a six in this match yet.",
        "most_fours": f"{four.name} of {T(four_side)} has hit the most fours: {four.fours}."
        if four.fours
        else "Nobody has hit a four in this match yet.",
        "most_balls": f"{long.name} of {T(long_side)} has faced the most balls: {long.balls}, for {plural(long.runs)}.",
        "most_dots": f"{quiet.name} of {T(quiet_side)} has bowled the most dot balls: {quiet.dots}."
        if quiet.dots
        else "Nobody has bowled a dot ball in this match yet.",
        "best_strike_rate": "Nobody has faced 10 balls yet, so strike rates mean little.",
        "most_expensive_bowler": "Nobody has bowled a full over yet.",
        "best_economy": "Nobody has bowled a full over yet.",
    }
    if hitters := [(x, c) for x, c in batters if x.balls >= 10]:
        x, c = max(hitters, key=lambda y: strike_rate(y[0].runs, y[0].balls))
        f["best_strike_rate"] = (
            f"{x.name} of {T(c)} has been the fastest scorer of all who have faced 10 balls: strike rate {strike_rate(x.runs, x.balls)}, {x.runs} from {x.balls}."
        )
    if tried := [(x, c) for x, c in bowlers if x.balls >= 6]:
        tight, c = min(tried, key=lambda y: run_rate(y[0].runs, y[0].balls))
        loose, d = max(tried, key=lambda y: run_rate(y[0].runs, y[0].balls))
        f["best_economy"] = (
            f"{tight.name} of {T(c)} has been the most economical bowler, at {run_rate(tight.runs, tight.balls)} an over."
        )
        f["most_expensive_bowler"] = (
            f"{loose.name} of {T(d)} has been the most expensive bowler, at {run_rate(loose.runs, loose.balls)} an over ({plural(loose.runs)} in {overs_text(loose.balls)} overs)."
        )
    return f


def _of_the_match(st: MatchState) -> Facts:
    """For a question that names no side: the highest, the most expensive and the first of both innings."""
    stand, side = max(((p, i) for i in st.innings for p in i.partnerships), key=lambda x: x[0]["runs"])
    big, bat = max(((o, i) for i in st.innings for o in i.overs), key=lambda x: x[0]["runs"])
    done = [(o, i) for i in st.innings for o in _finished(i)]
    fell = next((i for i in st.innings if i.fow), None)
    hits = {
        kind: next((f"{b['batter']} off {b['bowler']} at {b['label']}" for b in st.balls if b[key]), None)
        for kind, key in (("four", "isFour"), ("six", "isSix"))
    }
    f = {
        "best_partnership": f"The highest partnership of the match is {plural(stand['runs'])} between "
        f"{' and '.join(side.bat[x].name for x in stand['batters'])} for {T(side.batting)}."
        if stand["runs"]
        else "No pair has scored together in this match yet.",
        "biggest_over": f"The most expensive over of the match was over {big['over']} of {T(bat.batting)}'s innings, "
        f"{plural(big['runs'])} off {bat.bowl[big['bowler']].name}.",
        "cheapest_over": "Not one over of this match is finished yet.",
        "first_wicket": f"The first wicket of the match was {_fell(fell)}, when {T(fell.batting)} were batting."
        if fell
        else "No wicket has fallen in this match yet.",
        "first_boundary": " ".join(
            f"The first {kind} of the match was hit by {who}." if who else f"Nobody has hit a {kind} in this match yet."
            for kind, who in hits.items()
        ),
    }
    if done:
        small, i = min(done, key=lambda x: x[0]["runs"])
        f["cheapest_over"] = (
            f"The cheapest over of the match was over {small['over']} of {T(i.batting)}'s innings, "
            f"{plural(small['runs'])} off {i.bowl[small['bowler']].name}."
        )
    return f


def _balls_to_fifty(st: MatchState) -> dict[str, int]:
    """Player -> balls faced for the first fifty runs."""
    runs, faced = Counter[str](), Counter[str]()
    reached: dict[str, int] = {}
    for b in st.balls:
        runs[b["batterId"]] += b["batRuns"]
        faced[b["batterId"]] += b["extraType"] != "wide"
        if runs[b["batterId"]] >= 50:
            reached.setdefault(b["batterId"], faced[b["batterId"]])
    return reached


def _next_milestone(st: MatchState) -> str:
    """Who in the middle is close to a fifty or a hundred."""
    inn = st.current
    if inn.done:
        return ""
    near = [(mark - x.runs, x, mark) for x in inn.crease for mark in (50, 100) if 0 < mark - x.runs <= 15]
    if not near:
        return ""
    short, x, mark = min(near, key=lambda y: y[0])
    return f" {x.name} needs {plural(short)} more for a {'fifty' if mark == 50 else 'hundred'}."


def _rare(st: MatchState) -> Facts:
    quick = _balls_to_fifty(st)
    fifties = [
        f"{x.name} {x.runs} from {x.balls} (fifty in {plural(quick[x.id], 'ball')})"
        for x, _ in _everyone(st)
        if x.id in quick
    ]
    said = (
        f"Fifty or more in this match: {', '.join(fifties)}."
        if fifties
        else "Nobody has made a fifty in this match yet."
    ) + _next_milestone(st)
    if fifties and not any(x.runs >= 100 for x, _ in _everyone(st)):
        said += " Nobody has made a hundred."
    ducks = [x.name for x, _ in _everyone(st) if x.out and not x.runs]
    maidens = [f"{x.name} ({x.maidens})" for i in st.innings for x in i.bowl.values() if x.maidens]
    tricks = [f"{b['bowler']} at {b['label']} in innings {b['innings']}" for b in hat_tricks(st)]
    catches = Counter(
        b["wicket"]["fielder"] for b in st.balls if b["isWicket"] and b["wicket"]["kind"] == "caught"
    ).most_common(3)
    return {
        "fifties": said,
        "ducks": f"Out without scoring: {', '.join(ducks)}."
        if ducks
        else "Nobody has been out for a duck in this match.",
        "maidens": f"Maiden overs: {', '.join(maidens)}."
        if maidens
        else "Nobody has bowled a maiden over in this match.",
        "hat_trick": f"There has been a hat-trick: {' and '.join(tricks)}."
        if tricks
        else "Nobody has taken a hat-trick in this match.",
        "catches": f"Most catches in this match: {', '.join(f'{name} ({n})' for name, n in catches)}."
        if catches
        else "Nobody has taken a catch in this match yet.",
    }


def _summary(st: MatchState) -> Facts:
    """The match in one breath."""
    inn, sc, win = st.current, st.score(), st.balls[-1]["win"]
    lead, bat, top, ace = max(win, key=win.get), T(inn.batting), _top(inn), _best_bowler(inn)
    stars = f"{top.name} has {plural(top.runs)}, {ace.name} {ace.wickets}/{ace.runs}"
    level = len(set(win.values())) == 1
    model = "The win model has it level." if level else f"The win model says {T(lead)}, {win[lead]}%."
    if st.result:
        said = f"{st.result['text']}: {' and '.join(_innings_line(i) for i in st.innings)}. In the chase {stars}."
    elif inn.target and not inn.done:
        said = f"{bat} need {plural(sc['need'])} from {plural(inn.balls_left, 'ball')} with {plural(10 - inn.wickets, 'wicket')} in hand. {stars}. {model}"
    else:
        said = f"{bat} {'made' if inn.done else 'are'} {inn.runs}/{inn.wickets} {'in' if inn.done else 'after'} {overs_text(inn.balls)} overs, batting first. {stars}. {model}"
    return {"summary": said}


PARTS: tuple[Callable[[MatchState], Facts], ...] = (
    _score,
    _chase,
    _win,
    _middle,
    _lately,
    _sides,
    _players,
    _best,
    _of_the_match,
    _rare,
    _summary,
)


def build(st: MatchState, previous: dict[str, Any] | None = None) -> Facts:
    """Every sentence the app can say about the match as it stands, by id."""
    facts = _about(st, previous)
    if not st.balls:
        return facts | dict.fromkeys(("score", "top_scorer", "summary"), "The match has not started yet.")
    for part in PARTS:
        facts |= part(st)
    return facts


def not_bowled(st: MatchState, over: int, side: str | None) -> Facts:
    """For a question about an over that has not come, in this match or in the innings of the side it names."""
    asked = [i for i in st.innings if side in (None, i.batting)]
    if not 1 <= over <= MAX_OVERS or any(o["over"] == over for i in asked for o in i.overs):
        return {}
    if side and not asked:
        return {f"over:2:{over}": f"{T(side)} have not batted yet in this match."}
    i = asked[-1]
    return {
        f"over:{i.number}:{over}": f"{T(i.batting)}'s innings ended before over {over}."
        if i.done
        else f"Over {over} of {T(i.batting)}'s innings has not been bowled yet."
    }


def held(st: MatchState, pid: str) -> Facts:
    """For a question about one player's catches."""
    name = next(p.name for c in (st.fixture.home, st.fixture.away) for p in TEAMS[c].players if p.id == pid)
    n = sum(b["isWicket"] and b["wicket"]["kind"] == "caught" and b["wicket"]["fielder"] == name for b in st.balls)
    return {f"held:{pid}": f"{name} has taken {f'{n} catch' + 'es' * (n > 1) if n else 'no catch'} in this match."}


def between(st: MatchState, a: str, b: str) -> Facts:
    """What two players have done together, or against each other."""
    name = {p.id: p.name for c in (st.fixture.home, st.fixture.away) for p in TEAMS[c].players}
    if any({a, b} <= {p.id for p in TEAMS[c].players} for c in (st.fixture.home, st.fixture.away)):
        pair = ":".join(sorted((a, b)))
        return (
            {}
            if any({a, b} == set(p["batters"]) for i in st.innings for p in i.partnerships)
            else {f"stand:{pair}": f"{name[a]} and {name[b]} have not batted together in this match."}
        )
    f = {}
    for batter, bowler in ((a, b), (b, a)):
        balls = [x for x in st.balls if x["batterId"] == batter and x["bowlerId"] == bowler]
        if balls:
            faced, out = (
                [x for x in balls if x["extraType"] != "wide"],
                any(
                    x["isWicket"] and x["wicket"]["playerId"] == batter and x["wicket"]["kind"] != "run out"
                    for x in balls
                ),
            )
            f[f"duel:{batter}:{bowler}"] = (
                f"{name[batter]} has faced {plural(len(faced), 'ball')} from {name[bowler]} for {plural(sum(x['batRuns'] for x in faced))}, with "
                f"{plural(sum(x['isFour'] for x in faced), 'four')}, {_sixes(sum(x['isSix'] for x in faced))} and {plural(sum(not x['batRuns'] for x in faced), 'dot ball')}, "
                f"and {'got out to that bowler' if out else 'has not got out to that bowler'}."
            )
    return f or {f"duel:{a}:{b}": f"{name[a]} and {name[b]} have not met in this match yet."}
