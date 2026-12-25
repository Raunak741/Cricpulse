"""Is a line of commentary true of its ball, and is it a sentence?

The AI writes freely, so its words are shown only if no check here finds fault with them. The checks
know the ball and the score after it, and nothing else. What they cannot confirm, such as "his third
four today", is refused as well. `fault` says what is wrong, for the log and for the tests.

tests/commentary_lines.jsonl has real lines from the live site, each marked good, false or broken.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from functools import lru_cache
from typing import Any

from ..cricket.engine import Ball, plural
from ..cricket.forecast import PAR_SCORE
from ..cricket.squads import TEAMS
from .commentary_claims import false_claim

LONGEST = 180
WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
_RUNS_IN_WORDS = re.compile(rf"\b(?:{'|'.join(WORDS)})\b(?= runs?\b)")
ORDINALS = {w: n for n, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth".split(), 1)}

# Claims about more than this ball. Nobody told the AI about them.
BANNED = re.compile(
    r"\b(records?|career|debut\w*|rookie|veteran|youngster|newcomer|skipper|openers?|tail.?ender|(left|right).?hand(er|ed)|histor\w*|hat.?trick|century|centuries|hundred|fifty|half.century|maiden|ever|back.to.back|consecutive|in a row|season|tournament|world|captain|crowd|"
    r"met(re|er)s?|kph|mph|km|again|another|once more|all (day|night|evening|innings))\b",
    re.I,
)
UNTOLD = re.compile(
    r"\b(spells?|partnerships?|stand between)\b", re.I
)  # true or not, a line about one ball was not told
# Our players are fictional, so a stray name from the model is nearly always a famous one. Names inside
# a sentence are caught by their capital letter; this catches them at the start of one.
FAMOUS = re.compile(
    r"\b(kohli|virat|rohit|dhoni|bumrah|sachin|tendulkar|dravid|sehwag|gavaskar|kapil|yuvraj|jadeja|ashwin|pant|rahul|hardik|pandya|shami|siraj|"
    r"gambhir|ganguly|laxman|kumble|smith|warner|cummins|starc|maxwell|ponting|warne|mcgrath|hazlewood|labuschagne|stokes|buttler|archer|anderson|"
    r"bairstow|williamson|boult|southee|mccullum|babar|afridi|akram|lara|gayle|de villiers|steyn|rabada|malinga|sangakkara|bradman|richards|khan|bose|roy)\b",
    re.I,
)


# No model has written any of these so far. The chat's own filter knows worse words, but lets "Gill is an idiot" wait for the AI.
RUDE = re.compile(
    r"\b(idiot\w*|moron\w*|stupid\w*|dumb\w*|fools?|losers?|clowns?|coward\w*|pathetic|useless|worthless|trash|garbage|rubbish|disgrace\w*|"
    r"bloody|damn\w*|hell|crap\w*|bastard\w*|arse|ass|drunk\w*|ugly|fat|lazy)\b",
    re.I,
)


def ball_facts(b: Ball) -> dict[str, Any]:
    """Everything a line about this ball may draw on."""
    s, team = b["score"], TEAMS[b["battingTeam"]].name
    out = {
        "seq": b["seq"],
        "what": b["text"],
        "ball": b["label"],
        "runs": b["runs"],
        "batter": b["batter"],
        "batter_now": f"{b['batterScore']['runs']} from {plural(b['batterScore']['balls'], 'ball')}",
        "bowler": b["bowler"],
        "over": f"over {b['over']}, {plural(b['overRuns'], 'run')} {'in all, and it is finished' if b['overEnd'] else 'so far'}",
        "score": f"{team} {s['runs']}/{s['wickets']}, scoring at {s['runRate']} an over",
        "win_chance": ", ".join(f"{TEAMS[c].name} {p}%" for c, p in b["win"].items()),
    }
    if s["need"]:
        out["chase"] = f"need {s['need']} from {plural(s['ballsLeft'], 'ball')}, {s['requiredRate']} an over"
    elif s["need"] is None:
        out["left"] = f"{plural(s['ballsLeft'], 'ball')} left in the innings"
        if b.get("inningsEnd"):
            out["target"] = f"{TEAMS[b['bowlingTeam']].name} need {s['runs'] + 1} to win"
    if b.get("result"):
        out["result"] = b["result"]["text"]
    if b["isWicket"]:
        w = b["wicket"]
        out["wicket"] = f"{w['player']} {w['kind']}, {w['how']}, made {w['runs']} from {w['balls']}"
        if w.get("fielder"):
            out["fielder"] = w["fielder"]
    return out


# ---- getting a line ready -----------------------------------------------------
_TYPESET = {
    ord(c): plain
    for plain, fancy in (
        ("-", "\u2010\u2011\u2012\u2013\u2014"),
        ("'", "\u2018\u2019"),
        ('"', "\u201c\u201d"),
        (" ", "\u00a0\u202f"),
    )
    for c in fancy
}


def plain(line: str) -> str:
    """The same words in ordinary letters. Some models like fancy hyphens and quotes, which no check would recognise."""
    return re.sub(r"\s*\u2014\s*|\s+\u2013\s+", " - ", line).translate(_TYPESET)


def without_memory(line: str) -> str:
    """The same line without its claim about earlier balls: "Another four!" is a four, "beats him again" beats him."""
    line = re.sub(
        r"\b(?:yet )?(a)nother (?!one\b)(?=([a-z]))",
        lambda m: f"{m[1]}n " if m[2] in "aeiou" else f"{m[1]} ",
        line,
        flags=re.I,
    )
    line = re.sub(r",? (?:once |yet )?again(?: and again)?\b", "", line)
    return line[:1].upper() + line[1:]


@lru_cache(200)
def _name(name: str) -> re.Pattern[str]:
    first, last = re.escape(name.split()[0]), re.escape(name.split()[-1])
    return re.compile(rf"\b(?:{first} )?{last}\b")


@lru_cache(64)
def _in_roles(line: str, *people: tuple[str, str | None]) -> str:
    for role, name in people:
        if name:
            line = _name(name).sub(role, line)
    line = re.sub(r"\bthe bowler\b", "BOWLER", line, flags=re.I)
    return re.sub(r"\bthe (?:batter|batsman)\b", "BATTER", line, flags=re.I)


def in_roles(line: str, b: Ball) -> str:
    """The line with BATTER, BOWLER, OUT and FIELDER for the names, so that a check need not know who plays."""
    w = b.get("wicket") or {}
    return _in_roles(
        line, ("BATTER", b["batter"]), ("BOWLER", b["bowler"]), ("OUT", w.get("player")), ("FIELDER", w.get("fielder"))
    )


# ---- the checks ----------------------------------------------------------------
def strangers(line: str, b: Ball) -> str:
    """Only this ball's players, and nothing about other days."""
    if not line or len(line) > LONGEST or re.search(r"https?:|[<>{}]", line):
        return "not a line of commentary"
    if m := BANNED.search(line) or UNTOLD.search(line) or FAMOUS.search(line):
        return f"nobody said anything about {m[0]!r}"
    facts = " ".join(str(v) for k, v in ball_facts(b).items() if k != "seq")
    known = {w.lower() for w in re.findall(r"[A-Za-z]+", facts)} | {"i", "that", "what", "no", "free", "hit"}
    for w in re.findall(r"(?<![.!?] )(?<!^)\b([A-Z][a-z]+)", line):  # a capital letter inside a sentence is a name
        if w.lower() not in known:
            return f"{w} is not in this ball"
    others = {p.surname.lower() for t in (b["battingTeam"], b["bowlingTeam"]) for p in TEAMS[t].players} - known
    said = others & set(re.findall(r"[a-z]+", line.lower()))
    return f"{min(said)} is not in this ball" if said else ""


def numbers(line: str, b: Ball) -> str:
    """Every number is one of this ball's, and means what the line says it means."""
    low, allowed = (
        line.lower(),
        set(re.findall(r"\d+(?:\.\d+)?", " ".join(str(v) for k, v in ball_facts(b).items() if k != "seq"))),
    )
    for n in re.findall(r"\d+(?:\.\d+)?", low):
        if n not in allowed:
            return f"{n} is not a number of this ball"
    for word, n in WORDS.items():
        if word != "one" and str(n) not in allowed and re.search(rf"\b{word}\b", low):
            return f"{word} is not a number of this ball"
    # Bigger numbers in words cannot be checked digit by digit, so they are not allowed at all.
    if re.search(
        r"\b(thir|four|fif|six|seven|eigh|nine)teen\b|\b(twen|thir|for|fif|six|seven|eigh|nine)ty\b|\bthousand\b", low
    ):
        return "a big number in words"
    return _misused(_RUNS_IN_WORDS.sub(lambda m: str(WORDS[m[0]]), low), b)


def _misused(low: str, b: Ball) -> str:
    """A number with a meaning it does not have: "9 needed" when 9 is what the over went for."""
    s = b["score"]
    need, left, batter = s["need"], s["ballsLeft"], (b["batterScore"]["runs"], b["batterScore"]["balls"])
    scores = {batter} | ({(b["wicket"]["runs"], b["wicket"]["balls"])} if b["isWicket"] else set())
    meanings: list[tuple[str, set[tuple[Any, ...]]]] = [
        (r"(\d+)/(\d+)", {(s["runs"], s["wickets"])}),
        (r"(\d+) (?:runs? )?(?:off|from|in) (?:the|this|that) over", {(b["overRuns"],)}),
        (r"(?:needs?|needing|requires?) (?:just |only |still |a further )?(\d+)(?![.\d]* an over)", {(need,)}),
        (
            r"(?<!from )(?<!off )\b(\d+) (?:runs? |more |still )*(?:needed|required|to win|to go|to get(?= (?:from|off|in)\b|\W*$))",
            {(need,)},
        ),
        (r"(?:needed|required|to win|to get|to go) (?:from|off|in) (?:just |only |the last )?(\d+)", {(left,)}),
        (r"(\d+) balls? (?:left|remaining|to go|to play|to get)", {(left,)}),
        (r"(\d+(?:\.\d+)?) an over", {(s["runRate"],), (s["requiredRate"],)}),
        (r"\badd(?:s|ed|ing) to (?:the |his |their )?(\d+)", set()),  # every figure has this ball's runs in it already
        (
            r"\b(?:stuck|stranded|marooned|sits?|sitting|remains?|stays?|still|currently) (?:stuck )?on (\d+)(?![/\d]|\.\d)",
            {(runs,) for runs, _ in scores} | {(s["runs"],)},
        ),
    ]
    if target := s["target"] or (b.get("inningsEnd") and s["runs"] + 1):
        meanings.append((r"\bchas(?:e|es|ing) (?:down )?(\d+)\b(?! (?:more|from|off|in)\b)", {(target,)}))
        # It is set when the innings begins. What is left to get is not the target.
        for p in (
            r"\b(\d+) (?:\w+ )?(?:is|are|as|remains?|stays?|becomes?) (?:now |still )?(?:the|a|their) (?:\w+ )?target\b",
            r"\btarget (?:(?:now|still|down|up|is|remains|stays|stands|sits|drops|falls|comes|goes|moves|reduced|cut|at|to) )*(\d+)\b",
        ):
            meanings.append((p, {(target,)}))
    if b.get("inningsEnd") and need is None:  # "India need 221 to win"
        meanings[2] = (meanings[2][0], {(s["runs"] + 1,)})
        meanings[3] = (meanings[3][0], {(s["runs"] + 1,)})
    if m := re.search(r"\b(?:new|revised|remaining|latest) target\b", low):
        return f"a target does not change: {m[0]!r}"
    for pattern, right in meanings:
        allowed = {tuple(map(str, r)) for r in right}
        for m in re.findall(pattern, low):
            if (m if isinstance(m, tuple) else (m,)) not in allowed:
                return f"{m} does not mean that"
    for clause in re.split(
        r"[.,;!?](?!\d)", low
    ):  # "20 from 13" is the batter or the chase. The words around it may say which
        chase = re.search(r"\b(need\w*|requir\w*|chas\w*|target|equation|to (win|get|go)|left|remain\w*)\b", clause)
        person = re.search(r"\b(has|have|on|reach\w*|moves?|goes|gets|his|he|made|makes?|departs|races?)\b", clause)
        right_pairs = (
            {(need, left)} if chase and not person else scores if person and not chase else scores | {(need, left)}
        )
        for x, y in re.findall(r"(\d+) (?:off|from) (\d+)", clause):
            if (int(x), int(y)) not in right_pairs:
                return f"{x} from {y} is nobody's"
    named = [p for c, p in b["win"].items() if TEAMS[c].name.lower() in low]
    if any(
        int(p) not in (named if len(named) == 1 else b["win"].values())
        for p in re.findall(r"(\d+) ?(?:%|per ?cent)", low)
    ):
        return "that is the other side's chance"
    return ""


# What only a batter does. "Gill nudges a single" is false if Gill bowled the ball.
_BATS = (
    r"nudg\w+|dab\w*|driv\w+|drove|cut(?:s|ting)?|pull\w*(?! (?:it|things|one|that) back)|flick\w*|glanc\w+|sweep\w*|swept|slog\w*|loft\w*|launch\w*|clip\w*|tuck\w*|guid\w+|plac\w+|"
    r"block\w*|defend\w*|smash\w*|smok\w+|crack\w*|hammer\w*|blast\w*|slap\w*|thump\w*|carv\w+|punch\w*|rotat\w+|scor(?:es|ed|ing)|scamper\w*|scurr\w+|surviv\w+|edg(?:es|ed|ing)|"
    r"play(?:s|ed|ing)?|reach\w*|climb\w*|rocket\w*|muscl\w+|power\w*|push\w* (?:a|an|the|one|it|that|to|for|\d+)|works? (?:a|the|one|it|that|\d+)|punish\w*|"
    r"(?:takes?|gets?|picks? up|collects?|steals?) (?:a|an|the|one|two|three|\d+)(?: \w+)? ?(?:runs?|single|two|three|four|six|boundary)|gets? (?:off|going|moving)|"
    r"finds? (?:a|the) (?:gap|rope|boundary|fence)|sends? (?:a|an|it|that|this|one)|hits? (?:a|an|it|that|this|one|out|for|back)|makes? \d+|adds? (?:a|an|one|two|\d+)|"
    r"(?:dug|digs?) (?:out|(?:it|that|this|one|a|the)(?: \w+)? out)|"
    r"misses?(?! (?:his|the|a) (?:line|length|mark|target|yorker))|departs?|falls?|walks? (?:back|off)|moves? (?:to|on)|has \d+|(?:(?:is|now|on|at|still) )*\d+ (?:from|off)"
)
_SHOT_VERBS = (
    r"finds? (?:a|the) (?:gap|rope|boundary|fence)|nudg\w+|dabs?|driv\w+|drove|cuts?|pulls?|flicks?|glanc\w+|sweeps?|slogs?|lofts?|clips?|tucks?|guid\w+|blocks?|defends?|smash\w*|cracks?|hammers?|"
    r"scores|scampers?|gets? off the mark|(?:takes?|steals?|picks? up) (?:a|an|one|two|three)(?: \w+)? (?:runs?|single|two|boundary)"
)
# What only a bowler does.
_BOWLS = r"bowls\b|delivers?|oversteps?|(?:refuses to )?(?:concedes?|leaks?|gives? away|give \w+ away)|beats? the bat|(?:gets?|takes?) his man|traps?|cleans? up|strikes(?= at|[!,.]|$)"
_SOON = r"(?: (?:has|is|was|just|now|then|also|simply|barely|nearly|almost|quickly|neatly|calmly|easily|gently|only|still|duly|finally|carefully|solidly|safely))*"
_HIT = (
    r"(?:tucked|nudged|dabbed|driven|pulled|clipped|flicked|glanced|lofted|worked|guided|placed|pushed|single|one|two|three|four|six|boundary|"
    r"drive|cut|pull|sweep|dab|push|nudge|block|shot|stroke|runs?|score|tally|innings|count|bat|\d+)"
)
_BOWLERS_OWN = (
    r"(?:[\w-]+ ){0,2}?(?:ball|delivery|deliveries|over|line|length|pace|yorker|wide|no-ball|mistake|error|plan|day|face|hands?|way|favour|side|work|trap|control|accuracy|"
    r"discipline|effort|best|turn|answer|smile|start|wicket|strike|extra|gift|patience|rhythm|nerve|head|eyes?|attack|mind|job|question|battle|round|duel|luck|man)\b"
)


def players(line: str, b: Ball) -> str:
    """The shot and the runs are the batter's, the ball is the bowler's."""
    t = in_roles(line, b)
    if m := re.search(
        rf"(?<!\bfrom )(?<!\boff )(?<!\bby )(?<!\bof )(?<!\bto )(?<!\bfor )\bBOWLER{_SOON} (?:{_BATS})\b", t
    ):
        return f"the bowler did not bat: {m[0]!r}"
    taken = r"\bBATTER\b[^.!?]*\b(?:takes?|taking|steals?|picks? up|collects?|finds?|gets?) (?:a|an|the|another) \w+ from (?:the )?BOWLER\b"
    if re.search(r"\b(?:four|six|two|three|single|boundary) from (?:the )?BOWLER\b(?!')", re.sub(taken, "", t), re.I):
        return "the runs are the batter's"
    if m := re.search(rf"\bBOWLER's? (?:(?:[\w-]+ )?{_HIT}\b(?!-)|(?!{_BOWLERS_OWN})[\w-]+)", t):
        return f"that is not the bowler's: {m[0]!r}"
    if m := re.search(
        rf"\bBATTER{_SOON} (?:{_BOWLS})(?!\w)|\bBATTER's (?:delivery|yorker|over|spell|no-ball|line and length)\b", t
    ):
        return f"the batter did not bowl: {m[0]!r}"
    # "Gill misses his mark and finds the gap": what follows the "and" is still about the bowler.
    if m := re.search(rf"\bBOWLER\b(?:(?!BATTER|\bhe\b)[^.!?,;])* (?:and|but|then) (?:{_SHOT_VERBS})\b", t):
        return f"the bowler did not bat: {m[0]!r}"
    if re.search(r"\bBATTER is (?:blocked|pushed|driven|cut|pulled|tucked|nudged|dabbed|flicked|worked|clipped)\b", t):
        return "that happened to the ball, not to the batter"
    runs, balls = b["batterScore"]["runs"], b["batterScore"]["balls"]
    for m in re.finditer(r"\b(\d+) (?:from|off|\() ?(\d+)\b", t):
        if (int(m[1]), int(m[2])) != (runs, balls):
            continue
        said = re.split(r"[.!?]", t[: m.start()])[-1]
        if "BOWLER" in said and "BATTER" not in said:
            return "those runs are the batter's"
    return ""


# Things that happen on a ball. They may only be said if the description says so too.
_EVENTS = re.compile(
    r"\b(beat|miss|edge|nick|dropped|appeal|shout|review|umpire|yorker|bounce|googly|doosra|spin|swing|seam|movement|slower|toss|short|injur|helmet|overthrow|misfield|fumbl|"
    r"div(?:e|es|ed|ing)\b)",
    re.I,
)
# What a line may call a shot, by the word in the description. Soft shots may stand for each other.
_SHOTS = {
    "block": "block|defend|dug",
    "defen": "block|defend|dug|pushed to mid-off",
    "cut": "cut",
    "driv": "driv",
    "drove": "driv",
    "pull": "pull",
    "sweep": "swept",
    "swept": "swept",
    "slog": "slog",
    "hook": "hook",
    "scoop": "scoop",
    "flick": "flick|clip|glanc",
    "glanc": "glanc|flick|tuck",
    "nudg": "nudg|tuck|work|dab|clip|glanc|guid|push",
    "dab": "dab|guid|glanc",
    "tuck": "tuck|nudg|work|clip|glanc",
    "dug": "dug",
    "digs": "dug",
    "dig ": "dug",
}
_PRAISE = re.compile(
    r"\b(?:lovely|beautiful\w*|class(?:y|ic)?|elegant\w*|gorgeous\w*|superb\w*|cracking|great|brilliant\w*|perfect\w*|exquisite\w*|sweet\w*|fine|what a) "
    r"(?:shot|stroke|hit|timing|placement|drive|four|boundary)\b|\btimed\b|\btiming\b"
)


_PAST_A_FIELDER = r"\bbeat(?:s|ing|en)? (?:the )?(?:fielders?|field|infield|ring|man|mid-o(?:n|ff)|cover|point|square leg|midwicket|third man|long-o(?:n|ff))\b"
_ROPE_EDGE = r"\b(?:boundary|rope) edge\b|\bedge of the (?:boundary|rope|circle|ring)\b"


def shots(line: str, b: Ball) -> str:
    """Only what the description says: the shot that was played, and what came of it."""
    low, what = line.lower(), b["text"].lower().replace("beaten", "beaten missed")
    # A wide has missed the line, and "beaten" is a ball past the edge.
    true = r"\bmiss\w* (?:his|the) (?:line|mark|target)\b" if "wide" in what else r"(?!)"
    if "beaten" in what:
        true = r"\b(?:beat\w*|past|miss\w*) (?:the |his )?(?:outside |inside )?edge\b"
    told = re.sub("|".join((true, _ROPE_EDGE, *([_PAST_A_FIELDER] if b["runs"] else ()))), "", low)
    for e in _EVENTS.findall(told):
        if e[:4] not in what:
            return f"nobody said anything about {e!r}"
    for s in re.findall(rf"\b({'|'.join(_SHOTS)})", low):
        if not re.search(_SHOTS[s], what):
            return f"another shot was played than {s!r}"
    # "four down" and "six wickets" count wickets, "six runs" may be the over's. Any other four or six is a claim about the shot.
    hits = re.sub(
        r"\b(four|six) (down|wickets|runs|(leg.)?byes)\b|\b(rather than|instead of|short of|(and |but )?not) ((a|the|his) )?(boundary|four)\b",
        "",
        low,
    )
    if re.search(r"\bsix(es)?\b", hits) and not b["isSix"]:
        return "it was no six"
    if re.search(r"\b(fours?|boundar(y|ies))\b", hits) and not (b["isFour"] or b["isSix"]):
        return "it was no four"
    if (
        re.search(r"(?<!not a )(?<!every )\bsingle\b", low)
        and b["batRuns"] != 1
        and not (b["runs"] == 1 and re.search(r"bye|wide|no.?ball", low))
    ):
        return "it was no single"
    if "wide" not in what and re.search(r"\bwides?\b(?! (?:of|on|open)\b)", low):
        return "it was no wide"
    if "dead ball" in low:
        return "it was no dead ball"
    if "edged" in what and _PRAISE.search(low):
        return "an edge is no fine shot"
    if b["batRuns"] and re.search(r"\bno runs?\b|(?<!not )\ba dot\b|\bdot ball\b|\bnothing added\b", low):
        return "there were runs"
    return ""


# The parts of the field as a line may call them, and what the description says if the ball went there.
_PLACES = tuple(
    (re.compile(said, re.I), re.compile(there))
    for said, there in (
        (r"\bfine.leg\b", "fine leg"),
        (r"\bsquare.leg\b", "square leg"),
        (r"\bmid.?wicket\b|\bcow corner\b", "midwicket|cow corner"),
        (r"\blong-on\b|\b(?:to|over|past|of|at|towards?) long on\b", "long-on"),
        (r"\blong-off\b|\b(?:to|over|past|of|at|towards?) long off\b", "long-off"),
        (r"\bmid-off\b|\b(?:to|over|past|at|towards?) mid off\b", "mid-off"),
        (r"\bmid-on\b|\b(?:to|over|past|at|towards?) mid on\b", "mid-on"),
        (r"\bthird.man\b", "third man"),
        (r"\b(?:to|at|through|past|over|the|extra) covers?\b|\bcover drive\b", "cover"),
        (
            r"\b(?:to|at|behind|past|through|over|near|towards?|backward) point\b|\bpoint (?:region|area|boundary)\b",
            "point",
        ),
        (r"\b(?:to|at|through|past|over) (?:the )?(?:(?:first|second) )?slips?\b|\bgully\b", "slip"),
        (r"\bleg.side\b|\bon-side\b|\bthe on side\b", "fine leg|square leg|midwicket|cow corner|long-on"),
        (r"\boff.?side\b", "cover|point|third man|mid-off|long-off|slip|off stump"),
        (r"\bdown the ground\b|\bback (?:over|past) (?:BOWLER|his head)", "bowler|long-on|long-off|mid-off"),
        (r"\bback (?:to|at|towards?) (?:BOWLER|him)\b", r"to the bowler|c & b"),
        (
            r"\b(?:works?|nudg\w+|tucks?|glanc\w+|turns?|helps?|picks?|clips?|flicks?|guid\w+|plays?|steers?|dabs?|push\w*) (?:it|that|this|the ball|one)(?: (?:away|very|nice and))? fine\b",
            "fine leg|third man",
        ),
    )
)


def places(line: str, b: Ball) -> str:
    """A part of the field may only be named if the ball went there. A wide, a bye or a wicket went nowhere we know of."""
    t, what = in_roles(line, b), b["text"].lower()
    for said, there in _PLACES:
        if (m := said.search(t)) and not there.search(what):
            return f"it did not go there: {m[0]!r}"
    return ""


def claims(line: str, b: Ball) -> str:
    """What else the words say about the ball, the over and the match: a table in `commentary_claims.py`."""
    return false_claim(in_roles(line, b), b)


_STILL = r"(?:still|stays?|stayed|staying|remains?|remaining|stuck|holds?|holding|unmoved|unchanged)"
_MOVED = r"(?:moves?|moved|moving|climbs?|climbing|jumps?|rises?|races?|surges?|creeps?|goes|gets|reach(?:es|ed)?|brings?|lifts?|bumps?|pushes|advances?)"
_PROGRESS = re.compile(
    r"\bticking\b|\brotat(?:es|ed|ing)\b|\bfinds (?:a|the) gap\b|\bcollects?\b|\bscampers?\b|\bgets? off the mark\b|\bscor(?:es|ing) freely\b|\bmov(?:es|ing) along\b|\bin full flow\b|\badds? (?:a|an|one|\d+)\b|\btakes? the run\b|"
    r"\bkeep\w* (?:things|the (?:score|scoreboard|board|total|runs)) (?:moving|flowing|climbing|going)\b|(?<!required )(?<!asking )\brun rate (?:climbs|rises|goes up|improves|jumps)\b",
    re.I,
)
_ROTATED = re.compile(
    r"\b(?:rotat|turn|shift|mov|swap|switch)(?:s|es|ed|ing|ping|ped)(?: over)?(?: the)? strike\b|\boff strike\b|\bhands? (?:over )?the strike\b"
)
_KEPT_STRIKE = re.compile(
    r"\b(keep\w*|retain\w*|hold\w*) (on to )?(the )?strike\b(?! (moving|rotating|ticking|turning))"
)


_FIGURE = re.compile(r"\b\d+(?:/\d+|\.\d+)?")


def standing(line: str, b: Ball) -> str:
    """What the ball changed, and what it left as it was."""
    s, runs = b["score"], b["batterScore"]["runs"]
    # Words for the two figures, so that the patterns are the same for every ball and need to be compiled only once.
    marks = {str(runs): "HIS", f"{s['runs']}/{s['wickets']}": "TOTAL"}
    low = _FIGURE.sub(lambda m: marks.get(m[0], m[0]), line.lower())
    same_batter = b["next"]["strikerId"] == b["batterId"]
    if b["batRuns"] and re.search(rf"\b{_STILL}\b(?: \w+){{0,2}} (?:on |at )?(?:HIS)|\bkeep\w* \w+ (?:on|at) HIS", low):
        if not re.search(
            r"\b(?:needs?|needed|required|target|to win)\b[^.!?]*HIS|HIS[^.!?]*\b(?:needed|required|target|to win|left|remain)",
            low,
        ):
            return "the batter's score did change"
    if b["runs"] and re.search(rf"\b{_STILL}\b(?: \w+){{0,2}} (?:on |at )?TOTAL", low):
        return "the total did change"
    if (
        runs != s["runs"]
        and re.search(r"\btotal\b[^.!?,;]* to HIS|\bthe score\b[^.!?,;]* to HIS(?! (?:from|off))", low)
        and "his total" not in low
    ):
        return "that is the batter's score, not the total"
    if (
        not b["runs"]
        and not b["isWicket"]
        and re.search(r"\b(?:reach\w*|(?:mov|climb|rac|surg|advanc|go|get)\w* to) TOTAL", low)
    ):
        return "the total did not change"
    if b["runs"] and re.search(r"\bunchanged\b|\bno change\b|\bstatic\b|\bstands still\b", low):
        return "something did change"
    if (
        not b["batRuns"]
        and not b["isWicket"]
        and re.search(
            rf"\b{_MOVED}\b(?: (?!keep|stay|still|at\b|on\b)\w+){{0,3}}? (?:to |on to |up to )?HIS|\bup to HIS", low
        )
    ):
        if not re.search(r"\b(?:score|total|chase|equation|target)\b[^.!?]*HIS", low):
            return "the batter's score did not change"
    if not b["runs"] and not b["isWicket"] and (m := _PROGRESS.search(line)):
        return f"nothing moved: {m[0]!r}"
    if _ROTATED.search(low) and (same_batter or b.get("inningsEnd")):
        return "the strike did not change"
    return "the strike did change" if _KEPT_STRIKE.search(low) and not same_batter else ""


_NEW_BATTER = re.compile(
    r"\barriv\w+|\bnew (?:man|batter|batsman)\b|\b(?:walks|comes) (?:in|out|to the crease)\b|\bstarts? (?:his|the) (?:stay|innings|knock)\b"
)
_TROUBLE = re.compile(
    r"\b(reeling|collaps\w*|crumbl\w*|in (?:deep |real |big |serious )?trouble|in tatters|on the brink)\b"
)
_OVER_ENDS = re.compile(
    r"\b(end|finish|clos|complet|wrap|conclud)\w*\b.{0,20}\bover\b|\bover (?:is )?(?:ends?|done|finish\w*|conclud\w*|complete)\b"
)
_INNINGS_ENDS = re.compile(
    r"(?<!business )\b(?:end|finish|clos|complet|wrap)\w*\b(?! \w+'s| his)[^.!?]{0,14}\binnings\b|\binnings (?:is |are )?(?:over|done|closed|complete)\b"
)
_CHASE = re.compile(
    r"\bchas(?:e|es|ing|ed)\b|(?<!hits the )(?<!on )\btargets?\b|\bequation\b|\brequired\b|\basking rate\b|\bpursuit\b"
)
_FIELDERS_CHASE = re.compile(
    r"\bbother to chase\b|\bgives? chase\b|\bchase (?:from the fielder|in the deep|to the rope)\b"
)


def moment(line: str, b: Ball) -> str:
    """Where in the over, the innings and the match this is."""
    low, bat, ended, result = line.lower(), b["batterScore"], b.get("inningsEnd"), b.get("result")
    opening = bat["runs"] == b["batRuns"] > 0  # the batter's first runs
    for word, noun in re.findall(rf"\b({'|'.join(ORDINALS)}) (\w+)", low):
        n = ORDINALS[word]
        true = (
            noun in ("man", "slip")
            or (noun == "over" and n == b["over"])
            or (noun == "ball" and n in (b["ball"], bat["balls"]))
            or (noun in ("run", "runs") and n == 1 and opening)
            or (noun == "innings" and n == b.get("innings"))
        )
        if not true:
            return f"not the {word} {noun}"
    if "off the mark" in low and not opening:
        return "already off the mark, or not yet"
    if re.search(r"\b(starts?|started|begins?|began|opens|opened)\b", low) and b["ball"] != 1 and bat["balls"] != 1:
        return "nothing starts here"
    if (
        re.search(r"\b(flyer|flying start|brisk start|quick start)\b", low)
        and bat["balls"] > 12
        and b["score"]["balls"] > 24
    ):
        return "that start was long ago"
    t = in_roles(line, b)
    if not b["runs"] and not b["isWicket"] and re.search(r"\b(?:pressure|heat|squeeze) (?:back )?on (?:to )?BOWLER", t):
        return "a dot ball is no pressure on the bowler"
    if b["batRuns"] >= 4 and re.search(r"\b(?:pressure|heat|squeeze) (?:back )?on (?:to )?BATTER", t):
        return "a boundary is no pressure on the batter"
    if not re.search("edged|beaten|out!", b["text"]) and re.search(
        r"\bBOWLER \w+ (?:(?:a|some) (?:bit|little|touch|stroke) of |some |a little )?luck\b", t
    ):
        return "there was no luck in it"
    for s in filter(_TROUBLE.search, re.split(r"(?<=[.!?]) ", t)):
        if "BOWLER" in s and "BATTER" not in s:
            if b["overRuns"] < 10:
                return "that bowler is not in trouble"
        elif b["win"][b["battingTeam"]] >= 45 and b["score"]["runs"] > 22 * b["score"]["wickets"]:
            return "that side is not in trouble"
    if _NEW_BATTER.search(low) and bat["balls"] > 2 and not b["isWicket"]:
        return "the batter is not new"
    if _OVER_ENDS.search(low) and not b["overEnd"]:
        return "the over is not finished"
    if _INNINGS_ENDS.search(low) and not ended:
        return "the innings is not finished"
    if b["score"]["need"] is None and not ended and (m := _CHASE.search(_FIELDERS_CHASE.sub("", low))):
        return f"nobody is chasing yet: {m[0]!r}"
    return _match_over(low, b) if result else "the match is not over" if _WON.search(low) else ""


_TEAMS = "|".join(t.name.lower() for t in TEAMS.values())
_WINNERS = re.compile(rf"\b({_TEAMS}) (?:win|wins|won|have won|clinch\w*|seal\w*|get home|have done it|cruise home)\b")
_WON = re.compile(
    _WINNERS.pattern
    + r"|\bvictory\b|\bgame over\b|\bmatch (?:is )?over\b|(?<!got the )(?<!gets the )\bjob (?:is )?done\b"
)


def _match_over(low: str, b: Ball) -> str:
    winner = b["result"].get("winner")
    return next(
        ("that side did not win" for m in _WINNERS.finditer(low) if not winner or m[1] != TEAMS[winner].name.lower()),
        "",
    )


_OUT = re.compile(
    r"\b(out|gone|wicket|dismiss\w*|departs?|castled|timber|lbw|stumped|breakthrough|cleans? up|cleaned up|holes? out|has to go|walks? back|"
    r"(?:is|gets|was|been|has been|clean) (?:bowled|caught|trapped|run out)|bowled him|caught (?:at|in|by|behind|out))\b",
    re.I,
)
# Ways of getting out, and the words that belong to one of them only.
_WAYS = {
    "bowled": r"\bbowled\b|\bcastled\b|\btimber\b|\bcleans? up\b|\bcleaned up\b|\bthrough the gate\b|\b(?:hits|into|onto|on to) the stumps\b",
    "caught": r"\bcaught\b|\bcatch\w*\b|\bholes? out\b|\bholds on\b|\bin the air\b",
    "lbw": r"\blbw\b|\bplumb\b|\btrap(?:s|ped)\b",
    "stumped": r"\bstump(?:ed|ing)\b",
    "run out": r"\brun out\b|\bmix-up\b|\bdirect hit\b",
}


def wickets(line: str, b: Ball) -> str:
    """Nobody is out who is not, and the wicket fell the way it did."""
    low, w = line.lower(), b["wicket"]
    if not b["isWicket"]:
        if m := _OUT.search(
            re.sub(
                r"\b(not out|out (?:to|of|wide|there|here)|outside|without|(?:dug|digs?|digging) (?:[\w'-]+ ){0,4}?out)\b",
                "",
                low,
            )
        ):
            return f"nobody is out: {m[0]!r}"
        if re.search(r"\bBOWLER strikes(?= at|[!,.]|$)", in_roles(line, b)):
            return "nobody is out"
        return "nobody is out for a duck" if "duck" in low else ""
    if "duck" in low and not (w["runs"] == 0 and ("golden" not in low or w["balls"] == 1)):
        return "it was no such duck"
    own_catch = w["kind"] == "caught" and w.get("fielder") == b["bowler"]
    for kind, words in _WAYS.items():
        if kind != w["kind"] and re.search(words, re.sub(r"\bcaught and bowled\b", "", low) if own_catch else low):
            return f"it was {w['kind']}, not {kind}"
    t = in_roles(line, b)
    if w["kind"] == "run out" and re.search(
        r"\bBOWLER (?:strikes|gets (?:his|the) man|takes|claims|breaks through|removes|dismisses)|\b(?:wicket|success) for BOWLER",
        t,
    ):
        return "a run out is not the bowler's"
    out = r"(?:departs?|(?:is|has been) (?:run out|gone|out|dismissed)|has to go|goes for|falls|walks (?:back|off)|run out)\b"
    if w["player"] != b["batter"] and re.search(rf"\bBATTER {out}", t):
        return "the other batter is out"
    if w["player"] == b["batter"] and re.search(r"\bBATTER surviv", t):
        return "he did not survive"
    if re.search(rf"\bFIELDER (?:{out}|strikes|bowls|gets his man)", t):
        return "the fielder neither bowled nor got out"
    if not own_catch and re.search(
        r"\bBOWLER (?:\w+ )?(?:takes|holds|grabs|completes) (?:the|a|his own) (?:\w+ )?catch\b", t
    ):
        return "somebody else took the catch"
    return ""


_NUM = rf"(?:\d+(?:\.\d+)?|{'|'.join(WORDS)})"
_FIGURES = rf"{_NUM} (?:from|off|of) (?:just |only )?{_NUM}"
# A part of a sentence that is nothing but a name and a figure: "Callahan 50 from 27", "India 9/1", "over 3 still 1".
_BARE = re.compile(
    rf"^(?:(?:and|now|still|at|on|just|only|already|score|total|tally|team|chase|target|run rate|the|his|over|BATTER|BOWLER|OUT|{'|'.join(t.name for t in TEAMS.values())})(?:'s)? )*"
    rf"(?:{_FIGURES}(?: balls?)?|\d+/\d+|{_NUM} an over|{_NUM} runs?|{_NUM})(?: (?:now|still|so far|in over \d+|in|total|left|to go|balls?|runs?|an over|at {_NUM}))*$",
    re.I,
)
_FIGURES_ACT = re.compile(
    rf"\b(?:(?:his|their)|(?:BATTER|BOWLER|OUT)'s?) {_FIGURES}\b|\b{_FIGURES}(?: balls)? (?:keeps?|stays?|jumps?|holds?|rolls?|climbs?|creeps?|shows?|lifts?|boosts?|pushes)\b",
    re.I,
)
_JUST_RUNS = re.compile(
    rf"^(?:just |only )?(?:{'|'.join(WORDS)})(?: runs?)?$", re.I
)  # "One run, and it was well earned" is a sentence
_WHERE_IT_STANDS = re.compile(
    rf"^(?:(?:still|now|already|just) (?:stuck )?(?:on |at )?{_FIGURES}(?: balls?)?|(?:and )?(?:{'|'.join(t.name for t in TEAMS.values())}) (?:now |are |sit |stand |move |up )*(?:at |on |to )\d+/\d+)$",
    re.I,
)
# "No run, India need 56 from 29 balls." is true, and the fan has just read it.
_READ_OUT = re.compile(
    rf"^(?:(?:no|one|a|two|three|four|six|{_NUM}) ?(?:runs?|single|dot(?: ball)?)?|(?:a )?(?:wide|bye|leg bye|no-ball))[,.!:;]? (?:and |as |so )?(?:{'|'.join(t.name for t in TEAMS.values())})(?: still)? "
    rf"(?:needs?|requires?|are|is|sit|stay|move to|reach) (?:at |on )?(?:{_FIGURES}(?: balls?)?|\d+/\d+)[.!]*$",
    re.I,
)
_OVER_NOTE = re.compile(
    rf"^(?:(?:and |the )?over (?!(?:ends|finishes|closes|goes) (?:with|for) )(?:\d+ )?(?:is )?(?:now|at|holds?|stays?|still|remains?|reaches|unchanged|ends?|finish\w*|closed|complete\w*|done|climbs?|jumps?|caps?|sits?|rises?|ticks?|barely|in|{_NUM})\b|"
    r"(?:score|total|tally|team|chase|rate|run rate) (?:up|on|steady|tight\w*|still|flat|unchanged)$)",
    re.I,
)
_NO_SUBJECT = re.compile(r"^(?:keeps|adds|lifts|gives|takes|brings|pushes|moves)\b")


# What becomes of "14 runs, and the over is finished" in a tired model. Nobody speaks like that.
_ODD = re.compile(
    rf"\b{_NUM} (?:runs? )?(?:(?:finish(?:es)?|conclude|complete) the over|(?:is|are|have been) (?:recorded|completed|finished|registered|noted|logged|away|on the board (?:this|in the) over)\b)|"
    r"\b(?:this|the) finished over\b|\bover,? which is finished\b|\bthe over shows\b|\b0 runs?\b",
    re.I,
)


_PLAYS = (
    "dabs|nudges|drives|cuts|pulls|tucks|works|clips|flicks|glances|places|pushes|guides|sweeps|blocks|defends|lofts"
)


def sentence(line: str, b: Ball) -> str:
    """Spoken English, not notes such as "Nash still 15 from 14; 86/5"."""
    if not re.search(r"[.!?]['\")]?$", line):
        return "it does not end"
    if re.search(r"\b(?:while|as|and|but) who\b", line, re.I):  # "continues to toil while who remains on 0"
        return "that is no sentence"
    if re.search(
        rf"\bafter (?:{'|'.join(t.name for t in TEAMS.values())}) (?:won|win)\b", line
    ):  # "keeps the board moving after India won"
        return "that is the wrong way round"
    if re.search(r"\bno-run\b|\bball beaten\b|\b(?:cutt|driv|push|defend|block|pull)ing no runs?\b", line, re.I):
        return "notes"
    t = in_roles(line, b)
    if _FIGURES_ACT.search(t):  # "his 6 from 5 stays steady"
        return "a score does nothing by itself"
    if _READ_OUT.match(line):
        return "it only reads out the score"
    if m := _ODD.search(line):
        return f"nobody says {m[0]!r}"
    if re.search(
        rf"\bafter (?:just |only )?{_NUM} (?:runs?\b(?! (?:in|came)\b)|(?:off|from) (?:the|this|that) over)", t, re.I
    ):
        return "notes"
    if m := re.search(rf"\b(?:singles?|runs?|shot|stroke) (?:{_PLAYS}) (?:it|that|this|the ball|one)\b", t):
        return f"a shot does not play itself: {m[0]!r}"
    if any(len(_name(b[who]).findall(s)) > 1 for who in ("batter", "bowler") for s in re.split(r"[.!?]", line)):
        return "the same name twice in a sentence"
    for s in re.split(r"(?<=[.!?]) ", t):
        parts = [p.strip(" .!?") for p in re.split(r",(?!\d)|;| - ", s)]
        if (
            len(parts) == 2
            and not re.search(r"\d", parts[0])
            and parts[0].count(" ") > 2
            and ", " + parts[1] in s
            and _WHERE_IT_STANDS.match(parts[1])
        ):
            continue  # "No luck for Brandt here, still on 6 from 8 balls."
        if len(parts) > 1 and any((_BARE.match(p) and not _JUST_RUNS.match(p)) or _OVER_NOTE.match(p) for p in parts):
            return "a list of figures"
        if (
            len(parts) > 1 and _NO_SUBJECT.match(parts[1]) and not re.search(r"[A-Z]{3}", parts[0])
        ):  # "A neat tuck to fine leg, keeps the rate steady."
            return "notes"
    return ""


CHECKS: tuple[Callable[[str, Ball], str], ...] = (
    strangers,
    sentence,
    players,
    shots,
    places,
    claims,
    standing,
    moment,
    wickets,
    numbers,
)


def fault(line: str, b: Ball) -> str:
    """What is wrong with a line, in a few words, or "" if it may be shown."""
    line = plain(line)
    return next((why for check in CHECKS if (why := check(line, b))), "")


def grounded(line: str, b: Ball) -> bool:
    """True if the line claims nothing the ball does not show, and says it in a sentence."""
    return not fault(line, b)


# ---- true, but is it worth reading? ----------------------------------------------
def _stem(word: str) -> str:
    """Nudges, nudged and nudging are one word, clip and clipped too. Battle and batter are not."""
    for end in ("ing", "ed", "en", "ly", "es", "s", "e"):
        if word.endswith(end) and len(word) - len(end) > 2:
            word = word[: -len(end)]
            return word[:-1] if word[-1] == word[-2] and word[-1] not in "ls" else word
    return word


def _stems(text: str) -> set[str]:
    return {_stem(w) for w in re.findall(r"[a-z]{2,}", text.lower())}


# Grammar, the score, and what can be said of any ball at all.
_FILLER = _stems("""a an the to for of off on in at by from with and as is are was be it its that this these those his her him he they them their no not
so but if while who which what when where there here just only more extra because though although after into through past towards up out down away back
way run ran ball over single dot delivery bowler batter bowling batting pick take took taken collect get got still stay remain now move go going goes
gone went score scoring scoreboard total tally rate reach climb keep kept tick strike rotate rotation gap find found quick quickly easy easily solid
solidly firm firmly nice nicely well very good simple tidy bring brought add side field fielder luck lucky unable cost concede conceded leave
left need require target sit sat settle make made lovely fine beautiful beautifully control controlled purposeful useful comfortable comfortably clean
cleanly gentle gently massive huge big shot hit drive play safe safely defence defense defensive have has had been being chase work ease deep great
one two three four six""")
_SHOT = re.compile(r"(?:no run|\d runs?|four|six), (\w+)(.*)")
# Eight of 123 lines had this in one form or another.
_WORN_OUT = re.compile(
    r"\b(?:score(?:board|card)?|board|total|tally) (?:\w+ ){0,2}(?:tick|mov|turn|flow|ris|roll|danc)\w*|\btick\w* (?:the |his |their )?(?:score\w*|total|tally|board)\b"
)
_NO_PLACE = frozenset("the and out over past through straight wide back off his".split())


def bland(line: str, b: Ball) -> bool:
    """True if a fan who has just read the description learns and feels nothing new: "Nash clips it to midwicket for two.".
    A line needs two words that are neither in it nor said of every other ball."""
    told = f"{b['text']} {b['batter']} {b['bowler']} {TEAMS[b['battingTeam']].name} {TEAMS[b['bowlingTeam']].name}"
    own = _stems(line) - _stems(told) - _FILLER
    if len(own) < 2 or _WORN_OUT.search(line.lower()):
        return True
    if len(own) > 2 or not (m := _SHOT.match(b["text"].partition(", ")[2])):
        return False
    places = [w for w in re.findall(r"[a-z]{3,}", m[2]) if w not in _NO_PLACE]
    low = line.lower()
    return bool(re.search(rf"\b{m[1][:3]}", low)) and any(w in low for w in places)


def copied(line: str, models: list[str]) -> bool:
    """True if this is one of these lines, give or take a word."""

    def words(text: str) -> set[str]:
        return set(re.findall(r"[a-z']+", text.lower())) - _LITTLE

    mine = words(line)
    return any(len(mine & words(m)) > 0.6 * len(mine | words(m)) for m in models)


_LITTLE = frozenset(
    "a an the to for of off on in at by from with and as is are was be it its that this his he him they no not so but away up out".split()
)
_FACT = re.compile(r"(?:overs?|runs?|balls?|singles?|one|two|three|four|six|wickets?|need\w*|target|chase|wins?)")


def wording(line: str, b: Ball) -> list[str]:
    """What is left of a line without names, figures and stops: ["finds the gap and keeps the scoreboard moving"]."""
    parts = re.split(r"[A-Z]{3,}(?:'s)?|\d[\d./]*|[.!?,;:]", in_roles(plain(line), b))
    words = (re.findall(r"[a-z'-]+", part.lower()) for part in parts)
    return [" ".join(w) for w in words if len(w) > 2]


def phrases(line: str, b: Ball) -> set[str]:
    """The turns of speech in a line, three words each, by the beginnings of their words: "find the gap" is "finds the gap".
    What the ball did is none, nor are the over and its runs. Those have to be said again and again."""
    teams = f"{TEAMS[b['battingTeam']].name} {TEAMS[b['bowlingTeam']].name}"
    told = {w[:4] for w in re.findall(r"[a-z]+", f"{b['text']} {teams}".lower())}
    out = set()
    for part in wording(line, b):
        w = part.split()
        for three in zip(w, w[1:], w[2:], strict=False):
            if not any(map(_FACT.fullmatch, three)) and not all(x in _LITTLE or x[:4] in told for x in three):
                out.add(" ".join(x[:4] for x in three))
    return out


# ---- the headline of an innings ---------------------------------------------------
_WINNING = re.compile(
    r"\b(w[io]ns?|winning|winners?|beats?|victor\w*|storm\w*|seal\w*|triumph\w*|clinch\w*|cruis\w*|home|defend\w*|prevail\w*|conquer\w*)\b",
    re.I,
)
_LOSING = re.compile(
    r"\b(los[et]\w*|losing|defeat\w*|short|crumbl\w*|collaps\w*|fail\w*|surrender\w*|bow\w*|fold\w*)\b", re.I
)
_CLOSE = re.compile(
    r"\b(narrow\w*|tight|close|nail.?bit\w*|thrill\w*|edge|edged|scrap\w*|squeak\w*|squeez\w*|last.gasp|nerv\w*|tense|cliff.?hanger|photo.finish|hold on|held on|just)\b",
    re.I,
)
_EASY = re.compile(
    r"\b(dominant|dominat\w*|crush\w*|thrash\w*|rout\w*|eas(?:y|ily)|comfortabl\w*|cruis\w*|stroll\w*|romp\w*|hammer\w*|demolish\w*|one.sided|emphatic\w*|big win|huge win|with ease|at a canter|without (?:any )?trouble)\b",
    re.I,
)
_BIG_TOTAL = re.compile(
    r"\b(big|huge|massive|imposing|commanding|formidable|mammoth|daunting|stiff|towering|dominat\w*)\b", re.I
)
_SMALL_TOTAL = re.compile(r"\b(modest|low|small|below.par|sub.?par|disappointing|meagre|paltry)\b", re.I)
# How the innings went from over to over is not among the facts the headline is made from.
_COURSE = re.compile(
    r"\b(rally|rallied|recover\w*|fight.?back|come.?back|(?:late|strong|flying) (?:surge|flourish|charge|burst|finish|start)|finish\w* strong\w*|starts?|started|early (?:wickets|blows|strikes)|middle overs|(?:last|final).over)\b",
    re.I,
)
_ELSEWHERE = re.compile(
    r"\b(?:(?:semi.?)?finals?|cup|trophy|title|series|tournament|league)\b", re.I
)  # one match is all there is


def how_close(b: Ball) -> str:
    """How a finished match was won: "close", "easy" or "clear". Read from its last ball."""
    runs = b["score"]["need"] or 0
    if runs:  # the side that batted first won, by one run less than was still needed
        return "close" if runs <= 11 else "easy" if runs >= 31 else "clear"
    left, in_hand = b["score"]["ballsLeft"], 10 - b["score"]["wickets"]
    return "close" if left <= 6 or in_hand <= 2 else "easy" if left >= 12 and in_hand >= 6 else "clear"


def headline_fault(text: str, plain_text: str, options: dict[str, str], b: Ball) -> str:
    """What is wrong with the headline of an innings, or "". It may use the result and the highlights, and nothing else."""
    text = plain(text)
    low = text.lower()
    known = {w.lower() for w in re.findall(r"[A-Za-z]+", " ".join([plain_text, *options.values()]))}
    if (
        len(text) > 110
        or re.search(r"\d|\b(" + "|".join(WORDS) + r")\b", low)
        or BANNED.search(text)
        or FAMOUS.search(text)
    ):
        return "a number, or something nobody said"
    if name := next((w for w in re.findall(r"(?<!^)\b([A-Z][a-z]+)", text) if w.lower() not in known), None):
        return f"{name} is not in the highlights"
    if _COURSE.search(text):
        return "how the innings went is not among the facts"
    if _ELSEWHERE.search(text):
        return "nobody said anything about a tournament"
    won, lost, winner = _WINNING.search(text), _LOSING.search(text), b["result"] and b["result"].get("winner")
    if not b["result"]:
        return _half_way(low, b, bool(won or lost or _CLOSE.search(text)))
    if not winner:
        return "nobody won" if won or lost else ""
    return _after_the_match(text, bool(won), bool(lost), winner, b)


def _half_way(low: str, b: Ball, decided: bool) -> str:
    """After the first innings: a total to judge, but no winner and no chase yet."""
    runs, fielding = b["score"]["runs"], TEAMS[b["bowlingTeam"]].name.lower()
    if decided:
        return "nothing is decided yet"
    if re.search(rf"\b{fielding}(?: \w+)?? (?:bat|post|set|scor|mak|made|reach|pil|put up|finish|end|clos)\w*\b", low):
        return "the other side has batted"
    if (
        re.search(rf"\b{fielding}(?: \w+)?? (?:dominat|restrict|contain|strangl|chok|shin|stifl|tam|keep)\w*\b", low)
        and runs > PAR_SCORE - 5
    ):
        return f"{runs} is no triumph for the bowlers"
    if re.search(r"\bchas\w*|\bpursuit\b", low) and not re.search(r"\bset\w*\b.*\bchase\b|\bto chase\b", low):
        return "nobody has chased yet"
    if (_BIG_TOTAL.search(low) and runs < PAR_SCORE - 5) or (
        re.search(r"\bstrong total\b", low) and runs < PAR_SCORE - 15
    ):
        return f"{runs} is not a big total"
    return f"{runs} is not a small total" if _SMALL_TOTAL.search(low) and runs > PAR_SCORE - 25 else ""


def _after_the_match(text: str, won: bool, lost: bool, winner: str, b: Ball) -> str:
    chasers, low, how = b["battingTeam"], text.lower(), how_close(b)
    named = sorted(
        (low.find(TEAMS[c].name.lower()), c) for c in (chasers, b["bowlingTeam"]) if TEAMS[c].name.lower() in low
    )
    if named and (won or lost):
        subject = named[0][1]  # "India beat Australia", "Australia fall short against India": the first one does it
        if (subject == winner) != won:
            return "the other side won"
    if _CLOSE.search(text) and how != "close":
        return f"the win was {how}"
    if _EASY.search(text) and how == "close":
        return "the win was close"
    by = re.search(r"\bby (?:a few|some|several|a handful of|a couple of|many) (runs|wickets)\b", low)
    if by and (by[1] == "wickets") != (winner == chasers):
        return f"the win was not by {by[1]}"
    if re.search(r"\bdefend\w*", low) and winner == chasers:
        return "the winners chased"
    if (
        re.search(
            r"\bchas\w+ (?:it |them |that )?down\b|\bcomplet\w* (?:the|a|their) chase\b|\bsuccessful chase\b", low
        )
        and winner != chasers
    ):
        return "the chase failed"
    return ""
