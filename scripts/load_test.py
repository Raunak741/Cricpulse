"""Fan-out and reconnect check against any running server.

    python scripts/load_test.py http://localhost:8000 --clients 50 --seconds 30

Every client must get every ball, in order, once, within 1 second. A fifth of the clients drop their
connection half way, stay away for 6 seconds and must be sent everything they missed.

With --from-start they all connect at once with since=0, so each needs hundreds of old balls first.
"""

import argparse
import asyncio
import json
import statistics
import time

import websockets


async def clock_offset(url: str) -> float:
    """Server clock minus ours, in ms, from the quickest of a few round trips."""
    best = (1e9, 0.0)
    async with websockets.connect(f"{url}/ws?matchId=demo") as ws:
        for _ in range(8):
            t = time.time() * 1000
            await ws.send(json.dumps({"type": "ping", "t": t}))
            while (m := json.loads(await ws.recv()))["type"] != "pong":
                pass
            trip = time.time() * 1000 - t
            best = min(best, (trip, m["serverTime"] - (t + trip / 2)))
    return best[1]


async def fan(
    url: str, since: int, until: float, offset: float, drops: bool, start: float, caught_up: list[float]
) -> tuple[list[int], list[float], int]:
    seqs, delays, missed = [], [], 0
    away = start + (until - start) / 2 if drops else None
    while time.time() < until:
        last = seqs[-1] if seqs else since
        async with websockets.connect(f"{url}/ws?matchId=demo&since={last}", open_timeout=30, max_queue=None) as ws:
            head = None
            while True:
                stop = away if away else until
                try:
                    m = json.loads(await asyncio.wait_for(ws.recv(), max(0.01, stop - time.time())))
                except TimeoutError:
                    break
                if m["type"] == "hello":
                    head = m["lastSeq"]
                if m["type"] == "ball":
                    seqs.append(m["seq"])
                    if m["seq"] <= head:
                        missed += 1
                        if m["seq"] == head and not drops and len(caught_up) < 10_000:
                            caught_up.append(time.time() - start)
                    else:
                        delays.append(time.time() * 1000 + offset - m["at"])
        if away:
            away = None
            await asyncio.sleep(6)
    return seqs, delays, missed


async def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument("url")
    a.add_argument("--clients", type=int, default=50)
    a.add_argument("--seconds", type=float, default=30)
    a.add_argument("--from-start", action="store_true", help="connect with since=0")
    o = a.parse_args()
    url = o.url.rstrip("/").replace("http", "ws", 1)
    offset = await clock_offset(url)
    async with websockets.connect(f"{url}/ws?matchId=demo") as ws:
        since = json.loads(await ws.recv())["lastSeq"]
    if o.from_start:
        since = 0
    start, caught_up = time.time(), []
    out = await asyncio.gather(
        *(fan(url, since, start + o.seconds, offset, i % 5 == 0, start, caught_up) for i in range(o.clients))
    )
    delays = sorted(d for _, ds, _ in out for d in ds)
    end, first = min(s[-1] for s, _, _ in out if s), out[0][0][0] if o.from_start else since + 1
    bad = [
        i
        for i, (s, _, _) in enumerate(out)
        if s != list(range(s[0] if o.from_start and s else first, (s[0] if o.from_start and s else first) + len(s)))
        or not s
    ]
    pct = lambda p: delays[min(len(delays) - 1, int(len(delays) * p))]
    print(
        f"clients {o.clients}, balls {end - first + 1}, live deliveries {len(delays)}, old balls replayed {sum(m for *_, m in out)}"
    )
    if o.from_start and caught_up:
        print(
            f"caught up from the first ball: median {statistics.median(caught_up):.1f} s, slowest {max(caught_up):.1f} s"
        )
    print(
        f"delay ms: median {statistics.median(delays):.0f}, p95 {pct(0.95):.0f}, p99 {pct(0.99):.0f}, max {delays[-1]:.0f}"
    )
    print(f"clients with a gap, repeat or wrong order: {len(bad)}")
    ok = not bad and delays[-1] < 1000
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


raise SystemExit(asyncio.run(main()))
