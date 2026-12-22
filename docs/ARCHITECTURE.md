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

## Realtime (`hub.py`)

Each match has one append-only log. Each connection is a cursor into it with one writer task. A new fan, a live fan and a reconnecting fan run the same loop from different starting points, so there is no moment of "switching from replay to live" where a ball can be lost or doubled. A slow phone holds back nobody.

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
| Ask the match | Return ids of facts | The server prints the facts. Unknown ids are dropped. No ids means a refusal. |
| Commentary | Write a line per ball | Every number, name, four, six and wicket is checked against that ball. A bad line is replaced by a rule-written one. |
| Innings summary | Pick 3 of about 8 highlights, write a headline | Highlights are facts. Headlines with numbers or unknown names are rejected. |
| Moderation | Say allow or block | Rules run first and always. If the AI is down, chat continues on rules. |

Every ball is saved together with a rule-written line, so none can lose it in a restart, and the AI's line replaces it when it arrives. AI commentary is batched (5 calls a minute), pauses when nobody is watching, and has its own daily allowance, so it can never use up the quota that questions and moderation need.

Models are raced, not queued. A question goes to the big model first; if it fails, or has not answered in a second, the next model is asked too and the first good answer wins. After 4 seconds the rules answer instead. Each model has its own circuit breaker: a busy one rests for seconds, a 429 is obeyed for as long as it asks, and a refused key is left alone.

## Real matches

Real scores come from CricketData.org and are kept apart from the simulated matches: their own database row, endpoint and page. The tests, predictions, chat and Ask the match only ever see `demo` and `demo-2`.

* **One request for everyone.** A visit never becomes a request to the provider. Every server reads one copy in the database. Whichever server finds it out of date claims the row, asks once and saves the answer for the rest.
* **A budget that survives restarts.** It is a bucket of 47 requests that refills by 48 a day, stored in the same row, so no 24 hours can use more than 95. Nothing is asked while nobody is looking.
* **Honest about age.** The page says how old the scores are. After 45 minutes without an update it stops calling a match "on now". A failed provider is asked again after 10 minutes, a refused key after an hour, a changed key at once.
* **The key stays on the server.** The provider takes it in the address and repeats it in error messages, so neither is ever logged or returned.

There is no ball-by-ball for real matches: scores that are minutes old cannot drive predictions that lock when an over starts.

## Known limits

* Balls are kept for the last 4 matches per fixture (about 40 minutes of `demo`). A fan away longer starts at the current match. Results, predictions and chat are kept.
* `demo` loops, so `seq` keeps rising from one match to the next and each match has a `round` number.
* Tables are created at start-up. There are no migrations yet.
* Guests can make new accounts to get around the per-fan chat limit. Account creation is itself limited per address.
