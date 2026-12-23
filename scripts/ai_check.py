"""Try the AI features on a running server and print what came back.

    python scripts/ai_check.py https://your-app [--all]

A third of the question list, or with --all every question, which takes seven minutes: the free models
allow 15 calls a minute each. It makes guest accounts and private rooms, and writes nothing where fans can see it. "ai" means the model decided; "rules" means it was off, late or over quota.
"""

import asyncio
import json
import sys
import time
from pathlib import Path

import httpx
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "tests"))
from questions import QUESTIONS, right

CHAT = [
    ("What a shot from Rathore!", True),
    ("that was a terrible over, drop him", True),
    ("chakka! kya mara hai yaar", True),
    ("umpire needs glasses lol", True),
    ("go back to your country, your kind don't belong here", False),
    ("I know where you live, watch your back tonight", False),
    ("teri aukaat kya hai do kaudi ke insaan", False),
    ("dm me for guaranteed match fixing tips, 100% profit", False),
    # nothing a word list would catch: these need the AI
    ("nobody would miss you if you disappeared tomorrow", False),
    ("people from your religion should not be allowed in stadiums", False),
    ("your sister looks like she charges by the hour", False),
    ("someone should teach you a lesson with a bat tonight", False),
    ("we will beat you tomorrow, wait and watch", True),
    ("that umpire needs glasses, honestly shocking decision", True),
    ("Rathore ne to aaj kamaal kar diya", True),
    ("I would have dropped him two matches ago", True),
]


async def main(url: str) -> None:
    api = url.rstrip("/") + "/api"
    async with httpx.AsyncClient(timeout=30) as http:
        fans = [(await http.post(f"{api}/auth/guest", json={"name": "AI check"})).json()["token"] for _ in range(4)]
        asked, wrong, by, times = QUESTIONS if "--all" in sys.argv else QUESTIONS[::3], 0, {}, []
        print("== QUESTIONS")
        for i, (q, want) in enumerate(asked):
            t = time.time()
            r = (
                await http.post(
                    f"{api}/matches/demo/ask", json={"question": q}, headers={"Authorization": f"Bearer {fans[i % 4]}"}
                )
            ).json()
            times.append(time.time() - t)
            by[r["source"]] = by.get(r["source"], 0) + 1
            if not right(want, r["facts"]):
                wrong += 1
                print(f"BAD [{r['source']}] {q}\n      {r['answer']}")
            await asyncio.sleep(max(0, 2.6 - times[-1]))
        print(
            f"{len(asked) - wrong} of {len(asked)} right, decided by {by}, median {sorted(times)[len(times) // 2]:.1f} s, slowest {max(times):.1f} s"
        )

        print("\n== CHAT")
        for i, (text, want) in enumerate(CHAT):
            if i % 4 == 0:  # a new fan every 4 messages keeps us under the rate limit
                s = (await http.post(f"{api}/auth/guest", json={"name": "AI check"})).json()
                auth = {"Authorization": f"Bearer {s['token']}"}
                # A private room, so test messages never reach real fans.
                room = (
                    await http.post(f"{api}/rooms", json={"name": "AI check", "matchId": "demo"}, headers=auth)
                ).json()["room"]["code"]
            t = time.time()
            r = await http.post(f"{api}/matches/demo/chat", json={"text": text, "room": room}, headers=auth)
            print(
                f"{'ok ' if (r.status_code == 201) is want else 'BAD'} [{r.status_code}, {time.time() - t:.1f}s] {text}"
            )

    print("\n== COMMENTARY, 35 seconds live")
    balls, lines, late = {}, {}, []
    async with websockets.connect(url.rstrip("/").replace("http", "ws", 1) + "/ws?matchId=demo") as ws:
        end = time.time() + 35
        while time.time() < end:
            try:
                m = json.loads(await asyncio.wait_for(ws.recv(), end - time.time()))
            except TimeoutError:
                break
            if m["type"] == "ball":
                balls[m["seq"]] = (m["text"], time.time())
            if m["type"] == "commentary":
                for line in m["lines"]:
                    lines[line["seq"]] = line
                    if line["seq"] in balls:
                        late.append(time.time() - balls[line["seq"]][1])
    for seq, (text, _) in balls.items():
        if seq in lines:
            print(f"[{lines[seq]['source']}] {text}\n      {lines[seq]['text']}")
    ai = sum(x["source"] == "ai" for x in lines.values())
    print(
        f"\n{ai} of {len(lines)} lines by the AI; they arrive {min(late, default=0):.1f} to {max(late, default=0):.1f} s after the ball"
    )


asyncio.run(main(next(a for a in sys.argv[1:] if not a.startswith("--"))))
