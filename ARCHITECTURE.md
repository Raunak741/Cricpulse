# Architecture

One Python process bowls the match, stores it, sends it to the fans and serves the API and the web app. Several of them can run side by side if they share a database and Redis. Most of the design follows from one wish: a ball should never wait for something slow, and the slowest thing here is the AI.

```mermaid
flowchart TD
  sim[Simulator and engine make the next ball] -->|one transaction| db[(Postgres or SQLite)]
  db --> log[List of balls in memory]
  db -.->|once the ball is out| ai[Commentary, summary, alerts]
  log <-->|Redis pub/sub| other[Other servers]
  log --> ws[Fans on WebSockets]
  ai -.-> ws
```

Where to find things:

- `backend/app/cricket/` has the rules, the simulator and the win chance, without database or network.
- `backend/app/services/` has everything around a match: bowling it (`live.py`), predictions, commentary, questions, moderation, real scores.
- `backend/app/routers/` has the HTTP endpoints and the WebSocket.
- `backend/app/hub.py`, `sockets.py` and `door.py` get a ball to many fans quickly.
- `frontend/src/lib/` has the live feed and the scorecard, without React, so that they can be tested on their own.

## What happens to a ball

`demo` gets a ball every 2.5 seconds. Each one goes through `Runner.bowl` in `services/live.py`:

1. The simulator picks an outcome. The engine turns it into a new match state and a complete ball, and the ball gets a line of commentary from the templates. Nothing has been changed so far.
2. One database transaction checks that this server is still the one bowling, stores the ball under the next `seq`, moves the marker for the over that fans may predict, and gives out the points if an over has ended.
3. After the commit, the ball joins the list in memory and goes out to every fan, and through Redis to the other servers.
4. Only then does the slow work start, in the background: AI commentary, the innings summary, the leaderboard and wicket alerts. If all of that fails, the score is still right.

Because a ball is stored before it is sent, no fan ever sees one that a reconnecting fan couldn't get.

The scorecard is not stored at all. It is added up from the balls, by a server when it starts, by every other server, and by the browser. `frontend/tests/scorecard.test.ts` compares the browser's scorecard with the server's for whole matches, figure by figure.

## Realtime

Each match has one list of balls that only grows. A connected fan is a position in that list and a small task that sends whatever comes after it (`hub.py`). A new fan, a live fan and a reconnecting fan all run the same loop and only start at different places. The server never switches from "replay" to "live", so no ball can get lost or arrive twice at such a switch. A slow phone falls behind on its own and holds up nobody else.

A client says with `since` where it wants to start. `since=0` means "I have nothing" and gives the current match from its first ball. Any other number gives everything after that ball, from memory for the last two matches and from the database for the two before.

### When fifty people join at once

Fifty fans who each need the last 400 balls are 20,000 messages. Compressing and sending them one by one kept the free server, with its 0.15 of a CPU core, busy for 8 seconds, and live balls had to wait.

So a replay is now built once, as finished WebSocket frames compressed in one stream, and everybody who starts from the same ball gets the same bytes. Each connection then goes on with a copy of the compressor as it stood at the end. RFC 7692 allows this, because the stream only refers back to itself. A ball takes 140 bytes instead of 1,000, and a fan costs the server less than 1 ms instead of 6. The code is in `sockets.py`.

Render's proxy removes WebSocket compression. That is why the web app loads its history over HTTP, gzipped once for everybody, and opens its socket from the last ball of that.

What the server can't change is the line at the other end. Fifty clients behind one home connection need about 11 MB if they all start from the first ball, and a ball that is bowled meanwhile arrives after all of it. So the next ball waits a moment for them, 0.45 seconds at most. There is still one at least every 3 seconds, as promised.

### When the server is busy

Fifty requests that arrive together keep 0.15 of a core busy for about a second, and a ball that is due would have to wait behind them. So the ball goes first, in three places. `door.py` lets requests in one after the other, and none while a ball is on its way out. A request that is already inside doesn't open the database during that time (`Patient` in `db.py`), because the ball needs it five times. And no password is hashed.

In a container of that size, with 50 people signing up and logging in at the same moment, the slowest ball took 0.4 to 1.1 seconds without any of this, 0.1 to 0.4 with the door, and 0.1 to 0.2 with all three.

One rare pause was left. About once a minute in such a rush, Python's garbage collector looked through all 143,000 objects of the server and stopped everything for 0.3 to 0.7 seconds. A ball that was on its way just then took up to a second. These objects are there from the start and stay for good, so `gc.freeze()` leaves them out. In 24 runs since then the slowest ball took 0.21 seconds. `scripts/rush_test.py` measures it, and GitHub runs it on every push.

All of that was measured with a database that had a whole processor. Render's free one has a tenth. After a quiet evening the live server held four connections to it, the first crowd needed at least six more at the same moment, and opening them kept the database so busy that one ball took 1.2 seconds. Now the server opens all ten when it starts and never another one, and two of them are for the balls alone (`open_connections` in `db.py`). In 18 rushes right after a start, with a database of that size, the slowest ball took 2.1 seconds before and 0.2 seconds now. GitHub's test has such a small database too since then.

### What the browser does

| When | What the page does |
|---|---|
| It is opened for the first time | It asks for the match and its balls while its own code is still loading |
| A ball is missing | It closes the socket and asks again from the last ball it has |
| The network goes away | It says so at once if the browser knows. A connection that only goes quiet is given up after 8 to 10 seconds |
| The socket breaks | It tries again after 0.5, 1, 2, 4 and up to 15 seconds, always a little at random, so that a server that restarts isn't hit by everybody at once. If that keeps failing, it asks over HTTP |
| A fan comes back after two overs or more | A card says what happened: "You missed 18 balls: 27 runs and 2 wickets" |
| A new version is deployed | It reloads itself the next time nobody is looking at it, unless there is unsent text on it |
| The free server is asleep | It shows the app and the score it has saved, says that the server is waking up, and keeps asking |

## More than one server

Only one server bowls a match. It holds a lease in the match's database row and renews it in the transaction that stores each ball, so a server that has lost the lease can't store one. If a server dies, another one takes over when the lease runs out, which is after 6 seconds for `demo`. A server that shuts down normally hands it over at once.

The other servers get the balls through Redis pub/sub. A lost message shows up as a gap in `seq`, and the server then reads the missing balls from the database. Without Redis it reads the database twice a second instead. Rate limits are counted in Redis as well, so they hold across servers.

## Predictions

The match row names the one over that is open. Placing a prediction reads that row under a lock, and bowling a ball updates it. So the ball that starts an over and a prediction in the last moment can't both get through. A unique constraint on fan, match, round, innings and over stops a second prediction.

Points are given by one SQL `UPDATE` in the same transaction as the last ball of the over, so they are given exactly once, even if the server dies at that moment.

If an over never happens, because the side is all out, has won, or the match was restarted, its predictions are void. An over that is cut short is scored on the runs that were made.

## AI

The AI has four jobs. In each of them the server decides what a fan gets to see.

### Ask the match

The server turns the stored balls into short true sentences, each with an id. There are about 115 after the first over and nearly 200 at the end of a match. The model gets the question and the sentences and returns ids, and the server prints the sentences that belong to them. If it returns none, and the rules described below don't know the answer either, the app says that it can't answer.

A true number can still come from the wrong player. A model that is asked for Kohli's runs may offer somebody else's. So the server also compares the names in the question with the two squads. A name that isn't in them means a refusal, and if the question names a player, only facts about that player are shown.

Many fans ask the same thing, so the model's choice of ids is kept for half an hour and shared. The sentences are made again each time, which keeps their numbers up to date.

If no model has answered after 4 seconds, rules take over. They only answer if they understand every word of the question, and refuse otherwise. Hindi and Hinglish are first turned into the English that the rules know. The tests ask more than 250 questions. On their own, the rules get none of them wrong and leave at most 3 without an answer. Every figure in the sentences is also counted a second time, from the bare list of balls (`test_facts_recount.py`).

### Commentary

Every ball is stored together with its template line, so there is always something to read. The AI has to beat that line to replace it.

For each ball the model gets two of our own lines that would fit, as the voice to write in, and it writes two new ones. Ten checks in `commentary_checks.py` compare them with the ball: the names, who did what, the shot, where the ball went, what each number is said to be. A line that only repeats the ball is refused as well. Then a second model has a vote. It writes nothing and only says how likely it is that a line is made up or clumsy. A ball without a good line is asked about again, up to five times in all, and if that brings nothing, our line stays. Milestones such as a fifty or a hat-trick are counted by the server and stay beside the AI's words. [docs/COMMENTARY.md](docs/COMMENTARY.md) has the details and how it came to this.

Anybody can see the last lines that were refused, with the reason, at the bottom of [/proof](https://cricpulse-9md0.onrender.com/proof).

Two models share the work. While somebody is looking, a quick one takes the newest balls every 10 seconds, so that most lines arrive while the ball is still at the top of the screen. It has few free calls a day. Everything else goes to a slower model with a much higher limit, 8 to 16 balls at a time. A tab in the background doesn't count as somebody looking, but it still gets every ball.

Some afternoons the slower model is overloaded and refuses three calls out of four. When 24 balls are waiting, a second call runs beside the first. `test_commentary_slow_day.py` plays such an afternoon in virtual time, and more than 88% of the balls of the watched match still get an AI line.

### Innings summary

The server prepares about eight highlights, all of them facts. The model picks three and writes a headline. The headline is replaced by a plain one if it contains a number, an unknown name or the wrong winner, or if it calls a win by 26 runs narrow. If the first try brings nothing, a card made by the rules goes out and is replaced later.

### Chat moderation

A word list comes first. It knows English, Hindi and Hinglish, also with letters that are spaced out or swapped for similar ones. What passes it goes to a model, which can judge what a list can't, such as a threat without a single bad word.

If no model has a verdict within 3 seconds, the message goes out. It is then judged again, for about a quarter of an hour, and taken down if the verdict is no.

### Which model does which job

| Job | First choice | After that |
|---|---|---|
| Chat | `gemini-decision-2` | Groq, other Gemini models, OpenRouter, the word list |
| Questions | `gemini-3.5-flash-lite` | Groq, other Gemini models, OpenRouter, the rules |
| Commentary on the newest balls, while somebody is looking | `gemini-3.1-flash-lite` | Groq, `gemini-3.5-flash-lite`, OpenRouter |
| The rest of the commentary | `gemma-4-26b-a4b-it` | The template line, which is there all along |
| A vote on every line of commentary | `gemini-decision-2` | `gemini-decision-1`, or the checks alone |
| Innings summary | `gemini-3.8-flash` | Groq, other Gemini models, OpenRouter, the rules |

The free limits decide most of this. Commentary needs by far the most calls and nobody waits for them, so the bulk goes to Gemma 4, which has the highest limit. Chat needs a verdict and no text, which suits a decision model: it answers four yes/no questions with probabilities. Innings summaries are few, so the bigger Flash models can write them within their 20 free requests a day.

With a Groq key, the second model to be asked belongs to another company, because when one of Google's models is down, the others often are too. If the first one fails, or hasn't answered a question within a second, the next is asked as well and the first good answer wins. A model that is busy rests for a few seconds, and one that says "too many requests" rests for as long as it asks.

## Win chance and the model to beat

The win chance only uses the runs, balls and wickets that are left. It estimates how many more runs a side in this position will make and how far such estimates tend to miss. Its constants (in `cricket/forecast.py`) were fitted to 4,000 simulated matches and tested on 4,000 others:

| In a chase, where it says | 4% | 15% | 25% | 35% | 45% | 55% | 65% | 75% | 85% | 95% |
|---|---|---|---|---|---|---|---|---|---|---|
| the side goes on to win | 4% | 15% | 26% | 36% | 45% | 56% | 67% | 76% | 87% | 96% |

In the first innings it is within 6 points. The first version used guessed constants, and a chasing side that it gave 45% won 54 of 100 matches.

The model that fans play against looks at the phase of the innings, the wickets lost and, in a chase, the required rate. It makes its pick when the over opens for predictions, which is at the first ball of the over before. A fan can wait five balls longer and see more. Over 4,000 matches the model earns 6.15 points an over. Always picking 6-10 earns 5.92, and picking at random 4.74. Its pick is shown only after the fan has picked, and the two are compared only on overs that both predicted.

`python scripts/forecast.py` repeats these measurements on new matches. The constants fit this simulator and not real cricket, which would need real scorecards.

## Real matches

Real scores come from CricketData.org and have their own database row, endpoint and page. Predictions, chat and Ask the match only ever see the simulated matches, because scores that are minutes old can't drive predictions that lock when an over starts.

A visit never turns into a request to the provider. All servers read one copy in the database. The first server that finds it out of date claims the row, asks once and saves the answer for the others. The budget is in the same row, so a restart doesn't reset it. Nothing is asked while nobody is looking.

The page says how old the scores are, and after 45 minutes without an update it no longer calls a match live. The provider takes the key in the address and repeats it in error messages, so neither is ever logged or sent to a browser.

## Security

- Passwords are hashed with Argon2id, one at a time on a low-priority thread, so that a rush of sign-ups doesn't hold up the balls.
- The role is read from the database on every request and never from the token. Nobody can sign up as admin.
- A sign-in is a token that is good for 7 days and carries a number that is also in the account. A new password, a recovery code or "sign out on all other devices" raises the number, and every older token stops working.
- The app sends no email, so a forgotten password is replaced with a recovery code that the fan made earlier. It is stored as a hash and works once.
- Changing or deleting an account asks for the password again, in case a phone was left on a table.
- Wrong passwords are limited per account and address, and per account from anywhere. The address is the one that our own proxy saw, because a visitor can write anything into the rest of `X-Forwarded-For`.
- Requests over 32 KB and socket messages over 16 KB are refused, and sockets that send too much are closed. One address can hold 1,500 sockets at most.
- Pages may only run the scripts that were built, which the content security policy lists by hash. Push subscriptions are accepted only for real push services, so nobody can make the server call other addresses.

## Stored data

The page `/privacy` tells fans what is stored and that chat and questions go to an AI company. `services/accounts.py` keeps those promises. About every ten minutes it deletes messages that are no longer shown (6 hours in public, 7 days in a room) and guests whose sign-in has run out. A fan who deletes an account takes everything along at once, also from screens that are open. The server's log contains no visitor's address and no room code.

When a server starts, `migrations.py` compares the database with the models and adds the tables and columns that are missing, in one transaction, before the first request is answered. Renaming, dropping or converting a column isn't covered. The first time that is needed is the time for a tool such as Alembic.

## Choices and what they cost

| Choice | Why | What it costs |
|---|---|---|
| API, WebSocket, simulator and web app in one process | One address, one container, and nothing to configure between them | A busy API can hold up a ball, which is why `door.py` exists |
| Only balls are stored, and every score is added up from them | The server, the browser and a reconnecting fan can't disagree | A server has to go through the last two matches before it is ready |
| A template line first, the AI's line later | The feed never waits for a model and works without one | The text under a ball can change a few seconds after it appeared |
| Made-up players | No real person gets a made-up score, and a model can't mix in career figures it once read | It feels a little less like real cricket |
| Plain HTTPS calls to Gemini, Groq and OpenRouter, without their SDKs | One small client with the same timeouts and fallbacks for all three | New features of a provider have to be added by hand |

## Known limits

- Balls are kept for the last four matches, which is 30 to 40 minutes of `demo`. A fan who was away longer starts at the current match. Results and predictions stay.
- A ball can be late when many clients behind one connection load a whole match at the same moment. With 50 of them on a home line, 9 of 25 runs had a ball after 1.0 to 2.2 seconds. From a data centre none had.
- The commentary checks only stop mistakes that somebody has thought of, and the second model doesn't see all the others. In the last 558 live lines that were read through, 6 were false and about 30 clumsy.
- When the free AI models are overloaded, an AI line can take up to a minute instead of about 10 seconds, and a few balls keep their template line.
- No email is sent, so nobody proves that an address is theirs. Without a recovery code, a forgotten password can't be replaced.
- Guests can make new accounts to get around the chat limit. Creating accounts is limited per address as well.
