# CricPulse

A live cricket match centre for **Krikbuzz Live**: every ball to every fan in well under a second, over predictions, fan chat, private watch rooms, and an AI that cannot make up a number.

The `demo` match is simulated with fictional players and never stops, as the brief asks, and the app labels it "Demo". A separate **Real matches** page shows real scores.

**Live: https://cricpulse-9md0.onrender.com** (Render's free plan sleeps after 15 quiet minutes, so the first visit can take about a minute)

[![Half a minute of CricPulse: commentary, a prediction against the model, a question the AI must refuse, abuse in the chat, and a lost network with every missed ball coming back](docs/screens/film.webp)](https://github.com/Raunak741/Cricpulse/raw/main/docs/demo.mp4)

Half a minute from the live site. **[The whole film](https://github.com/Raunak741/Cricpulse/raw/main/docs/demo.mp4)** (a little over two minutes without sound, a 4 MB download) also shows joining with just a name, a private room and the page with real matches.

<p>
  <img src="docs/screens/match.png" width="42%" alt="On a laptop: scoreboard, commentary for every ball, the over prediction and questions to the match">
  <img src="docs/screens/phone.png" width="56%" alt="On a phone: scorecard, prediction, questions and chat">
</p>

## What is different here

- **The AI cannot make up a number.** It never writes an answer. It chooses among some 150 true sentences that the server counts from the balls, and says so if none fits ([how](docs/ARCHITECTURE.md#ai)). The tests count their figures a second time, in another way.
- **Commentary is checked claim by claim.** Every ball has a line at once, from templates. The AI's line replaces it only after ten checks: who did what, how many runs came, where the ball went. Almost 500 real lines and 220 false ones, made up to fool the checks, are the tests ([how](docs/COMMENTARY.md)).
- **You play against a model that was measured.** It picks the runs of the next over before you do, and shows its pick after yours. Its chances were fitted to thousands of simulated matches, and so was the win chance: where that says 45%, 42 to 45 of 100 matches are won. `python scripts/forecast.py` counts it again.
- **Coming back is nothing special.** To the server every fan is only a position in the list of balls. Newcomers, live fans and fans who were in a tunnel for a minute are served by the same few lines of code ([how](docs/ARCHITECTURE.md#realtime-hubpy-socketspy)).

## Try it

Open the live link and press **Join**. "Just a name" is enough to predict and chat. "Sign up" takes any email address, to which nothing is sent, and a password of at least 6 characters. Press your name afterwards to change or delete the account; `/privacy` says what is kept. There is no shared test login, since a new account takes ten seconds. The admin login, which only `simulate` needs, goes to graders privately.

**Grading this?** [Every point of the assignment](docs/SPEC.md#the-assignment-point-by-point), where to see it and which test proves it.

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
(cd backend && .venv/bin/python -m app)
```

Two servers with Postgres and Redis: set `JWT_SECRET` in `.env`, run `docker compose up --build`, and open ports 8000 and 8001. `scripts/cluster_check.py` shows that a fan on either is equally well served, also when one is taken away.

**Turn the AI on** by putting `GEMINI_API_KEY`, `GROQ_API_KEY` or `OPENROUTER_API_KEY` in `.env`. Without one, templates write the commentary and rules answer questions. A free Gemini key is enough: each job uses the models whose free limits suit it (Gemma 4 for a line on every ball, Flash-Lite for questions, a decision model for chat, Flash for summaries). A free Groq key beside it keeps chat, questions, summaries and commentary on AI when Google is overloaded ([who does what](docs/ARCHITECTURE.md#ai)).

**Turn real scores on** by putting a free [CricketData.org](https://cricketdata.org/) key in `CRICKET_API_KEY`. Without one, the Real matches page is hidden. The free plan allows 100 requests a day for non-commercial use, so the server makes at most 95 and shares each answer with every fan: about every 5 minutes through a T20, less often when nothing is on.

## Test it

```sh
sh backend/run_tests.sh                                   # rules, contract, security, sockets, predictions, commentary, AI guardrails, two servers, restart
cd frontend && python tests/make_fixture.py && npm test   # browser scorecard against the server's, reconnect logic
npm run e2e -- http://127.0.0.1:8000                      # a fan's whole visit in a real browser (BROWSER_CHANNEL=chrome uses yours)
python scripts/load_test.py http://localhost:8000 --clients 50 --seconds 30            # add --from-start to join from the first ball, or more servers
python scripts/rush_test.py http://localhost:8000         # 50 people sign up, predict, chat and ask at the same moment, while 50 watch
python scripts/ai_check.py https://your-app               # more than 250 questions, chat and commentary, with the live AI
python scripts/commentary_check.py https://your-app       # faults in the AI's lines, and 40 of them to read yourself
python scripts/forecast.py                                # plays 4,000 matches: does a win chance of 45% mean 45 of 100?
BASE_URL=https://your-app pytest backend/tests/test_contract.py                        # the contract, against a deployment
```

GitHub runs all of it on every push: on SQLite, on real Postgres and Redis, in Chromium, and as two servers in docker compose with 2,000 fans, and with one taken away. It also counts how much of the server the tests run, 95% at the last count, and fails if that drops below 90% ([latest runs](https://github.com/Raunak741/Cricpulse/actions)).

Measured with `scripts/load_test.py` on 23 December 2026: milliseconds from bowling a ball to a client having it. In each run a fifth of the clients drop out for 6 seconds and must then get everything they missed. No client ever had a gap, a repeat or a ball out of order.

| Clients | Where | Median | 99% within | Slowest |
|---|---|---|---|---|
| 50 | Live link (Render free, 0.15 CPU) | 40 | 230 | 329 |
| 50, all joining from the first ball at the same moment | Live link, 13 runs | 40 | 508 | 1,031 |
| 200 | Live link | 87 | 335 | 402 |
| 500 | A laptop | 35 | 58 | 59 |
| 1,000 | A laptop | 73 | 211 | 212 |
| 2,000 | Two servers sharing Postgres and Redis, [on GitHub](https://github.com/Raunak741/Cricpulse/actions), at every push | 75 | 275 | 284 |

Each live figure is the worst of four runs or more. The last ones, in the evening: 35, 55 and 57 ms for 50 fans, 58, 291 and 297 ms for 200. Fifty who join from the first ball at the same moment need several megabytes at once, and a ball that is bowled in that second waits behind them: the slowest took less than 0.33 s in 10 of the 13 runs, up to 0.65 s in two, and 1.03 s in one. Eight more runs from GitHub's machines gave 0.15 s in six, 0.51 and 0.91 s. With 50 people who sign up, log in, predict, chat and ask all at the same moment, in a container as weak as the free server, the slowest ball takes 0.2 to 0.4 seconds; GitHub repeats this at every push too. On the live link, 30 more people opening the page at the same moment made the slowest ball for the 50 watching 239 ms late.

## API

Errors are `{ "error": "..." }`. Send `Authorization: Bearer <token>`. Interactive docs, with every field of every answer and the messages on the socket: `/api/docs`. A test compares each real answer with what that page says.

| Endpoint | Notes |
|---|---|
| `GET /api/health` | `{ "status": "ok" }` |
| `POST /api/auth/signup`, `/login` | `{ token, user }` |
| `POST /api/auth/guest` | `{ name }`, a fan account without email. Signing up later with the guest's token keeps the points |
| `POST /api/auth/password`, `/sign-out-everywhere`, `/recovery-code`, `/recover`, `/delete-account` | Looking after an account. The first four end or replace sign-ins, the last deletes everything |
| `GET /api/matches`, `/api/matches/:id` | |
| `GET /api/matches/:id/balls?since=<seq>` | Every ball after `seq`. `since=0` is the whole match being played |
| `GET /api/matches/:id/scorecard` | |
| `WS /ws?matchId=<id>&since=<seq>` | Missed balls in order, then live. `since=0` is the whole match being played, without `since` it is live only |
| `POST /api/matches/:id/predictions` | `{ innings, over, bucket }`. 409 if locked, not open yet or already made. The answer includes what [the model](docs/ARCHITECTURE.md#the-forecasts-cricketforecastpy) picked |
| `GET /api/matches/:id/leaderboard` | `?scope=round` for this match only, `?room=CODE`, `?game=balls`. A guest who has not played for 12 hours is left out until the next go, and so is an account with an address at example.com, which only a test can have |
| `POST /api/matches/:id/chat` | `{ text, room? }`. 429 over the limit, 422 if blocked |
| `POST /api/matches/:id/ask` | `{ question }` gives `{ answer, answered, facts, source }` |
| `POST /api/matches/:id/simulate` | Admin. Empty body bowls a ball; or `{ action, outcome?, speed? }` |
| `GET /api/real-matches` | Real scores: `{ on, matches, ageSeconds, stale, source }`. Never mixed into `/api/matches` |
| `POST /api/rooms`, `/api/rooms/join` | Private rooms with a 6-character code |

The web app also uses `GET /api/auth/me`, `GET /api/rooms`, `DELETE /api/rooms/:code/membership` and, under a match, `GET /chat`, `/predictions/me`, `/results`, `/push-key` and `POST /ball-calls`, `/push`. Admins can `DELETE /chat/:id`.

**Over numbers start at 1.** Ball `17.2` has `over: 18, ball: 2, label: "17.2"`. The over open for predictions is `openPrediction` in `GET /api/matches/:id`: always the next over that has not started.

## Walkthrough

**How does a reconnecting fan get missed balls?** Balls have consecutive `seq` numbers and are stored before they are sent. The app reconnects with the last `seq` it has. On the server each connection is just a position in the match's ball log, and one loop sends whatever is past that position, whether it happened a minute ago or now. The last two matches are in memory; a fan who was away longer gets the rest from the database first. The app also refuses any ball that is not exactly the next one and asks again. See `backend/app/hub.py` and `frontend/src/lib/feed.ts`.

**How do you stop the AI inventing stats?** In Ask the match, the model never writes the answer. Code turns the stored balls into short true sentences. The model gets the question and those sentences and returns only the ids that answer it, or none. The server prints the sentences. So it has no way to print a number. A true number can still be the wrong man's, so the server also checks every name in the question against the two squads: ask for Kohli's runs and it refuses, whatever the model picked. Commentary is free text, so each line has to pass ten checks: who did what, where the ball went, what it brought, what each number means and so on. They are tested on more than 400 real lines, sorted by hand, and on 220 false ones made up to fool them. Until a line passes, the ball keeps the one it was sent with, from 814 templates that only say what the data shows ([how](docs/COMMENTARY.md)). See `services/ask.py`, `facts.py`, `commentary.py`, `commentary_checks.py` and `commentary_engine.py`.

**What breaks first at 100,000 fans?** Fan-out on one Python process: 2,000 clients take it 0.4 s a ball on a laptop, so by that measure one server is out of its 1 second at about 5,000. In the order I would fix things:

1. *Socket fan-out.* Run many servers behind a load balancer. They already share balls through Redis, and only one bowls.
2. *Everyone reconnecting at once* after a deploy. Clients back off with jitter, and a replay is compressed once and shared by everybody who starts from the same ball, but servers should also drain slowly.
3. *Predictions in the last seconds of an over.* Thousands of inserts a second: put them on a queue stamped with their arrival time.
4. *The leaderboard,* recounted after each over. Move it to a Redis sorted set.
5. *Chat.* Nobody can read 1,000 messages a second. Split it into rooms or sample it.

## Deploy

`render.yaml` sets up the app and Postgres on Render from this repository. `ADMIN_EMAIL` and the generated `ADMIN_PASSWORD`, which `simulate` needs, are on the service's Environment page. WebSockets need a long-running server, so serverless hosts such as Vercel are not suitable for the API.

### On the free plan

* **It sleeps** after 15 minutes without a visitor, and the next one waits about a minute. An open tab keeps it awake. A returning visitor sees the last score at once, with a note that the server is waking up, and it goes live by itself.
* **Awake while it matters.** Let a free monitor open `/api/health` every 10 minutes. That address answers from memory: no database, no AI, no log line. On [cron-job.org](https://cron-job.org): *Create cronjob*, URL `https://<your-app>.onrender.com/api/health`, every 10 minutes, only the hours 8 to 22 in your time zone, and turn on the e-mail for failures, which makes it an alarm as well. The first call of the day may fail, because it is the one that wakes the server. Turn the job off when the site no longer has to be ready.
* **Mind the hours.** Render gives 750 free hours a month to *all* free services of a workspace together, and suspends every one of them when they are used up. Day and night is up to 744 hours, so that only works with a single service. 15 hours a day is 465.
* **Not with GitHub Actions.** Its timer is often hours late, which is no use against a limit of 15 minutes, and 100 runs a day would bury the test results.
* **The database ends after 30 days,** with everything in it. A backup is one file: `python scripts/copy_database.py "<external address>" backup.db`, and with the two swapped it goes into a new database, on any host. (On Render, first add your own network address under the database's *Access Control*, and take it out again afterwards.) Then set `DATABASE_URL` to the new address, just as the host shows it. Nobody has to log in again. [Supabase](https://supabase.com) (use the *session pooler* address) fits better than Neon, whose free 100 compute hours a month last about 17 days for a match that never stops.
* **The clean way** is Render's smallest paid plan for the weeks that count: no sleep, more processor, no tricks.

More: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/SPEC.md](docs/SPEC.md).
