"""Every template is true of every ball it fits, by the same checks that police the AI's lines.

The slowest test there is, so it has a file of its own: the files run side by side."""

import random

from app.cricket.engine import MatchState
from app.cricket.simulator import next_delivery
from app.cricket.squads import FIXTURES
from app.services import commentary_checks as checks
from app.services import commentary_engine as ce

BANK = ce.load_bank()


def test_every_line_that_could_be_said_is_true_of_its_ball(monkeypatch):
    """All the templates that fit each ball, and not just the one that is picked."""
    facts, checked = checks.ball_facts, set()
    monkeypatch.setattr(checks, "ball_facts", lambda b: {**facts(b), "partner": b["nonStriker"]})
    for seed in range(6):
        st, rng = MatchState(FIXTURES[seed % 2], seed + 1), random.Random(seed)
        while not st.finished:
            st, b = st.play(next_delivery(st, rng), at=0)
            r = ce.read(b, st.balls)
            for t in BANK[r.event]:
                if t.tag in r.tags and (t.fields & ce.NUMBERS) <= r.values.keys():
                    text = ce._render(t, r.values)
                    why = checks.fault(text, b)
                    assert not why, f"{t.id} ({t.tag}): {text!r} for {b['text']!r}: {why}"
                    checked.add(t.id)
    assert len(checked) > 250
