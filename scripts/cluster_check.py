"""Two servers, one Redis, one database: is a fan on either of them equally well served?

    docker compose up -d --build --wait
    python scripts/cluster_check.py http://localhost:8000 http://localhost:8001 --stop "docker compose stop app-1"

With --stop, the first server is then taken away while fans watch on the second one.
"""

import argparse
import asyncio
import json
import subprocess
import time
import uuid

import httpx
import websockets


def socket(url: str, since: int | None = None) -> str:
    return url.replace("http", "ws", 1) + "/ws?matchId=demo" + (f"&since={since}" if since is not None else "")


async def balls(url: str, since: int, count: int, seen: dict[int, float] | None = None, limit: float = 60) -> list[int]:
    seqs = []
    async with asyncio.timeout(limit), websockets.connect(socket(url, since)) as ws:
        while len(seqs) < count:
            m = json.loads(await ws.recv())
            if m["type"] == "ball":
                seqs.append(m["seq"])
                if seen is not None:
                    seen[m["seq"]] = time.time()
    return seqs


async def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("first")
    a.add_argument("second")
    a.add_argument("--stop", help="command that stops the first server")
    o = a.parse_args()
    one, two = o.first.rstrip("/"), o.second.rstrip("/")
    async with httpx.AsyncClient(timeout=20) as http:
        last = min([(await http.get(u + "/api/matches/demo")).json()["match"]["lastSeq"] for u in (one, two)])
        ta, tb = {}, {}
        got = await asyncio.gather(balls(one, last, 6, ta), balls(two, last, 6, tb))
        assert got[0] == got[1] == list(range(last + 1, last + 7)), got
        apart = max(abs(ta[s] - tb[s]) for s in got[0][1:])
        assert apart < 0.5, apart
        print(f"ok   both servers show the same balls, at most {apart * 1000:.0f} ms apart")

        fan = (
            await http.post(
                one + "/api/auth/signup",
                json={"email": f"{uuid.uuid4().hex}@example.com", "password": "password123", "name": "Cluster check"},
            )
        ).json()
        auth = {"Authorization": f"Bearer {fan['token']}"}
        async with websockets.connect(socket(two)) as ws:
            codes = [
                (
                    await http.post(
                        (one, two)[i % 2] + "/api/matches/demo/chat", json={"text": f"hello {i}"}, headers=auth
                    )
                ).status_code
                for i in range(6)
            ]
            assert codes == [201] * 5 + [429], codes
            heard = set()
            async with asyncio.timeout(10):
                while len(heard) < 5:
                    m = json.loads(await ws.recv())
                    if m["type"] == "chat":
                        heard.add(m["message"]["text"])
        print("ok   chat crosses between the servers, and the limit of 5 messages is shared")

        if o.stop:
            last = (await http.get(two + "/api/matches/demo")).json()["match"]["lastSeq"]
            watching = asyncio.create_task(balls(two, last, 12, seen := {}))
            await asyncio.sleep(4)
            await asyncio.to_thread(subprocess.run, o.stop, shell=True, check=True)
            assert await watching == list(range(last + 1, last + 13))
            at = sorted(seen.values())
            print(
                f"ok   one server gone, the other carries on: no ball missing, longest wait {max(b - a for a, b in zip(at, at[1:], strict=False)):.1f} s"
            )


asyncio.run(main())
