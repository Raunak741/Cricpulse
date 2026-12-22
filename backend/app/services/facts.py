"""Turns the match into short, complete, true sentences.

These are the only things "Ask the match" can say. Names and numbers are joined
here, by code, from stored balls.
"""
from __future__ import annotations

from typing import Any

from ..cricket.engine import Ball, Batting, Bowling, Innings, MatchState, expected_runs, overs_text, plural, run_rate, strike_rate
from ..cricket.squads import TEAMS


def T(code: str) -> str:
    return TEAMS[code].name


def batting_line(b: Batting, team: str) -> str:
    if b.balls == 0 and not b.out:
        return f"{b.name} is at the crease for {T(team)} but has not faced a ball yet."
    state = f"out ({b.out})" if b.out else "not out"
    return (f"{b.name} has {plural(b.runs)} from {plural(b.balls, 'ball')} for {T(team)}, {state}, with "
            f"{plural(b.fours, 'four')} and {b.sixes} {'six' if b.sixes == 1 else 'sixes'}. Strike rate {strike_rate(b.runs, b.balls)}.")


def bowling_line(b: Bowling, team: str) -> str:
    return (f"{b.name} has {plural(b.wickets, 'wicket')} for {plural(b.runs)} in {overs_text(b.balls)} overs for {T(team)}, "
            f"economy {run_rate(b.runs, b.balls)}, with {plural(b.dots, 'dot ball')}.")


def win_swings(st: MatchState, team: str, last: int | None = None) -> list[tuple[int, Ball, int, int]]:
    """(change, ball, before, after) in `team`'s win chance, ball by ball, within an innings."""
    balls = st.balls if last is None else st.balls[-(last + 1):]
    return [(b["win"][team] - a["win"][team], b, a["win"][team], b["win"][team]) for a, b in zip(balls, balls[1:], strict=False) if a["innings"] == b["innings"]]


def turning_point(st: MatchState) -> dict[str, Any] | None:
    swings = win_swings(st, st.fixture.home)
    if not swings:
        return None
    change, ball, before, after = max(swings, key=lambda x: abs(x[0]))
    gainer = st.fixture.home if change > 0 else st.fixture.away
    lo, hi = (before, after) if change > 0 else (100 - before, 100 - after)
    return {"seq": ball["seq"], "label": ball["label"], "innings": ball["innings"], "team": gainer, "from": lo, "to": hi, "text": ball["text"]}


def matchup(st: MatchState) -> dict[str, Any] | None:
    """The batter on strike against the bowler with the ball."""
    if not st.balls or st.current.done:
        return None
    inn, last = st.current, st.balls[-1]
    batter, bowler = inn.striker, inn.bowler or last["bowlerId"]
    faced = [b for b in st.balls if b["innings"] == inn.number and b["batterId"] == batter and b["bowlerId"] == bowler and b["extraType"] != "wide"]
    return {"batterId": batter, "batter": inn.bat[batter].name, "bowlerId": bowler, "bowler": inn.bowl[bowler].name,
            "balls": len(faced), "runs": sum(b["batRuns"] for b in faced), "dots": sum(b["batRuns"] == 0 for b in faced),
            "boundaries": sum(b["isFour"] or b["isSix"] for b in faced),
            "wickets": sum(b["isWicket"] and b["wicket"]["playerId"] == batter and b["wicket"]["kind"] != "run out" for b in faced)}


def innings_line(i: Innings) -> str:
    return f"{T(i.batting)} {i.runs}/{i.wickets} in {overs_text(i.balls)} overs"


def build(st: MatchState, previous: dict[str, Any] | None = None) -> dict[str, str]:
    f: dict[str, str] = {}
    fx, inn = st.fixture, st.current
    f["teams"] = f"This is {T(fx.home)} against {T(fx.away)}, a simulated 20-over match at {fx.venue}."
    f["toss"] = f"{T(st.toss['winner'])} won the toss and chose to {st.toss['decision']}."
    if previous and previous["round"] != st.round:
        f["previous_match"] = "Previous match: " + previous["result"]["text"] + ". " + " and ".join(
            f"{T(i['battingTeam'])} made {i['runs']}/{i['wickets']}" for i in previous["innings"]) + "."
    if not st.balls:
        f["score"] = f["top_scorer"] = "The match has not started yet."
        return f

    sc, last = st.score(), st.balls[-1]
    f["score"] = f"{T(inn.batting)} are {inn.runs}/{inn.wickets} after {overs_text(inn.balls)} overs in innings {inn.number}."
    f["run_rate"] = f"{T(inn.batting)} are scoring at {sc['runRate']} an over ({plural(inn.runs)} from {overs_text(inn.balls)} overs)."
    f["overs_left"] = f"{plural(inn.balls_left, 'ball')} are left in {T(inn.batting)}'s innings, with {plural(10 - inn.wickets, 'wicket')} in hand."
    projected = round(inn.runs + expected_runs(inn.balls_left, inn.wickets))
    if inn.target:
        f["chase"] = (f"{T(inn.batting)} need {plural(sc['need'])} from {plural(inn.balls_left, 'ball')}, chasing {inn.target}. "
                      f"Required rate {sc['requiredRate']}, current rate {sc['runRate']}.") if not inn.done else f"{T(inn.batting)} were chasing {inn.target}."
        bowled = inn.balls
        first_same = [b for b in st.balls if b["innings"] == 1 and b["score"]["balls"] <= bowled]
        if first_same:
            s1 = first_same[-1]["score"]
            f["comparison"] = f"At this stage {T(st.innings[0].batting)} were {s1['runs']}/{s1['wickets']}; {T(inn.batting)} are {inn.runs}/{inn.wickets}."
        f["par"] = f"To be level with an even-paced chase of {inn.target}, {T(inn.batting)} would be on {round(inn.target * bowled / 120)} by now. They have {inn.runs}."
        f["first_innings"] = f"First innings: {innings_line(st.innings[0])}."
    else:
        f["chase"] = f"No target yet: this is the first innings. {T(inn.batting)} are on course for about {projected}."
        f["par"] = f"The win model treats about 190 as an even first-innings score here. {T(inn.batting)} are on course for about {projected}."
    f["projected"] = f"With their wickets and balls left, {T(inn.batting)} are on course for about {projected}. That is an estimate."

    win = last["win"]
    lead = max(win, key=win.get)
    other = next(c for c in win if c != lead)
    f["win_chance"] = f"The win model gives {T(lead)} {win[lead]}% and {T(other)} {win[other]}%. It is an estimate from runs, balls and wickets left."
    if st.result:
        f["result"] = f"Result: {st.result['text']}."
    f["win_shift"] = f["turning_point"] = "The match has only just begun, so the win chance has not moved yet."
    recent = win_swings(st, inn.batting, 12)
    if recent:
        start, end = recent[0][2], recent[-1][3]
        change, ball, *_ = max(recent, key=lambda x: abs(x[0]))
        move = "held at" if start == end else f"{'rose' if end > start else 'fell'} from {start}% to"
        f["win_shift"] = (f"{T(inn.batting)}'s win chance {move} {end}% over the last {plural(len(recent), 'ball')}."
                          + (f" The biggest move was {'+' if change > 0 else '−'}{abs(change)} points at {ball['label']}: {ball['text']}." if change else ""))
    if tp := turning_point(st):
        f["turning_point"] = f"The biggest swing so far came at {tp['label']} in innings {tp['innings']}: {T(tp['team'])} went from {tp['from']}% to {tp['to']}%. {tp['text']}."

    f["crease"] = f["partnership"] = f["matchup"] = f"Nobody is at the crease: {T(inn.batting)}'s innings is over."
    if not inn.done:
        a, b = inn.bat[inn.striker], inn.bat[inn.non_striker]
        f["crease"] = f"At the crease: {a.name} {a.runs} ({a.balls}) on strike and {b.name} {b.runs} ({b.balls})."
        p = inn.partnerships[-1]
        f["partnership"] = f"The current partnership between {a.name} and {b.name} is {plural(p['runs'])} from {plural(p['balls'], 'ball')}."
        if m := matchup(st):
            f["matchup"] = (f"{m['batter']} has faced {plural(m['balls'], 'ball')} from {m['bowler']} for {plural(m['runs'])}, "
                            f"with {plural(m['dots'], 'dot')} and {m['boundaries']} {'boundary' if m['boundaries'] == 1 else 'boundaries'}.") if m["balls"] else \
                           f"{m['batter']} has not faced {m['bowler']} yet in this innings."
    b = inn.bowl[last["bowlerId"]]
    f["current_bowler"] = f"{b.name} bowled the last ball. " + bowling_line(b, inn.bowling)
    f["last_ball"] = f"Last ball, {last['label']}: {last['text']}."
    f["this_over"] = f"Over {last['over']} so far: {', '.join(inn.overs[-1]['balls'])} ({plural(inn.overs[-1]['runs'])}), bowled by {b.name}."
    f["last_12_balls"] = f"The last {plural(min(12, len(st.balls)), 'ball')} brought {plural(sum(x['runs'] for x in st.balls[-12:]))} and {plural(sum(x['isWicket'] for x in st.balls[-12:]), 'wicket')}."
    finished = [o for o in inn.overs if o["over"] < inn.over_number]
    f["last_over"] = f"The first over of {T(inn.batting)}'s innings is still being bowled."
    if finished:
        o = finished[-1]
        f["last_over"] = f"The last completed over, over {o['over']}, went for {plural(o['runs'])}: {', '.join(o['balls'])}."

    everyone: list[tuple[Batting, str]] = []
    attack: list[tuple[Bowling, str]] = []
    for i in st.innings:
        c, n = i.batting, i.number
        everyone += [(x, c) for x in i.bat.values()]
        attack += [(x, i.bowling) for x in i.bowl.values()]
        top = max(i.bat.values(), key=lambda x: (x.runs, -x.balls))
        f[f"top_scorer:{c}"] = f"Nobody has scored a run for {T(c)} yet."
        if top.runs:
            f[f"top_scorer:{c}"] = f"{T(c)}'s top scorer is {top.name} with {plural(top.runs)} from {plural(top.balls, 'ball')}."
        if i.bowl:
            best = max(i.bowl.values(), key=lambda x: (x.wickets, -x.runs))
            f[f"top_bowler:{i.bowling}"] = f"{T(i.bowling)}'s best bowler is {best.name} with {best.wickets}/{best.runs} in {overs_text(best.balls)} overs."
        e = i.extras
        f[f"extras:{c}"] = f"{T(c)} have been given {plural(sum(e.values()), 'extra')}: {plural(e['wide'], 'wide')}, {plural(e['noball'], 'no-ball')}, {plural(e['bye'], 'bye')} and {plural(e['legbye'], 'leg bye')}."
        fours, sixes = sum(x.fours for x in i.bat.values()), sum(x.sixes for x in i.bat.values())
        f[f"boundaries:{c}"] = f"{T(c)} have hit {plural(fours, 'four')} and {sixes} {'six' if sixes == 1 else 'sixes'}."
        f[f"wickets:{c}"] = f"{T(c)} have lost {plural(i.wickets, 'wicket')}" + (": " + ", ".join(f"{w['runs']}/{w['wicket']} ({w['player']}, {w['over']})" for w in i.fow) if i.fow else "") + "."
        stand = max(i.partnerships, key=lambda p: p["runs"])
        f[f"best_partnership:{c}"] = f"No pair has scored together for {T(c)} yet."
        if stand["runs"]:
            f[f"best_partnership:{c}"] = f"{T(c)}'s highest partnership is {plural(stand['runs'])} between {' and '.join(i.bat[x].name for x in stand['batters'])}."
        pp = [o for o in i.overs if o["over"] <= 6]
        f[f"powerplay:{c}"] = f"{T(c)} {'are' if i is inn and len(i.overs) <= 6 else 'were'} {sum(o['runs'] for o in pp)}/{sum(o['wickets'] for o in pp)} in the powerplay ({plural(len(pp), 'over')})."
        big = max(i.overs, key=lambda o: o["runs"])
        f[f"biggest_over:{c}"] = f"{T(c)}'s most productive over was over {big['over']}, {plural(big['runs'])} off {i.bowl[big['bowler']].name}."
        for o in i.overs:
            f[f"over:{n}:{o['over']}"] = f"Over {o['over']} of {T(c)}'s innings, bowled by {i.bowl[o['bowler']].name}, went for {plural(o['runs'])}: {', '.join(o['balls'])}."
        for x in i.bat.values():
            f[f"bat:{x.id}"] = batting_line(x, c)
        for x in i.bowl.values():
            f[f"bowl:{x.id}"] = bowling_line(x, i.bowling)
        for p in TEAMS[c].players:
            f.setdefault(f"bat:{p.id}", f"{p.name} has not batted in this match{' yet' if i is inn and not i.done else ''}.")
    if len(st.innings) == 1:  # nobody has seen the other side yet
        f[f"top_scorer:{inn.bowling}"] = f"{T(inn.bowling)} have not batted yet in this match."
        f[f"top_bowler:{inn.batting}"] = f"{T(inn.batting)} have not bowled yet in this match."
        for p in TEAMS[inn.bowling].players:
            f.setdefault(f"bat:{p.id}", f"{p.name} has not batted in this match yet.")
    bowled_out = {i.bowling for i in st.innings if i.done}  # sides whose turn to bowl is over
    for c in (fx.home, fx.away):
        for p in TEAMS[c].players:
            f.setdefault(f"bowl:{p.id}", f"{p.name} has not bowled in this match{'' if c in bowled_out else ' yet'}.")
    top, code = max(everyone, key=lambda x: (x[0].runs, -x[0].balls))
    f["top_scorer"] = "Nobody has scored a run in this match yet, so there is no top scorer."
    if top.runs:
        f["top_scorer"] = f"{top.name} of {T(code)} is the top scorer with {plural(top.runs)} from {plural(top.balls, 'ball')}."
    best, code = max(attack, key=lambda x: (x[0].wickets, -x[0].runs))
    f["top_bowler"] = f"{best.name} of {T(code)} has the best figures: {best.wickets}/{best.runs} in {overs_text(best.balls)} overs."
    f["best_strike_rate"] = "Nobody has faced 10 balls yet, so strike rates mean little."
    hit = [(x, c) for x, c in everyone if x.balls >= 10]
    if hit:
        x, code = max(hit, key=lambda y: strike_rate(y[0].runs, y[0].balls))
        f["best_strike_rate"] = f"{x.name} of {T(code)} has the highest strike rate of anyone who has faced 10 balls: {strike_rate(x.runs, x.balls)}."
    f["most_expensive_bowler"] = f["best_economy"] = "Nobody has bowled a full over yet."
    tight = [(x, c) for x, c in attack if x.balls >= 6]
    if tight:
        x, code = min(tight, key=lambda y: run_rate(y[0].runs, y[0].balls))
        loose, side = max(tight, key=lambda y: run_rate(y[0].runs, y[0].balls))
        f["most_expensive_bowler"] = f"{loose.name} of {T(side)} has been the most expensive bowler, at {run_rate(loose.runs, loose.balls)} an over ({plural(loose.runs)} in {overs_text(loose.balls)} overs)."
        f["best_economy"] = f"{x.name} of {T(code)} has been the most economical bowler, at {run_rate(x.runs, x.balls)} an over."
    six, code = max(everyone, key=lambda x: x[0].sixes)
    f["most_sixes"] = "Nobody has hit a six in this match yet."
    if six.sixes:
        f["most_sixes"] = f"{six.name} of {T(code)} has hit the most sixes: {six.sixes}."
    f["last_wicket"] = f"{T(inn.batting)} have not lost a wicket yet in this innings."
    if inn.fow:
        w = inn.fow[-1]
        f["last_wicket"] = f"The last wicket to fall was {w['player']}, {inn.bat[w['playerId']].out}, at {w['runs']}/{w['wicket']} in over {w['over']}."
    for c in (fx.home, fx.away):
        f[f"squad:{c}"] = f"{T(c)}: {', '.join(p.name for p in TEAMS[c].players)}."
    return f
