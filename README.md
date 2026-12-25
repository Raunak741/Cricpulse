# CricPulse

CricPulse is a live cricket match centre, made for the **Krikbuzz Live** assignment. There is always a match on. You can follow it ball by ball, predict how many runs the next over will bring, chat with other fans, open a private room for your friends, and ask the match questions such as "who is the top scorer?"

**Live site: https://cricpulse-9md0.onrender.com**

It runs on Render's free plan, which puts the server to sleep after 15 minutes without visitors. If it was asleep, the first page takes about a minute.

[![Half a minute of CricPulse: commentary, a prediction against the model, a question the AI must refuse, abuse in the chat, and a lost network with every missed ball coming back](docs/screens/film.webp)](https://github.com/Raunak741/Cricpulse/raw/main/docs/demo.mp4)

Half a minute from the live site. The [full video](https://github.com/Raunak741/Cricpulse/raw/main/docs/demo.mp4) is a little over two minutes, without sound (4 MB).

<p>
  <img src="docs/screens/match.png" width="42%" alt="On a laptop: scoreboard, commentary for every ball, the over prediction and questions to the match">
  <img src="docs/screens/phone.png" width="56%" alt="On a phone: scorecard, prediction, questions and chat">
</p>

The `demo` match is simulated and its players are made up, because the assignment wants a match that never stops. The app marks it "Demo" wherever its score appears. Real scores have a page of their own.

The server is Python with FastAPI and stores everything in Postgres, or in SQLite on a laptop. Redis connects the servers when there is more than one. The web app is Next.js with TypeScript and Tailwind. FastAPI serves the built files, so the page, the API and the WebSocket share one address.

## Try it

Open the live site and press **Join**. A name is enough to predict and chat. If you would rather sign up, any email address will do, since nothing is ever sent to it, and the password needs at least 6 characters. There is no shared test login because a new account takes ten seconds. The admin login is only needed for `simulate`, and graders get it privately.

A few things worth trying:

- **[Put the site to the test](https://cricpulse-9md0.onrender.com/proof).** One button cuts your connection for 15 seconds, one sends in 50 fans at once, one tries to cheat with a prediction. The page measures what happens and shows it. It also lists what the AI wanted to say and was not allowed to.
- Or do it by hand: turn your network off for half a minute while you watch, then on again. Every ball you missed arrives in order before the live ones.
- Ask the match about somebody who isn't playing, Kohli for example. The AI can only choose from sentences that the server has worked out from the balls, so it has to refuse.
- Predict an over. A model predicts it too, and shows its pick after yours. Its odds come from thousands of simulated matches.
- Read the commentary. Lines with a star are the AI's. Each one had to pass ten checks against its ball, and a second AI had no objection ([how that works](docs/COMMENTARY.md)).

**Grading this?** [docs/SPEC.md](docs/SPEC.md#the-assignment-point-by-point) goes through the assignment point by point, with where to see each one and which test covers it.

## Run it

On Windows, with Python 3.11 or newer:

```powershell
.\start.ps1
```

Then open http://localhost:8000. The first run installs the packages, builds the web app and writes a `.env` file with an admin account for your machine. You don't need Node, because a copy comes with the Python packages.

On macOS or Linux, with Python and Node:

```sh
python3 -m venv backend/.venv && backend/.venv/bin/pip install -r backend/requirements-dev.txt
(cd frontend && npm ci && npm run build)
cp .env.example .env
(cd backend && .venv/bin/python -m app)
```

For two servers with Postgres and Redis, set `JWT_SECRET` in `.env`, run `docker compose up --build` and open ports 8000 and 8001.

The app works without any keys. Templates then write the commentary and rules answer the questions. Two kinds of key in `.env` add more:

- `GEMINI_API_KEY` turns the AI on, and a free key is enough. `GROQ_API_KEY` and `OPENROUTER_API_KEY` stand in for the hours when Google's free models are overloaded.
- `CRICKET_API_KEY`, free from [CricketData.org](https://cricketdata.org/), turns on the page with real scores. The free plan is for non-commercial use and allows 100 requests a day. The server makes at most 95 and shares each answer with all fans.

## Test it

The tests use the Python environment from the first run, and the two for the web app need Node.

```sh
. backend/.venv/bin/activate                                      # on Windows, in Git Bash: . backend/.venv/Scripts/activate
sh backend/run_tests.sh                                           # the server
(cd frontend && python tests/make_fixture.py && npm test)         # the browser's scorecard and its reconnect logic
(cd frontend && npm run e2e -- http://127.0.0.1:8000)             # a whole visit in a real browser, with the server running
BASE_URL=https://your-app pytest backend/tests/test_contract.py   # the assignment's contract, against a deployed app
```

GitHub runs all of these on every push ([latest runs](https://github.com/Raunak741/Cricpulse/actions)), after a type check and a linter for both languages. The server tests run once on SQLite and once on Postgres with Redis. They cover 96% of the server's code, and the run fails below 90%.

`scripts/` has tools for a server that is already running. `load_test.py` times every ball to every client, `rush_test.py` lets 50 people do everything at the same moment, `cluster_check.py` stops one of two servers, and `ai_check.py` and `commentary_check.py` try the live AI. How to call each one is written at the top of the file.

### How fast a ball arrives

The assignment allows one second. These are the milliseconds from bowling a ball to a client having it, measured with `load_test.py`, the live site on 25 December 2026. A fifth of the clients drop out for 6 seconds in each run, and nobody ever had a gap, a repeat or a ball out of order.

| Clients | Where | Median | 99% within | Slowest |
|---|---|---|---|---|
| 50 | Live site (Render free, 0.15 CPU), from a home connection | 41 | 155 | 322 |
| 50 | Live site, from a data centre on another continent | 97 | 123 | 124 |
| 200 | Live site, from a home connection | 57 | 294 | 300 |
| 500 | A laptop | 35 | 58 | 59 |
| 1,000 | A laptop | 73 | 211 | 212 |
| 2,000 | Two servers with Postgres and Redis, on GitHub at every push | 75 | 275 | 284 |

The rows for the live site show the worst of several runs.

**The hard case** is 50 clients that all start from the first ball at the same moment. At the end of a match that is about 11 MB of old balls, and a ball that is bowled meanwhile arrives behind them. From a data centre, all of 13 such runs stayed under a second (slowest 816 ms). From one home connection of about 50 Mbit/s, 9 of 25 did not: the slowest ball took 1.0 to 2.2 seconds. The connection is full then, whatever the server does. A load test can leave the old balls out: `since=<the last seq>`, or no `since` at all, starts with the live ones.

## API

Requests that need a login send `Authorization: Bearer <token>`. Errors look like `{ "error": "..." }`. The interactive docs at `/api/docs` list every field and every message on the socket.

| Endpoint | Notes |
|---|---|
| `GET /api/health` | `{ "status": "ok" }` |
| `GET /api/status` | What the server says about itself: fans, which AI models answered or failed, and the last lines that the checks refused |
| `POST /api/auth/signup`, `/login` | `{ token, user }` |
| `POST /api/auth/guest` | `{ name }` makes a fan account without email. Signing up later with the guest's token keeps the points |
| `POST /api/auth/password`, `/sign-out-everywhere`, `/recovery-code`, `/recover`, `/delete-account` | Looking after an account |
| `GET /api/matches`, `/api/matches/:id`, `/api/matches/:id/scorecard` | |
| `GET /api/matches/:id/balls?since=<seq>` | Every ball after `seq`. `since=0` gives the whole match being played |
| `WS /ws?matchId=<id>&since=<seq>` | Missed balls in order, then live ones. `since=0` as above, and without `since` it starts with the next ball |
| `POST /api/matches/:id/predictions` | `{ innings, over, bucket }`. 409 if the over is locked, not open yet or already predicted |
| `GET /api/matches/:id/leaderboard` | `?scope=round` for this match only, `?room=CODE`, `?game=balls`. Guests who haven't played for 12 hours are left out until they play again, and so are accounts at example.com, which only tests can have |
| `POST /api/matches/:id/chat` | `{ text, room? }`. 429 over the limit, 422 if blocked |
| `POST /api/matches/:id/ask` | `{ question }` gives `{ answer, answered, facts, source }` |
| `POST /api/matches/:id/simulate` | Admin only. An empty body bowls a ball. Otherwise `{ action, outcome?, speed? }` |
| `POST /api/rooms`, `/api/rooms/join` | Private rooms with a 6-character code |
| `GET /api/real-matches` | Real scores, which never appear in `/api/matches` |

Overs are counted from 1, so ball `17.2` has `over: 18, ball: 2, label: "17.2"`. The over you can predict is `openPrediction` in `GET /api/matches/:id`. It is always the next one that hasn't started.

## The three walkthrough questions

### How does a reconnecting fan get missed balls?

Every ball has a number, `seq`, that is one higher than the last, and it is stored before it is sent. The browser remembers the last `seq` it has and reconnects with it. The server starts the new connection at that position in the match's list of balls, and a single loop sends everything after it, whether the ball is a minute old or brand new. The browser checks as well: if a ball isn't exactly the next one, it closes the connection and asks again from the last ball it has.

See `backend/app/hub.py`, `frontend/src/lib/feed.ts` and [Realtime](ARCHITECTURE.md#realtime).

### How do you stop the AI from inventing stats?

In Ask the match the AI never writes the answer. The server turns the stored balls into short true sentences, each with an id. The model gets the question and the sentences and returns the ids that answer it, or none, and the server prints those sentences. The model can't put a number of its own on the screen.

A true number can still belong to the wrong player. So the server compares every name in the question with the two squads, and refuses if one of them isn't playing.

Commentary is free text, so there every line has to pass ten checks: who did what, where the ball went, what each number stands for and so on. After that a second AI, which writes nothing itself, says how likely it is that the line is made up. Until one gets through, the ball keeps the template line it was sent with. The lines that were refused are on [the page for testing](https://cricpulse-9md0.onrender.com/proof), with the reasons.

See [AI](ARCHITECTURE.md#ai) for the details.

### What breaks first at 100,000 fans?

Sending every ball from one Python process. On a laptop it takes 0.4 s to send a ball to 2,000 clients, so one server would need more than the one second from about 5,000 clients on. I would fix things in this order:

1. The sockets. Run many servers behind a load balancer. They already share balls through Redis, and only one of them bowls.
2. Everybody reconnecting at once after a deploy. Clients already wait a random time before they retry, and a replay is compressed once for everyone who starts from the same ball. Servers should also let go of their fans a few at a time.
3. Predictions in the last seconds of an over, which would mean thousands of inserts a second. They could go into a queue, stamped with the time they arrived.
4. The leaderboard, which is counted again after every over. A Redis sorted set would replace that.
5. The chat. Nobody can read 1,000 messages a second, so it would have to be split into rooms or sampled.

## Deploy it

`render.yaml` sets up the app and a Postgres database on Render from this repository. The simulator and the WebSockets need a server that keeps running, so serverless hosting won't work. The free plan sleeps, counts its hours and deletes the database after 30 days. [docs/DEPLOY.md](docs/DEPLOY.md) says how to live with that.

## More to read

- [ARCHITECTURE.md](ARCHITECTURE.md): how it works inside, what each choice costs, and the known limits
- [docs/COMMENTARY.md](docs/COMMENTARY.md): how the commentary is written and checked
- [docs/SPEC.md](docs/SPEC.md): the assignment point by point, and what changed along the way
