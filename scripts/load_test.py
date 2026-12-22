"""Fan-out and reconnect check against any running server.

    python scripts/load_test.py http://localhost:8000 --clients 50 --seconds 30

Every client must get every ball, in order, once, within 1 second. A fifth of the clients drop their
connection half way, stay away for 6 seconds and must be sent everything they missed.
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


async def fan(url: str, since: int, until: float, offset: float, drops: bool, start: float) -> tuple[list[int], list[float], int]:
    seqs, delays, missed = [], [], 0
    away = start + (until - start) / 2 if drops else None
    while time.time() < until:
        last = seqs[-1] if seqs else since
        async with websockets.connect(f"{url}/ws?matchId=demo&since={last}", open_timeout=20) as ws:
            head = None
            while True:
                stop = away if away else until
                try:
                    m = json.loads(await asyncio.wait_for(ws.recv(), max(0.01, stop - time.time())))
                except asyncio.TimeoutError:
                    break
                if m["type"] == "hello":
                    head = m["lastSeq"]
                if m["type"] == "ball":
                    seqs.append(m["seq"])
                    if m["seq"] <= head:
                        missed += len(seqs) > 1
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
    o = a.parse_args()
    url = o.url.rstrip("/").replace("http", "ws", 1)
    offset = await clock_offset(url)
    async with websockets.connect(f"{url}/ws?matchId=demo") as ws:
        since = json.loads(await ws.recv())["lastSeq"]
    start = time.time()
    out = await asyncio.gather(*(fan(url, since, start + o.seconds, offset, i % 5 == 0, start) for i in range(o.clients)))
    delays = sorted(d for _, ds, _ in out for d in ds)
    end = min(s[-1] for s, _, _ in out if s)
    bad = [i for i, (s, _, _) in enumerate(out) if s != list(range(since + 1, since + 1 + len(s))) or not s]
    pct = lambda p: delays[min(len(delays) - 1, int(len(delays) * p))]
    print(f"clients {o.clients}, balls {end - since}, live deliveries {len(delays)}, balls replayed after reconnect {sum(m for *_, m in out)}")
    print(f"delay ms: median {statistics.median(delays):.0f}, p95 {pct(.95):.0f}, p99 {pct(.99):.0f}, max {delays[-1]:.0f}")
    print(f"clients with a gap, repeat or wrong order: {len(bad)}")
    ok = not bad and delays[-1] < 1000
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


raise SystemExit(asyncio.run(main()))
