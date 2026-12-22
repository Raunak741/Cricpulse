# CricPulse

A live cricket match centre for **Krikbuzz Live**: every ball to every fan in well under a second, over predictions, fan chat, private watch rooms, and an AI that cannot make up a number.

The `demo` match is simulated with fictional players and never stops, as the brief asks, and the app labels it "Demo". A separate **Real matches** page shows real scores.

**Live: https://cricpulse-9md0.onrender.com** (Render's free plan sleeps after 15 quiet minutes, so the first visit can take about a minute)

## Run it

Windows, with Python 3.11 or newer. Node is not needed; a copy comes with the Python packages.

```powershell
.\start.ps1
```

Then open http://localhost:8000. The first run installs packages, builds the web app and writes `.env` with an admin account for this machine.

macOS or Linux:

```sh
python3 -m venv backend/.venv && backend/.venv/bin/pip install -r backend/requirements-dev.txt
(cd frontend && npm ci && npm run build)
cp .env.example .env
(cd backend && .venv/bin/uvicorn app.main:app --port 8000)
```

Two servers with Postgres and Redis: set `JWT_SECRET` in `.env`, run `docker compose up --build`, and open ports 8000 and 8001.

**Turn the AI on** by putting `GEMINI_API_KEY`, `GROQ_API_KEY` or `OPENROUTER_API_KEY` in `.env`. Without one, rules write the commentary and answer questions.

**Turn real scores on** by putting a free [CricketData.org](https://cricketdata.org/) key in `CRICKET_API_KEY`. Without one, the Real matches page is hidden. The free plan allows 100 requests a day for non-commercial use, so the server makes at most 95 and shares each answer with every fan: about every 5 minutes through a T20, less often when nothing is on.

## Test it

```sh
sh backend/run_tests.sh                                   # engine, contract, predictions, AI guardrails, two servers, restart
cd frontend && python tests/make_fixture.py && npm test   # browser scorecard against the server's, reconnect logic
python scripts/load_test.py http://localhost:8000 --clients 50 --seconds 30
BASE_URL=https://your-app pytest backend/tests/test_contract.py   # the contract, against a deployment
```

The first two rows are one laptop running server and clients together. The last is the live link on Render's free plan, Singapore, with the clients in India:

| Clients | Median | p99 | Worst | Gaps, repeats or wrong order |
|---|---|---|---|---|
| 50 | 11 ms | 20 ms | 21 ms | 0 |
| 500 | 49 ms | 116 ms | 122 ms | 0 |
| 50, live link | 27 ms | 45 ms | 49 ms | 0 |

A fifth of the clients disconnect for 6 seconds in each run and are sent everything they missed.

## API

Errors are `{ "error": "..." }`. Send `Authorization: Bearer <token>`. Interactive docs: `/api/docs`.

| Endpoint | Notes |
|---|---|
| `GET /api/health` | `{ "status": "ok" }` |
| `POST /api/auth/signup`, `/login` | `{ token, user }` |
| `POST /api/auth/guest` | `{ name }`, a fan account without email |
| `GET /api/matches`, `/api/matches/:id` | |
| `GET /api/matches/:id/balls?since=<seq>` | Every stored ball after `seq` |
| `GET /api/matches/:id/scorecard` | |
| `WS /ws?matchId=<id>&since=<seq>` | Missed balls in order, then live. Without `since`, live only |
| `POST /api/matches/:id/predictions` | `{ innings, over, bucket }`. 409 if locked, not open yet or already made |
| `GET /api/matches/:id/leaderboard` | `?scope=round` for this match only, `?room=CODE`, `?game=balls` |
| `POST /api/matches/:id/chat` | `{ text, room? }`. 429 over the limit, 422 if blocked |
| `POST /api/matches/:id/ask` | `{ question }` gives `{ answer, answered, facts, source }` |
| `POST /api/matches/:id/simulate` | Admin. Empty body bowls a ball; or `{ action, outcome?, speed? }` |
| `GET /api/real-matches` | Real scores: `{ on, matches, ageSeconds, stale, source }`. Never mixed into `/api/matches` |
| `POST /api/rooms`, `/api/rooms/join` | Private rooms with a 6-character code |

**Over numbers start at 1.** Ball `17.2` has `over: 18, ball: 2, label: "17.2"`. The over open for predictions is `openPrediction` in `GET /api/matches/:id`: always the next over that has not started.

## Walkthrough

**How does a reconnecting fan get missed balls?** Balls have consecutive `seq` numbers and are stored before they are sent. The app reconnects with the last `seq` it has. On the server each connection is just a position in the match's ball log, and one loop sends whatever is past that position, whether it happened a minute ago or now. The app also refuses any ball that is not exactly the next one and asks again. See `backend/app/hub.py` and `frontend/src/lib/feed.ts`.

**How do you stop the AI inventing stats?** In Ask the match, the model never writes the answer. Code turns the stored balls into short true sentences. The model gets the question and those sentences and returns only the ids that answer it, or none. The server prints the sentences. A wrong model can pick a less useful fact or refuse; it has no way to print a number. Commentary is free text, so each line is checked against its ball and thrown away if it claims anything extra. See `services/ask.py`, `facts.py` and `commentary.py`.

**What breaks first at 100,000 fans?** Fan-out on one Python process. 500 clients take about 0.1 s on a laptop, so a single server would run out of its 1-second budget somewhere in the low thousands. In the order I would fix things:

1. *Socket fan-out.* Run many servers behind a load balancer. They already share balls through Redis, and only one bowls.
2. *Everyone reconnecting at once* after a deploy. Clients back off with jitter and replay comes from memory, but servers should also drain slowly.
3. *Predictions in the last seconds of an over.* Thousands of inserts a second: put them on a queue stamped with their arrival time.
4. *The leaderboard,* recounted after each over. Move it to a Redis sorted set.
5. *Chat.* Nobody can read 1,000 messages a second. Split it into rooms or sample it.

## Deploy

`render.yaml` sets up the app and Postgres on Render from this repository. WebSockets need a long-running server, so serverless hosts such as Vercel are not suitable for the API.

More: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/SPEC.md](docs/SPEC.md).
