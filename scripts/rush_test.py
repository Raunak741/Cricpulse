"""Fifty people who do everything at once, on a weak server.

    python scripts/rush_test.py http://localhost:8000 [--starting]

While 50 clients watch, ten of whom lose their connection again and again, 50 people sign up at the same moment, log in,
predict the next over, chat and ask. Every ball still has to reach everybody in order, once and within a second. Nobody
may get a second prediction, and the points have to be right. It is written from the text of the assignment alone, the
way its examiner might test.

On GitHub it runs against one container with 0.15 of a processor and 512 MB, like Render's free plan. With --starting it
also says how long the server took to give its first answer.

It signs up with addresses at example.com and deletes these accounts afterwards. It talks in the public chat, so do not
run it on a site with real fans.
"""

import argparse
import asyncio
import json
import os
import statistics
import time
import uuid
from collections import defaultdict

import httpx
import websockets

FANS, SHAKY = 50, 10  # and how many of the watchers keep losing their connection
BUCKETS = ("0-5", "6-10", "11+")
RUN = uuid.uuid4().hex[:8]


class Watchers:
    """Fifty open pages. They note every ball, how late it came, and whether one was missing."""

    def __init__(self, url: str, since: int):
        self.url, self.since = url.replace("http", "ws", 1), since
        self.balls: dict[int, dict] = {}
        self.delays: list[float] = []
        self.wrong: list[str] = []
        self.heard: dict[str, list[float]] = defaultdict(list)  # chat message -> when it arrived
        self.over = asyncio.Event()

    async def one(self, n: int) -> None:
        last = self.since
        while not self.over.is_set():
            async with websockets.connect(f"{self.url}/ws?matchId=demo&since={last}", open_timeout=60) as ws:
                leaves = time.time() + (8 if n < SHAKY else 1e9)
                while not self.over.is_set() and time.time() < leaves:
                    try:
                        m = json.loads(await asyncio.wait_for(ws.recv(), 0.5))
                    except TimeoutError:
                        continue
                    if m["type"] == "ball":
                        if m["seq"] != last + 1:
                            self.wrong.append(f"client {n}: {m['seq']} after {last}")
                        last = m["seq"]
                        self.balls[last] = m
                        if n >= SHAKY:  # what the others missed is old when it comes
                            self.delays.append(time.time() - m["at"] / 1000)
                    elif m["type"] == "chat":
                        self.heard[m["message"]["text"]].append(time.time())
            if n < SHAKY:
                await asyncio.sleep(4)

    @property
    def newest(self) -> dict:
        return self.balls[max(self.balls)]


class Report:
    def __init__(self) -> None:
        self.lines, self.failed = [], 0

    def add(self, what: str, good: bool, more: str = "") -> None:
        self.failed += not good
        self.lines.append(f"{'ok  ' if good else 'FAIL'} {what}{': ' * bool(more)}{more}")
        print(self.lines[-1], flush=True)


def spread(seconds: list[float]) -> str:
    return f"median {statistics.median(seconds):.2f} s, slowest {max(seconds):.2f} s"


async def together(calls: list) -> tuple[list[httpx.Response], str]:
    """All of these at the same moment. Returns the answers, and how long people waited for them."""

    async def timed(call):
        began = time.time()
        return await call, time.time() - began

    out = await asyncio.gather(*(timed(c) for c in calls))
    return [r for r, _ in out], spread([s for _, s in out])


async def visit(http: httpx.AsyncClient, w: Watchers, say: Report) -> None:
    people = [{"email": f"rush{n}-{RUN}@example.com", "password": "password123"} for n in range(FANS)]
    before = len(w.delays)
    got, waited = await together(
        [http.post("/api/auth/signup", json=p | {"name": f"Rush {n}"}) for n, p in enumerate(people)]
    )
    say.add("50 people sign up at the same moment", all(r.status_code == 201 for r in got), waited)
    got, waited = await together([http.post("/api/auth/login", json=p) for p in people])
    say.add("and log in", all(r.status_code == 200 for r in got), waited)
    say.add("the balls during that rush", max(w.delays[before:]) < 1, spread(w.delays[before:]))
    me = [{"Authorization": f"Bearer {r.json()['token']}"} for r in got]

    while not (w.newest["ball"] == 1 and w.newest["over"] < 19):  # with time left before the next over
        await asyncio.sleep(0.1)
    innings, over = w.newest["innings"], w.newest["over"] + 1
    guess = lambda n: {"innings": innings, "over": over, "bucket": BUCKETS[n % 3]}
    got, waited = await together(
        [http.post("/api/matches/demo/predictions", json=guess(n), headers=me[n]) for n in range(FANS)]
    )
    say.add("everybody predicts the next over", all(r.status_code == 201 for r in got), waited)
    got, _ = await together(
        [http.post("/api/matches/demo/predictions", json=guess(n + 1), headers=me[n]) for n in range(FANS)]
    )
    say.add("nobody gets a second prediction", all(r.status_code == 409 for r in got))

    text, sent = f"What a match {RUN}", time.time()
    r = await http.post("/api/matches/demo/chat", json={"text": text}, headers=me[0])
    await asyncio.sleep(1)
    heard = w.heard[text]
    say.add(
        "a chat message reaches everybody who is connected",
        r.status_code == 201 and len(heard) >= FANS - SHAKY,
        f"slowest after {max(heard, default=sent + 99) - sent:.2f} s",
    )
    codes = [
        (await http.post("/api/matches/demo/chat", json={"text": f"{n} {RUN}"}, headers=me[1])).status_code
        for n in range(6)
    ]
    say.add("five messages, then 429", codes == [201] * 5 + [429], str(codes))
    r = await http.post("/api/matches/demo/chat", json={"text": "you are a stupid idiot"}, headers=me[2])
    say.add("abuse gets 422", r.status_code == 422)
    got, waited = await together(
        [
            http.post("/api/matches/demo/ask", json={"question": "Who is the top scorer?"}, headers=me[n])
            for n in range(20)
        ]
    )
    say.add("20 people ask at the same moment", all(r.json()["answered"] for r in got), waited)

    mine = lambda: [b for b in w.balls.values() if (b["innings"], b["over"]) == (innings, over)]
    while not any(b["overEnd"] for b in mine()):
        await asyncio.sleep(0.2)
    await asyncio.sleep(0.5)
    runs = sum(b["runs"] for b in mine())
    right = 0 if runs <= 5 else 1 if runs <= 10 else 2
    rows = (await http.get("/api/matches/demo/leaderboard?limit=200")).json()["leaderboard"]
    table = {r["name"]: r["points"] for r in rows}
    want = {f"Rush {n}": (10, 3, 0)[abs(n % 3 - right)] for n in range(FANS)}
    say.add(f"the points are right, for an over of {runs} runs", want.items() <= table.items())
    for n, p in enumerate(people):
        await http.post("/api/auth/delete-account", json={"password": p["password"]}, headers=me[n])


async def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument("url")
    a.add_argument("--starting", action="store_true", help="wait for a server that has only just been started")
    o = a.parse_args()
    say, began = Report(), time.time()
    async with httpx.AsyncClient(base_url=o.url.rstrip("/"), timeout=60) as http:
        while o.starting:
            try:
                o.starting = (await http.get("/api/health", timeout=5)).status_code != 200
            except httpx.HTTPError:
                await asyncio.sleep(0.5)
        if time.time() - began > 1:
            say.add("the server is up", True, f"{time.time() - began:.0f} s after its start")
        w = Watchers(o.url.rstrip("/"), (await http.get("/api/matches/demo")).json()["match"]["lastSeq"])
        watching = [asyncio.create_task(w.one(n)) for n in range(FANS)]
        while len(w.delays) < FANS:
            await asyncio.sleep(0.2)
        await visit(http, w, say)
        w.over.set()
        await asyncio.gather(*watching)
    say.add("every ball to every client within a second", max(w.delays) < 1, spread(w.delays))
    say.add("in order, once, also after a lost connection", not w.wrong, "; ".join(w.wrong[:3]))
    print("FAIL" if say.failed else "PASS")
    if os.environ.get("GITHUB_ACTIONS"):  # on the page of the run, for everybody to see
        print(f"::notice title=A rush on a weak server::{'%0A'.join(say.lines)}")
    return 1 if say.failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
