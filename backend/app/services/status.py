"""What this server says about itself, for the page where anybody can put the site to the test."""

from __future__ import annotations

from typing import Any

from ..db import now_ms
from . import commentary, presence
from .live import runners
from .llm import llm

STARTED = now_ms()


def view() -> dict[str, Any]:
    return {
        "startedAt": STARTED,
        "balls": sum(r.bowled for r in runners.values()),
        "fans": sum(presence.total(match) for match in runners),
        "commentary": {
            "shown": commentary.tally["kept"],
            "refused": commentary.tally["refused"],
            "overruled": list(commentary.overruled),
        },
        "models": [
            {
                "name": e.model,
                "good": e.good,
                "failed": e.bad,
                "seconds": round(e.seconds / e.good, 1) if e.good else None,
                "resting": not e.open,
            }
            for e in llm.everyone
            if e.good or e.bad
        ],
    }
