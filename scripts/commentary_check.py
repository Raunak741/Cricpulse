"""How good is the AI commentary on a running app?

    python scripts/commentary_check.py https://your-app [how many lines to print]

Fetches every ball the app still has, runs the project's own checks on the AI's lines, and prints some at random with
the facts of their ball. Read those yourself: checks only find the mistakes that somebody has thought of.
"""

import collections
import json
import random
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.commentary_checks import echoes, fault  # noqa: E402
from app.services.commentary_engine import MILESTONES, engine  # noqa: E402

OURS = [
    re.compile("^" + re.sub(r"\\\{\w+\\\}", ".+?", re.escape(t.text)) + "$") for m in MILESTONES for t in engine.bank[m]
]

url, wanted = sys.argv[1].rstrip("/"), int(sys.argv[2]) if len(sys.argv) > 2 else 40
sys.stdout.reconfigure(encoding="utf-8")


def get(path):
    return json.load(urllib.request.urlopen(url + path, timeout=90))


def own_words(text):
    """The AI's part of a line. The server puts milestones such as "Fifty for Nash!" behind it, and those are not the AI's."""
    said = re.split(r"(?<=[.!?]) ", text)
    while len(said) > 1 and (
        n := next((n for n in (1, 2, 3) if len(said) > n and any(r.match(" ".join(said[-n:])) for r in OURS)), 0)
    ):
        said = said[:-n]
    return " ".join(said)


balls = [
    b for m in get("/api/matches")["matches"] for b in get(f"/api/matches/{m['id']}/balls?since=1")["balls"][:-20]
]  # the newest are still waiting for the AI
lines = [b | {"own": own_words(b["commentary"])} for b in balls if b["commentarySource"] == "ai"]
faults = [w for b in lines if (w := fault(b["own"], b))]
print(
    f"{len(lines)} of {len(balls)} balls have an AI line; {sum(echoes(b['own'], b) for b in lines)} of those do little more than read out the score"
)
print(
    f"the checks find fault with {len(faults)}:",
    dict(
        collections.Counter(re.sub(r"^\S+ (is not (?:a number|in))", r"something \1", w.split(":")[0]) for w in faults)
    )
    or "nothing",
)
for b in random.sample(lines, min(wanted, len(lines))):
    s, bat = b["score"], b["batterScore"]
    print(
        f"\n{b['label']} innings {b['innings']}, {b['text']}\n   batter {bat['runs']} ({bat['balls']}), over {b['overRuns']}, {s['runs']}/{s['wickets']}"
        + (f", need {s['need']} from {s['ballsLeft']}" if s["need"] else "")
        + f"\n   AI: {b['commentary']}"
    )
