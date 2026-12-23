"""Whole simulated matches with the server's own scorecards, for scorecard.test.ts to compare with."""

import json
import random
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / "backend"))
from app.cricket.engine import MatchState, points_for  # noqa: E402
from app.cricket.simulator import next_delivery  # noqa: E402
from app.cricket.squads import FIXTURES, TEAMS  # noqa: E402
from app.routers.matches import innings_card  # noqa: E402

rng, out = random.Random(2026), []
for n, stop in enumerate([400, 400, 400, 77, 150]):
    st, opens = MatchState(FIXTURES[n % 2], n + 1), []
    while not st.finished and len(st.balls) < stop:
        st, _ = st.play(next_delivery(st, rng), at=0)
        opens.append(st.open_over())
    keep = lambda b: {k: v for k, v in b.items() if k not in ("text", "at", "win")}
    out.append(
        {
            "balls": [keep(b) for b in st.balls],
            "open": opens,
            "innings": [innings_card(i) for i in st.innings],
            "names": {p.id: p.name for t in TEAMS.values() for p in t.players},
        }
    )
B = ("0-5", "6-10", "11+")
json.dump(
    {"matches": out, "points": [[a, b, points_for(a, b)] for a in B for b in B]},
    open(Path(__file__).with_name("fixture.json"), "w"),
    separators=(",", ":"),
)
