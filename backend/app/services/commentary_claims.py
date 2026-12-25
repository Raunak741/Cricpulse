"""What the words of a commentary line claim, and when that is true.

One row for each kind of claim: the words, the test of the ball, and the reason for the log. The words are looked for in
a line in which BATTER, BOWLER, OUT and FIELDER stand for the names. A row may be too strict now and then: a good line
that is refused costs a second try, a false one that is shown costs trust.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from ..cricket.squads import TEAMS

Ball = dict[str, Any]
Test = Callable[[Ball], bool]


def _any(*ways: str) -> re.Pattern[str]:
    """Any of these phrases, as whole words and in upper or lower case."""
    return re.compile(rf"\b(?:{'|'.join(ways)})\b", re.I)


# ---- tests of the ball ------------------------------------------------------------------
def _brings(runs: int) -> Test:
    return lambda b: b["runs"] == runs


def _says(words: str) -> Test:
    """The description that travels with the ball has one of these words."""
    return lambda b: bool(re.search(words, b["text"].partition(", ")[2], re.I))


def _six(b: Ball) -> bool:
    return bool(b["isSix"])


def _fair(b: Ball) -> bool:
    return not _says("wide|no-ball")(b)


def _never(_: Ball) -> bool:
    return False


def _overs(first: int, last: int) -> Test:
    return lambda b: first <= b["over"] <= last


def _rate(sign: int, *, required: bool) -> Test:
    """This ball moved the run rate, or the required one, up (1) or down (-1)."""

    def moved(b: Ball) -> bool:
        s, one = b["score"], int(_fair(b))
        if not required:
            by = s["runs"] / max(1, s["balls"]) - (s["runs"] - b["runs"]) / max(1, s["balls"] - one)
        elif s["need"] and s["ballsLeft"]:
            by = s["need"] / s["ballsLeft"] - (s["need"] + b["runs"]) / (s["ballsLeft"] + one)
        else:
            return False
        return by * sign > 0

    return moved


# ---- the claims -------------------------------------------------------------------------
QUICK = r"(?: (?:more|quick|easy|good|handy|useful|simple|hard-run))?"  # "two quick runs"
OF_THIS_BALL = r"(?! (?:off|from|in|have|came|come|conceded)\b)"  # and not "two runs off the over"
UP = r"(?:climb|ris|rose|goes up|creep\w* up|jump|mount|grow|grew|soar|shoot\w* up)\w*"
DOWN = r"(?:drop|fall|fell|eas|comes? down|goes down|dip|tumbl)\w*"
HARD = "smash|crunch|hammer|blast|thump|thrash|wallop|clobber|slash|punish|bludgeon|smok"

CLAIMS: tuple[tuple[re.Pattern[str], Test, str], ...] = (
    # how many runs came
    (
        _any(
            r"(?:brace|couple)(?! of (?!(?:\w+ )?(?:runs|more)\b))",
            "for two",
            rf"two{QUICK} runs{OF_THIS_BALL}",
            "back for (?:two|(?:a|the) second|more)",
            "two more(?! (?:overs|wickets|balls))",
        ),
        _brings(2),
        "it was not two runs",
    ),
    (
        _any("(?:runs?|ran|running|for|all) three", rf"three{QUICK} runs{OF_THIS_BALL}"),
        _brings(3),
        "it was not three runs",
    ),
    (_any(rf"four{QUICK} runs{OF_THIS_BALL}"), _brings(4), "it was not four runs"),
    (_any(rf"six{QUICK} runs{OF_THIS_BALL}"), _brings(6), "it was not six runs"),
    (
        _any(
            "(?<!waiting )for one(?! (?:more|side|ball|moment|day|last))",
            "(?:takes?|steals?|gets?|earns?) one(?! (?:of|more|on|back|to))",
            rf"(?<!than )one{QUICK} run{OF_THIS_BALL}",
            r"(?:takes?|gets?|finds?|steals?|picks? up|collects?|scampers?|earns?|adds?|costs?|gifts?|gives? away) (?:a|another)(?: (?!home)\w+)? run(?! out)",
            "cross(?:es)? for one",
        ),
        _brings(1),
        "it was not one run",
    ),
    (
        _any(
            "not a run",
            "no runs?(?! off the bat)",
            "(?<!not )(?:a|another) dot",
            "dot ball",
            "nothing (?:added|comes|doing)",
            "gives? (?:nothing away|away nothing)",
            "BATTER (?:can ?not|can't|is unable to) (?:get (?:it|that|one) away|score|find a (?:gap|run))",
            "keeps? BATTER quiet",
        ),
        _brings(0),
        "there were runs",
    ),
    # where it went, and how
    (
        _any(
            "(?<!on the )(?<!against the )(?<!before the )(?<!short of the )(?<!inside the )(?<!deserved the )(?<!rather than the )(?<!rather than the boundary )(?<!instead of the )(?:fence|ropes?|hoardings)",
            "(?:rac(?:es|ed|ing)|speeds?|screams?|rockets?) (?:away|off)",
            "all the way to",
        ),
        lambda b: b["runs"] >= 4,
        "it did not get that far",
    ),
    (
        _any(
            "rac(?:es|ed|ing) (?:away|off|along)",
            "along the (?:ground|carpet|turf|floor|grass)",
            "(?:one|two) bounces?",
        ),
        lambda b: not b["isSix"],
        "a six does not touch the ground",
    ),
    (
        _any(
            r"clear\w* (?:the |those )?(?:ropes?|fence|boundary)",
            "over the (?:ropes?|fence)",
            r"into (?:the )?(?:stands|crowd|orbit|(?:night )?sky|\w+ tier)",
            "in the stands",
            "rafters",
            "(?:parking lot|car park)",
            "out of the (?:ground|park|stadium)",
            "maximum",
        ),
        _six,
        "it was no six",
    ),
    (
        _any(r"loft\w*", "(?:lift(?:s|ed)|chip(?:s|ped)) (?:it|that|this|one)", "in the air", "aerial", "up and over"),
        lambda b: _six(b) or _says(r"lofted|\bc (?:&|\w)")(b),
        "nobody said it was in the air",
    ),
    (
        _any("down the (?:track|pitch)", r"switch.?hit\w*", "reverse", "helicopter", r"(?:scoop|paddl)\w*"),
        _says(r"\bst \w+ b "),  # stumped
        "nobody said how he played it",
    ),
    (
        _any("off (?:his|the) (?:pads?|hips?|toes|legs)"),
        _says("fine leg|square leg|midwicket|leg bye"),
        "it did not come off his pads",
    ),
    (
        _any("(?:finds?|picks? out|straight to) (?:the|a) (?:[a-z-]+ )?(?:fielder|man)"),
        lambda b: b["runs"] <= 1,
        "it got past the fielder",
    ),
    (
        _any("throws? (?:down|in)", "the throw", "direct hit", "slid(?:es?|ing)"),
        _says("run out"),
        "nobody said anything about the fielding",
    ),
    (
        _any(rf"(?:{HARD})(?:es|s|ed|ing)?", "crack(?:s|ed)", "carv(?:es|ed)"),
        lambda b: (b["batRuns"] >= 2 or _says("no-ball")(b)) and not _says("edged")(b),
        "nobody hit that hard",
    ),
    (
        _any(
            "tim(?:es|ed) (?:it|that)",
            "to perfection",
            "guid(?:es|ed)",
            "plac(?:es|ed) (?:it|that)",
            r"with (?:\w+ )?(?:control|precision|finesse|timing)",
            "on purpose",
            r"caress\w*",
        ),
        lambda b: not _says("edged")(b),
        "an edge is no fine shot",
    ),
    (_any("free.hit"), _says("free hit"), "there is no free hit"),
    (_any("leg.?byes?"), _says("leg bye"), "it was no leg bye"),
    (
        _any("no runs? to (?:his|their) name", "yet to (?:score|get off the mark)"),
        lambda b: b["batterScore"]["runs"] == 0,
        "that batter has runs",
    ),
    (
        _any(
            r"(?:fielders?|fielding side|field) (?:\w+ )?(?:scrambl|div|struggl|panick?|dizz)\w*",
            "misses nothing",
            r"miss(?:es|ed)? (?:from|by) BOWLER",
            r"tackl\w+",
        ),
        _never,
        "nobody said anything of the kind",
    ),
    (_any("(?:this|that|the) (?:set|sequence)(?! of)"), _never, "that is called an over"),
    (
        _any(
            "nip(?:s|ped)? (?:away|back|in)",
            r"(?:lovely|nice|good|great|late|beautiful) shape",
            r"shap(?:es|ed|ing) (?:away|in|back)",
            "jag(?:s|ged)",
            r"deviat\w+",
        ),
        _never,
        "nobody said how the ball moved",
    ),
    (
        _any("(?:poor|sloppy|lazy|slow|careless) (?:work|fielding|effort|throw)"),
        _says("bye|wide"),
        "nobody said anything about the fielding",
    ),
    (
        _any("BATTER (?:dances|glides|flies|sails|soars|rockets) (?:past|over|through)"),
        _never,
        "that was the ball, not the batter",
    ),
    (_any("chaos", "disarray"), lambda b: b["isWicket"], "nobody said anything of the kind"),
    # what the freer voice of 25 December made up
    (
        _any(
            "(?:hits?|hitting|goes|strikes?|struck) (?:(?:it|that|this|one) )?(?:very |really |so |too )?hard",
            r"(?:raw|sheer|brute|pure|real|full) power",
            "powerful(?:ly)?",
            "(?:brute|full) force",
        ),
        lambda b: not _says("defended|blocked|pushed|dabbed|tucked|nudged|glanced|guided|worked|dug|beaten|edged")(b),
        "a soft shot was played",
    ),
    (
        _any(
            "(?:the|some|any|more|enough|that) (?:width|room)", "width", "outside off", "wide of off", "off.stump line"
        ),
        _says("cut|cover|point|third man|off stump|wide"),
        "that ball was not on the off side",
    ),
    (
        _any(
            "(?:too|a bit|a little|slightly) straight",
            "(?:on|at|into|onto) (?:the|his) (?:pads|legs|hip)",
            "leg.stump line",
        ),
        _says("fine leg|square leg|midwicket|leg bye|long-on|cow corner"),
        "that ball was not on the leg side",
    ),
    (
        _any("safe (?:pair of )?hands", r"(?:into|straight to|right to) (?:[\w']+ ){0,3}(?:hands|palms)"),
        _says(r"\bc (?:&|\w)"),
        "nobody took a catch",
    ),
    (
        _any(
            "(?:bit|touch|slice|stroke|piece|dose) of (?:good |real )?(?:luck|fortune)",
            "(?:gets?|got) lucky",
            "lucky (?:break|escape|runs?|boundary|four)",
            "fortune favou?rs",
        ),
        _says("edged|beaten|bye|wide|no-ball|run out"),
        "nobody said it was luck",
    ),
    (
        _any(
            "new bowler",
            "welcomed? to the attack",
            "change of (?:bowling|bowler)",
            "bowling change",
            "(?:back )?into the attack",
            "fans",
            "supporters",
            "the dug.?out",
            "dressing room",
            "coach(?:es)?",
            "hit(?:s|ting)? the (?:pitch|deck)",
            r"(?:walks|walking|moves|moving|shuffles|shuffling|steps|stepping) (?:across|around|outside|away)",
        ),
        _never,
        "nobody said anything of the kind",
    ),
    # how the bowler did
    (
        _any(
            r"BOWLER (?:\w+ )?(?:keeps?|keeping) (?:it|things|him|BATTER) (?:\w+ )?(?:tight|honest|tidy|quiet)",
            r"BOWLER (?:\w+ )?(?:(?:stays?|remains?) (?:disciplined|tight)|is (?:on the money|spot on))",
            r"BOWLER (?:\w+ )?(?:finds?|hits?|nails?|holds?) (?:his|the|a|some) (?:\w+ )?(?:line|length|rhythm|mark|spot|target)",
            "good (?:ball|delivery)",
            "(?:bowls|delivers) a (?:good|great|lovely|beautiful) one",
        ),
        lambda b: b["batRuns"] < 4 and _fair(b),
        "that was no good ball",
    ),
    (_any("(?:legal|legitimate|fair) (?:ball|delivery)"), _fair, "it was no fair ball"),
    (
        _any(r"BOWLER (?:\w+ )?(?:celebrat(?:es|ed)|roars?|is (?:pumped|jubilant|ecstatic))"),
        lambda b: b["isWicket"],
        "there is nothing to celebrate",
    ),
    (_any("(?:tight|tidy|quiet|cheap|economical) over"), lambda b: b["overRuns"] <= 8, "the over was not that good"),
    (
        _any("(?:expensive|costly|big|huge|wild|bumper|leaky) over"),
        lambda b: b["overRuns"] >= 9,
        "the over was not that bad",
    ),
    (_any("strik(?:es|ing) early"), lambda b: b["isWicket"], "nobody struck"),
    (_any("keep(?:s|ing)? (?:up )?the pressure"), _fair, "that let the pressure off"),
    (_any(r"\d+ (?:runs? )?(?:in total|in all)"), lambda b: b["overEnd"], "the over is not finished"),
    # where in the innings
    (_any("power.?play"), _overs(1, 6), "the powerplay is over"),
    (_any("middle overs"), _overs(7, 15), "these are not the middle overs"),
    (
        _any(
            "at the death", "death overs?", "slog overs?", "(?:final|closing|last few|dying) (?:overs|stages|moments)"
        ),
        _overs(16, 20),
        "it is not that late",
    ),
    (_any("(?:final|last) over(?! (?:went|was|cost))"), _overs(20, 20), "it is not the last over"),
    (
        _any("(?:final|last) ball of the (?:innings|match|game|chase)"),
        lambda b: bool(b["inningsEnd"]),
        "it was not the last ball",
    ),
    # the rates
    (_any(rf"(?:required|asking) (?:run )?rate (?:\w+ )?{UP}"), _rate(1, required=True), "the required rate went down"),
    (
        _any(rf"(?:required|asking) (?:run )?rate (?:\w+ )?{DOWN}"),
        _rate(-1, required=True),
        "the required rate went up",
    ),
    (_any(rf"(?<!required )(?<!asking )run rate (?:\w+ )?{UP}"), _rate(1, required=False), "the run rate went down"),
    (_any(rf"(?<!required )(?<!asking )run rate (?:\w+ )?{DOWN}"), _rate(-1, required=False), "the run rate went up"),
    # the score moved
    (
        _any(
            r"(?:brings?|bringing|takes?|taking|moves?|moving|lifts?|lifting|push(?:es)?|carr(?:y|ies)) (?:the )?\w+ (?:up |on )?to \d+/\d+"
        ),
        lambda b: b["runs"] > 0 or b["isWicket"],
        "the score has not moved",
    ),
    (
        _any(r"BATTER (?:\w+ )?(?:\w+ )?(?:moves?|goes|climbs|races|advances|jumps) (?:on |up )?to \d+"),
        lambda b: b["batRuns"] > 0,
        "that batter has as many as before",
    ),
    # who made the runs
    (
        _any(
            r"BATTER (?:\w+ )?(?:adds?|gets? (?:a|one)(?! free)|works? (?:it|that|the ball)|takes? (?:a|one))",
            r"BATTER (?:\w+ )?(?:scores?|picks? up|collects?|earns?|is off the mark)",
        ),
        lambda b: b["batRuns"] > 0 or not _says("wide|no-ball|bye")(b),
        "those runs are nobody's",
    ),
)
# "Nash has hit 9 off this over", when 9 is what the over cost, whoever hit them
_SAID_OF_THE_OVER = re.compile(
    r"\bBATTER (?:has |have )?(?:hit|smashed|taken|scored|plundered|made) (\d+)\b[^.!?]*\bover\b|"
    r"\b(\d+) runs from BATTER\b[^.!?]*\bover\b"
)

# ---- how a side is doing ------------------------------------------------------------------
# The words, and the least chance that the win model has to give a side for them.
DOING_WELL = (
    (_any("sit(?:s|ting)? pretty"), 50),
    (
        _any(
            r"cruis\w+",
            "coast(?:s|ing)",
            r"romp\w*",
            "stroll(?:s|ing)",
            r"in (?:\w+ )?control of (?:this|the)",
            "home and dry",
            "walk in the park",
            "running away with",
            "winning this",
        ),
        55,
    ),
)
DOING_BADLY = _any(
    "miracle",
    "slipping away",
    "running out of (?:time|balls)",
    "mountain to climb",
    "uphill",
    "hopeless",
    "out of reach",
    "(?:deep|serious|real|big) trouble",
    "reeling",
)
AT_MOST = 45


def _side(sentence: str, b: Ball) -> str | None:
    """The side a sentence speaks of: the one it names, or the one batting, unless it is about a player."""
    named = [c for c in b["win"] if re.search(rf"\b{TEAMS[c].name}\b", sentence)]
    if named or re.search("BATTER|BOWLER", sentence):
        return named[0] if len(named) == 1 else None
    return str(b["battingTeam"])


def _standing(sentence: str, b: Ball) -> str:
    if side := _side(sentence, b):
        if any(words.search(sentence) and b["win"][side] < least for words, least in DOING_WELL):
            return "that side is not doing so well"
        if DOING_BADLY.search(sentence) and b["win"][side] > AT_MOST:
            return "that side is not doing so badly"
    chases = r"(?: (?:are|still|now|also))* (?:need|chas|requir|want \d|(?:cruis|coast)\w+ in (?:this|the|their) chase)"
    if b["score"]["need"] and re.search(rf"\b{TEAMS[b['bowlingTeam']].name}\b{chases}", sentence):
        return "the other side is chasing"
    return ""


_PAST = re.compile(r"\b(?:past|beyond|pass(?:es|ed)) (?:the |a |his )?(\d+|fifty|hundred)\b", re.I)
_WORDS = {"fifty": 50, "hundred": 100}


def false_claim(line: str, b: Ball) -> str:
    """The first claim in a line (names already replaced by roles) that this ball does not bear out, or ""."""
    for words, true, why in CLAIMS:
        if (m := words.search(line)) and not true(b):
            return f"{why}: {m[0]!r}"
    if m := _PAST.search(line):
        mark = _WORDS.get(m[1].lower()) or int(m[1])
        if mark in (b["score"]["runs"], b["batterScore"]["runs"]):
            return "it was reached, not passed"
    if (m := _SAID_OF_THE_OVER.search(line)) and int(m[1] or m[2]) != b["batRuns"]:
        return "nobody said who made the runs of the over"
    return next((why for s in re.split(r"(?<=[.!?]) ", line) if (why := _standing(s, b))), "")
