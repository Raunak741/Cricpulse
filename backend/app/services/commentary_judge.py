"""A second opinion on the AI's lines, from a model that writes nothing and only says how likely something is.

The checks in commentary_checks.py find the mistakes that somebody has thought of, and a model makes new ones: "Callahan
hangs off the bat for a quiet single". On 25 December this one was right about the two worst of 50 lines that had passed
all checks, and doubted no other as much. If no answer comes in time, the checks alone decide.
"""

from __future__ import annotations

import logging
from typing import Any

from ..cricket.engine import Ball, plural
from ..cricket.squads import TEAMS
from .llm import llm

log = logging.getLogger("cricpulse.commentary")

ABOUT = """A cricket app shows what happened on a ball. Under it goes one line by a commentator who knows only that.
The line may praise, joke, exaggerate and use figures of speech. It may not invent facts, and it has to be natural English."""
ASKED: dict[str, tuple[str, str, str]] = {
    "invented": (
        "Does the line state something about this ball that does not fit what happened, or that nobody could know from it?",
        "It tells of another kind of shot, another place, a fielder, a speed, length, line or movement of the ball that does not fit, "
        "gives the bowler what the batter did or the other way round, or speaks of other balls or people.",
        "It fits what happened. An opinion, a feeling, praise, a joke or a figure of speech about it is fine.",
    ),
    "broken": (
        "Is the line clumsy, garbled or confusing English?",
        "A listener would stumble over it: wrong grammar, a phrase that does not belong there, or no clear meaning.",
        "A cricket commentator could say it like that on television.",
    ),
}


def _facts(b: Ball) -> str:
    """The same that the writer could know. Without the score, "New Zealand are 34/2" looked made up."""
    s, side, other = b["score"], TEAMS[b["battingTeam"]].name, TEAMS[b["bowlingTeam"]].name
    chase = f" and need {s['need']} from {plural(s['ballsLeft'], 'ball')}" if s["need"] else ""
    return (
        f"{b['bowler']} of {other} bowled to {b['batter']} of {side}: {b['text'].partition(', ')[2]}. "
        f"Now {side} are {s['runs']}/{s['wickets']}{chase}, {b['batter']} has {b['batterScore']['runs']} from "
        f"{plural(b['batterScore']['balls'], 'ball')}, and the over has cost {plural(b['overRuns'])}{', which was its last ball' if b['overEnd'] else ''}."
    )


# From this probability a line is not shown, and what the log and the page for testing say about it.
LIMITS = {
    "invented": (0.7, "a second AI thinks that this is made up"),
    "broken": (0.6, "a second AI stumbles over the English"),
}


def objection(doubt: dict[str, float]) -> str:
    return next((why for name, (limit, why) in LIMITS.items() if doubt[name] >= limit), "")


async def doubts(lines: dict[str, tuple[Ball, str]]) -> dict[str, dict[str, float]]:
    """How likely it is, from 0 to 1, that each line is "invented" or "broken". Empty if nobody could say in time."""
    judges = [e for e in llm.fast if e.decides]
    if not lines or not llm.ready(judges):
        return {}
    questions: dict[str, Any] = {
        f"{key}-{name}": {
            "type": "noul",
            "instructions": f"What happened: {_facts(b)}\nThe line: {line}\n{question}",
            "criteria": {"true_description": yes, "false_description": no},
        }
        for key, (b, line) in lines.items()
        for name, (question, yes, no) in ASKED.items()
    }
    out = await llm.ask_json("", None, use=judges, timeout=3, hedge=1, questions=(ABOUT, questions))
    scores = (out or {}).get("scores") or {}
    return {
        key: {name: scores[f"{key}-{name}"] for name in ASKED}
        for key in lines
        if all(f"{key}-{name}" in scores for name in ASKED)
    }
