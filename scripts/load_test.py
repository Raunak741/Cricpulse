"""Fan-out and reconnect check against running servers.

    python scripts/load_test.py http://localhost:8000 --clients 50 --seconds 30
    python scripts/load_test.py http://localhost:8000 http://localhost:8001 --clients 2000 --processes 4

Every client must get every ball, in order, once, within 1 second. A fifth of the clients drop their
connection half way, stay away for 6 seconds and must be sent everything they missed.

With --from-start they all connect at once with since=0, so each needs hundreds of old balls first.
Several servers share the clients. One process can play about 1,000 fans before it becomes the slow part itself.
"""

import argparse
import asyncio
import json
import os
import random
import statistics
import time
from concurrent.futures import ProcessPoolExecutor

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


async def connect(address: str) -> websockets.ClientConnection:
    """Tries again when the door is crowded, as the app does."""
    for attempt in range(8):
        try:
            return await websockets.connect(address, open_timeout=30, max_queue=None)
        except OSError:
            await asyncio.sleep(random.uniform(0.1, 0.3) * 2**attempt)
    raise OSError(f"cannot connect to {address}")


async def fan(
    url: str, since: int, until: float, offset: float, drops: bool, start: float
) -> tuple[list[int], list[float], int, float | None]:
    """One client. Returns the balls it got, how late the live ones were, how many old ones it needed, and when it had caught up."""
    seqs, delays, missed, caught_up = [], [], 0, None
    away = start + (until - start) / 2 if drops else None
    while time.time() < until:
        last = seqs[-1] if seqs else since
        async with await connect(f"{url}/ws?matchId=demo&since={last}") as ws:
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
                        if m["seq"] == head and not drops:
                            caught_up = time.time() - start
                    else:
                        delays.append(time.time() * 1000 + offset - m["at"])
        if away:
            away = None
            await asyncio.sleep(6)
    return seqs, delays, missed, caught_up


def crowd(url: str, clients: int, since: int, start: float, seconds: float) -> list[tuple]:
    """So many fans of one server, in a process of their own."""

    async def go() -> list[tuple]:
        offset = await clock_offset(url)
        return await asyncio.gather(
            *(fan(url, since, start + seconds, offset, i % 5 == 0, start) for i in range(clients))
        )

    return asyncio.run(go())


async def newest(url: str) -> int:
    async with websockets.connect(f"{url}/ws?matchId=demo") as ws:
        return json.loads(await ws.recv())["lastSeq"]


def in_order(seqs: list[int], first: int | None) -> bool:
    """Every ball from the first on, once. `first` is None for whoever asked for the whole match."""
    first = first if first is not None else seqs[0] if seqs else 0
    return bool(seqs) and seqs == list(range(first, first + len(seqs)))


def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument("urls", nargs="+")
    a.add_argument("--clients", type=int, default=50)
    a.add_argument("--seconds", type=float, default=30)
    a.add_argument("--processes", type=int, default=1, help="to share the clients among")
    a.add_argument("--from-start", action="store_true", help="connect with since=0")
    o = a.parse_args()
    urls = [u.rstrip("/").replace("http", "ws", 1) for u in o.urls]
    processes = max(o.processes, len(urls))
    since = 0 if o.from_start else min(asyncio.run(newest(u)) for u in urls)
    shares = [o.clients // processes + (n < o.clients % processes) for n in range(processes)]
    start = time.time() + (2 if processes > 1 else 0)  # the processes need a moment to start
    with ProcessPoolExecutor(processes) as pool:
        jobs = [
            pool.submit(crowd, urls[n % len(urls)], share, since, start, o.seconds) for n, share in enumerate(shares)
        ]
        out = [f for job in jobs for f in job.result()]

    delays = sorted(d for _, ds, _, _ in out for d in ds)
    bad = sum(not in_order(seqs, None if o.from_start else since + 1) for seqs, *_ in out)
    pct = lambda p: delays[min(len(delays) - 1, int(len(delays) * p))]
    replayed, caught_up = sum(m for _, _, m, _ in out), [c for *_, c in out if c is not None]
    said = [
        f"{o.clients} clients on {len(urls)} server{'s' * (len(urls) > 1)}, {len(delays)} live deliveries, {replayed} old balls replayed",
        f"delay ms: median {statistics.median(delays):.0f}, p95 {pct(0.95):.0f}, p99 {pct(0.99):.0f}, max {delays[-1]:.0f}",
        f"clients with a gap, repeat or wrong order: {bad}",
    ]
    if o.from_start and caught_up:
        said.insert(
            1,
            f"caught up from the first ball: median {statistics.median(caught_up):.1f} s, slowest {max(caught_up):.1f} s",
        )
    ok = not bad and delays[-1] < 1000
    print("\n".join([*said, "PASS" if ok else "FAIL"]))
    if os.environ.get("GITHUB_ACTIONS"):  # on the page of the run, for everybody to see
        print(f"::notice title=Load test::{'%0A'.join(said)}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
