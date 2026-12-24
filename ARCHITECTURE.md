# Architecture

```mermaid
flowchart LR
  sim[Simulator<br/>what happens next] --> eng[Engine<br/>what it means]
  eng -->|one transaction:<br/>ball, lock, settlement| db[(Postgres or SQLite)]
  db --> log[Ball log in memory]
  log -->|cursor per client| ws[WebSocket clients]
  log <-->|Redis pub/sub| other[Other servers]
  db -.after the ball is out.-> ai[Commentary, summary, push]
  ai -.-> ws
```

## The life of a ball (`services/live.py`, `Runner.bowl`)

1. `next_delivery` picks an outcome. `MatchState.play` returns a **new** state and the full ball; nothing is changed yet.
2. One transaction checks this server still holds the match, inserts the ball with the next `seq`, moves the open-over marker, and settles predictions if the over ended.
3. After commit, the ball joins the in-memory log and every client's writer wakes up. Then it goes to Redis.
4. Only now do commentary, summary, leaderboard and push start, as background tasks. If they all fail, the score is unaffected.

Storing before sending means a fan never sees a ball that a reconnecting fan could not replay.

## The scorecard is never stored

It is a fold over the balls. A restart, a second server and the browser each rebuild it from the same facts. `frontend/tests/scorecard.test.ts` compares the browser's fold with the server's on every figure of whole matches.

## Realtime (`hub.py`, `sockets.py`)

Each match has one append-only log. Each connection is a cursor into it with one writer task. A new fan, a live fan and a reconnecting fan run the same loop from different starting points, so there is no moment of "switching from replay to live" where a ball can be lost or doubled. A slow phone holds back nobody.

**A crowd joining at once.** 50 fans who each need the last 400 balls are 20,000 messages. Sent and compressed one by one, that took the free server (0.15 of a processor core) 8 seconds, and live balls waited. So a replay is built once: the balls as finished WebSocket frames, compressed as one stream, 140 bytes a ball instead of 1,000. Everybody who starts from the same ball is sent those same bytes, and each connection then continues with a copy of the compressor as it stood at the end (RFC 7692 allows it, since the stream only refers back to itself). A fan costs under 1 ms instead of 6. Clients without compression get the plain frames, also built once.

**A ball goes first (`door.py`).** 50 requests at the same moment are a line of a second on 0.15 of a processor, and a ball whose time comes would stand at the end of it. So requests are let in one after the other, and nobody while a ball is on its way to the fans. In a container of that size, with 50 people signing up, logging in and predicting at once, the slowest ball took 0.4 to 1.1 seconds without the door and 0.2 to 0.4 with it (`scripts/rush_test.py`, four runs each).

**One ball, many fans.** Without compression every fan gets the same bytes, so a live ball or a chat message is packed once for the whole crowd as well.

**How far back.** `since=0` means "I have nothing" and gives the match being played, from its first ball. Any other `seq` gets everything after it: from memory for the last two matches, and before that from the database, which holds four.

**Proxies.** Render's strips WebSocket compression, so there a socket's replay travels at full size, about 1 KB a ball. The web app therefore fetches its history over HTTP, gzipped once and shared in the same way, and opens its socket from the last ball of that. The same proxy keeps a closing handshake to itself: a fan learns of it only when the connection itself ends. So a server that stops also says goodbye in a plain message, and the page need not wait for that. In a deploy of the live app an open page was back within a second, with every ball.

**The first visit.** The page asks for the match and its balls while its program is still loading (`app/page.tsx`), and what stands in for the scoreboard until then is exactly as tall, so nothing jumps.

**When the network is lost,** the page says so at once if the browser knows. A connection that merely goes silent, as when a phone changes networks, is given up after 8 to 10 seconds without a ball or an answer to a ping.

**When a fan comes back,** to the tab or to the network, after two overs or more, a card says what happened in the meantime: "You missed 18 balls: 27 runs and 2 wickets". The page writes it itself (`lib/recap.ts`), because it has every ball. For that it must know when it has caught up. The server's greeting names the newest ball, and only with that one does the page call itself live: from a small server the missed balls trickle in, a few at a time.

**After a deploy,** a page that has been open since before runs old code. The first message on the socket names the build of the web app, and a page that sees a new one reloads itself the next time nobody is looking at it, unless there is unsent text on it.

**When a free server is asleep,** its host answers page requests with a loading page and keeps everything else waiting. The service worker recognises pages that are not ours (`x-app`), shows the app it has kept instead, and never stores the other. The app says that the server is waking up and asks again every few seconds for a minute and a half.

**When the server is down,** a browser retries its socket after 0.5, 1, 2, 4... up to 15 seconds and asks over HTTP every 3 to 30 seconds, always with some randomness, so a server that comes back is not trampled.

## Several servers

* **Who bowls:** a lease on the match row. It is renewed inside each ball's transaction, so a server that has lost it cannot write. If a server dies, another takes over when the lease runs out (6 s for `demo`); on a clean shutdown it is handed over at once.
* **Fan-out:** Redis pub/sub. A lost message shows up as a gap in `seq`, and the server refills from the database. Without Redis a second server follows by reading the database twice a second.
* **Rate limits** use Redis too, so they hold across servers.

## Predictions

The match row names the one over that is open. Placing a prediction reads that row under a lock; bowling a ball updates it. The ball that starts an over and a last-second prediction therefore cannot both win. A unique constraint on (fan, match, round, innings, over) stops doubles. Settlement is a single SQL `UPDATE` in the ball's own transaction, so points are given exactly once even if the server dies.

If an over never happens (all out, target reached, match restarted) its predictions are void. If it is cut short, it is scored on the runs that were made.

## AI

| Feature | What the model may do | What stops it inventing |
|---|---|---|
| Ask the match | Return ids of facts, and say which unknown words of the question are names | The server prints the facts. Unknown ids are dropped. No ids means a refusal. A name that is not in the two squads means a refusal, and a fact about one player is only shown if the question names him, so a true number can not come from the wrong player. |
| Commentary | Write a line per ball from who bowled, who batted, what happened and a fact or two | Ten checks (`commentary_checks.py`): names, whole sentences, who did what, the shot, where the ball went, what it brought, what changed, where in the match, how the wicket fell, and what each number is said to be. A line that fails is asked for again, up to five times, while the ball keeps its template line. One that only reads out the score, or repeats a phrase from the last twelve balls, is sent back twice. |
| Innings summary | Pick 3 of about 8 highlights, write a headline | Highlights are facts. The model is told the story: who batted first, who won, whether it was close. A headline with a number, an unknown name, the wrong winner, a chase by the side that batted first or a "narrow" win by 26 runs is dropped for a plain one. If the AI does not answer at once, the rules' card goes out and is replaced when it does. |
| Moderation | Say allow or block | Rules run first and always. If the AI is down, chat continues on rules and the messages are looked at again later. |

Every ball is saved together with a line from the templates ([docs/COMMENTARY.md](docs/COMMENTARY.md)), so none can lose it in a restart, and the AI's line replaces it when it arrives. Milestones such as a fifty or a hat-trick are counted by the server and stay beside the AI's words. A ball waits for its AI line until it has one: a failed or incomplete call leaves its balls for the next, up to five tries.

**Two lanes for commentary.** While somebody is looking, a quick model takes the newest balls every 10 seconds, or after 5 for a wicket or a six, so most lines arrive while the ball is still on top of the screen. Quick calls are few a day. Everything else, also what the checks refused, goes to a slow model with a high free limit, 8 to 16 balls at a time: every 8 seconds with an audience, every 40 without. That model is sometimes overloaded and refuses three calls of four. When 24 balls are waiting, more of them go into one call, two calls may be on their way at once, and a plain true line is taken instead of being sent back for a livelier one. `test_commentary_slow_day.py` plays such an afternoon in virtual time: 28% of the balls got their AI line before, 98% now. Before, the slow one did it all, and half of the lines came more than 40 seconds after their ball. A tab in the background, or one on which nothing has moved for ten minutes, says so over its socket (`{"type":"look","on":false}`) and then counts as a viewer, but not as an audience.

**When no model has a free call left,** rules answer alone. They only speak if they understand every word of a question, so one about somebody else is refused and not guessed at. Hindi and Hinglish are turned into the English the rules are written in, word by word: "aakhri over mein kitne run aaye" is read as "last over in how many runs came". Of the more than 250 questions in the tests they answer or rightly refuse all but 3, and none wrongly.

**Free limits decide who does what.** Most of the commentary is many calls that nobody waits for, so it goes to Gemma 4, whose free limit is the highest. Chat needs a verdict and no words, so it goes to a decision model, which answers four yes/no questions with probabilities. Questions about the match get Flash-Lite. On a day that has used it up, the rules answer what they know, and Gemma takes the odd ones: a few a minute with a shortened list of facts, because its free limit counts words and commentary needs its share. Innings summaries are few, so they go to the bigger Flash models, whose 20 free requests a day would not last for anything else. Gemma is often overloaded, so a failed call is tried again after 5 seconds. What commentary may take from the quick models is an allowance kept in the database, so a server that wakes up ten times a day does not start it afresh.

**A second company is a spare, not a first choice.** With a Groq key (one key, two writers with a limit each), the second model to be asked is always Groq's, because when one of Google's is down the others often are too. It takes over chat, questions, summaries and borrowed commentary, even if Google only hangs. It does not go first: in December 2026 its free plan allows 100 requests a day per model, where the decision model that judges chat allows 10,000. It also counts words by the minute, so it is sent the short list of facts. OpenRouter's free router, 50 requests a day, comes last.

| Job | First | Then |
|---|---|---|
| Chat | `gemini-decision-2` | Groq, other Gemini models, OpenRouter, the word list |
| Questions | `gemini-3.5-flash-lite` | Groq, other Gemini models, OpenRouter, rules |
| Commentary, newest balls, somebody looking | `gemini-3.1-flash-lite` | Groq's `qwen3.8-27b` and `gpt-oss-120b`, `gemini-3.5-flash-lite`, OpenRouter |
| Commentary, everything else | `gemma-4-26b-a4b-it` | The template line stands all along |
| Innings summary | `gemini-3.8-flash` | Groq, other Gemini models, OpenRouter, rules |

**Questions are shared.** Fans ask the same things. The model's choice of facts is kept for half an hour and shared by everybody asking; the sentences, and every number in them, are made afresh each time. A choice that depends on the moment, such as over 7 for "the over they just finished", is good for one ball only.

**Moderation fails safely.** If the provider's own filter refuses even to show a message to the model, the message is blocked. If no model can judge it within 3 seconds, the message goes out, is judged again after 0, 20, 60, 180 and 600 seconds until there is a verdict, and is taken down should that be no.

Models are raced, not queued. If the first fails, or has not answered in a second, the next is asked too and the first good answer wins. After 4 seconds the rules answer instead. Each model has its own circuit breaker: a busy one rests for seconds, a 429 is obeyed for as long as it asks, a refused key is left alone, and one request that was too long or came out garbled counts for nothing.

## The forecasts (`cricket/forecast.py`)

**The win chance** is made from runs, balls and wickets left, and nothing else: how many runs a side in this position is likely to add, how far such forecasts tend to miss, and what is needed. The ten numbers in it were fitted to 4,000 simulated matches and tested on 4,000 others:

| In a chase, where it says | 4% | 15% | 25% | 35% | 45% | 55% | 65% | 75% | 85% | 95% |
|---|---|---|---|---|---|---|---|---|---|---|
| the side goes on to win | 4% | 15% | 26% | 36% | 45% | 56% | 67% | 76% | 87% | 96% |

In the first innings it is within 6 points. Before, the numbers were guesses, and where it gave a chasing side 45%, that side won 54 of 100. More runs, balls or wickets in hand never lower the chance, which a test checks.

**The model to beat** predicts every over, like a fan: from the phase of the innings, the wickets lost and, in a chase, the rate that is needed. It makes its pick when the over opens, at the first ball of the over before; a fan may wait five balls longer and see more. In 3,000 matches it earns 6.17 points an over. Always saying 6–10 earns 5.93, guessing 4.77. Its pick is stored beside the fan's and shown only after the fan has picked, and the two are compared only on overs that both predicted, so nobody is ahead just for having played more. It is not on the leaderboard, which is for people. A first visitor, alone with the demo match, has somebody to play against, and nobody has to be made up.

`python scripts/forecast.py` repeats these measurements on new matches, and `--fit` the search for the numbers. They know this simulator, not real cricket: for real matches the same script would need real scorecards.

## Real matches

Real scores come from CricketData.org and are kept apart from the simulated matches: their own database row, endpoint and page. The tests, predictions, chat and Ask the match only ever see `demo` and `demo-2`.

* **One request for everyone.** A visit never becomes a request to the provider. Every server reads one copy in the database. Whichever server finds it out of date claims the row, asks once and saves the answer for the rest.
* **A budget that survives restarts.** It is a bucket of 47 requests that refills by 48 a day, stored in the same row, so no 24 hours can use more than 95. Nothing is asked while nobody is looking.
* **Honest about age.** The page says how old the scores are. After 45 minutes without an update it stops calling a match "on now". A match that should have started but has no score yet says exactly that. A failed provider is asked again after 10 minutes, a refused key after an hour, a changed key at once.
* **The key stays on the server.** The provider takes it in the address and repeats it in error messages, so neither is ever logged or returned.

There is no ball-by-ball for real matches: scores that are minutes old cannot drive predictions that lock when an over starts.

## Security

* **Passwords** are hashed with Argon2id, one at a time on a low-priority thread, so a rush of sign-ups does not hold up the balls. `scripts/rush_test.py` has 50 people sign up at the same moment, and GitHub runs it against a container as weak as Render's free plan. Roles are read from the database on every request, never from the token, and nobody can sign up as admin.
* **Signing in** gives a token that is good for 7 days. It carries a number that is also in the account. A new password, a recovery code or "sign out on all other devices" raises the number, and every older token stops working at the next request.
* **A forgotten password** is replaced with a recovery code, since the app sends no e-mail. A fan makes one under their name, with their password; it has 79 random bits, is stored as a hash and works once. Changing or deleting an account asks for the password again, so a phone left on a table is not enough.
* **Guessing** is limited per account and address, and per account from anywhere. Only wrong passwords count. The address is the one our own proxy saw: on Render `CF-Connecting-IP`, which Cloudflare always overwrites; elsewhere the last entry of `X-Forwarded-For`. Everything before it is written by the visitor.
* **Input:** requests over 32 KB and socket messages over 16 KB are refused, sockets that flood are closed, and invisible or direction-changing characters are removed before anything is stored.
* **Pages** allow exactly the scripts that were built, by hash. Push subscriptions are only accepted for real push services, so the server cannot be made to call other addresses.

## What is kept (`services/accounts.py`)

The page `/privacy` tells fans what is stored, for how long, and that chat and questions go to an AI company. The code keeps those promises: once an hour, messages that are no longer shown (6 hours in public, 7 days in a room) and guests whose sign-in has run out are deleted. A fan who deletes an account takes everything along at once, also from open screens. A room goes on if somebody else is in it. A guest who signs up stays the same row, so points, predictions and rooms come along. The server's log, which the host keeps for days, has no visitor's address and no room code in it.

## Changing the database (`migrations.py`)

At start-up the database is compared with the models. Tables that are missing are made, and columns that were added to a model later are added to the table, all in one transaction, before the server answers its first request. A lock lets one server do it while the others wait. So the models are the only place where the shape of the data is written down, and a test starts from the first live version's tables and must end with the same ones as a new database. Renaming, dropping or converting a column is not covered; the first time that is needed is the time for a tool such as Alembic.

## Known limits

* Balls are kept for the last 4 matches per fixture (30 to 40 minutes of `demo`). A fan away longer starts at the current match. Results, predictions and chat are kept.
* `demo` loops, so `seq` keeps rising from one match to the next and each match has a `round` number.
* The AI's commentary is free text, and the checks stop only what somebody has thought of. Of the last 225 live lines read by hand none was clearly false, 4 were debatable and about 14 clumsy; a few hours earlier it was 9 false ones in 300.
* The free AI models are overloaded at times. Then an AI line comes later than the 10 seconds it takes otherwise, up to a minute, and a few balls keep the line from the templates.
* No e-mail is ever sent, so nobody proves that an address is theirs, and a password is lost with it if no recovery code was made.
* Guests can make new accounts to get around the per-fan chat limit. Account creation is itself limited per address.
