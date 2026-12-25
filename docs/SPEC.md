# The assignment, point by point

Where to see each point on the [live site](https://cricpulse-9md0.onrender.com), and what proves it. GitHub runs the tests at every push.

| Point | See it | Proof |
|---|---|---|
| **M1** Sign up, log in, roles on the server | **Join**, then *Sign up*. Afterwards press your name | `test_contract.py` (nobody can sign up as admin, `simulate` is for admins), `test_accounts.py`, `test_security.py` |
| **M2** Every ball stored with a number, the score right to the ball | The scoreboard and the *Scorecard* tab | `test_engine.py` counts whole matches again. `test_the_score_can_be_recounted_from_ball_one` does it from outside, over the API. `scorecard.test.ts` compares the browser with the server on every figure |
| **M3** Every fan within a second, and nothing missed after a lost network | [/proof](https://cricpulse-9md0.onrender.com/proof): *Send in 50 fans* and *Cut my connection*. On the match page, the number beside *Live* is the delay of each ball | `test_sockets.py`, `feed.test.ts`. `scripts/load_test.py`: 50 fans on the live link, 99% within 0.16 s, slowest ball 0.32 s. On GitHub 2,000 fans on two servers, slowest 0.28 s. Nobody missed a ball |
| **M4** Predict the next over: locked at its first ball, one each, 10 and 3 points | *How many runs in over …?* and the leaderboard. On [/proof](https://cricpulse-9md0.onrender.com/proof): *Try to cheat* | `test_predictions.py`: twenty taps at once make one prediction, and none lands after the ball that locks it |
| **M5** Chat, 5 messages in 10 seconds, abuse gets 422 | *Fan chat*. Send six messages quickly, or an insult | `test_chat_realtime_rate_limit_and_moderation`. In `test_ai.py` abuse in English, Hindi and Hinglish, and banter that must pass |
| **M6a** A line of AI commentary for every ball, from its data only | Lines with a star are the AI's. Every ball has a line from the start. At the bottom of [/proof](https://cricpulse-9md0.onrender.com/proof) is what the AI was not allowed to say | 506 real lines, and 269 false ones made up to fool them, are the tests of ten checks, and a second model has a vote ([how](COMMENTARY.md)). `scripts/commentary_check.py` prints lines of a running app to read yourself |
| **M6b** Questions, no invented number, refusal if the data has no answer | *Ask the match*: "Sum up the match in one line", then "How many runs did Kohli score?" | `test_ai.py` with more than 250 questions in English, Hindi and Hinglish, and a model that lies on purpose; `test_facts_recount.py` counts every figure a second time from the bare list of balls |
| **M7** Phones, loading, empty and error states, keyboard, screen readers | Any phone from 320 pixels. `Tab` through the page | `e2e.mjs`: every section on phone and laptop goes through axe (WCAG 2.2 AA), without a network and with a sleeping server too |
| **G1** Two servers with Redis | `docker compose up --build`, ports 8000 and 8001 | `test_cluster.py`, `scripts/cluster_check.py`; GitHub takes one of the two away while fans watch |
| **G2** Innings summary with 3 highlights | Under *Who's winning*, after an innings | `test_commentary.py`, `test_commentary_checks.py` |
| **Bonus** Wicket alerts, also with the app closed | The bell at the top | `test_push.py` encrypts, signs, delivers and decrypts one |
| **Bonus** Installs, and shows the scorecard offline | Install it, then switch to flight mode | `e2e.mjs`, parts `offline` and `asleep` |
| **Bonus** Ask by voice | The microphone beside the question | `e2e.mjs`: a spoken question is answered on screen and out loud |

Not asked for, but there: a [model to play against](../ARCHITECTURE.md#win-chance-and-the-model-to-beat), a win chance that was measured, private watch rooms, "You missed 18 balls", a [page to put the site to the test](https://cricpulse-9md0.onrender.com/proof), real scores on a page of their own, and account care with a [privacy page](https://cricpulse-9md0.onrender.com/privacy).

# What changed from the first prompt

Two briefs came in: the assignment ("Krikbuzz Live", with a tested contract) and a product prompt ("CricPulse AI"). Where they disagree, **the contract wins**, because it is what gets tested. This file records each decision.

| First prompt said | Now | Why |
|---|---|---|
| Nickname sessions, no sign-up | Email accounts with bearer tokens and server-side roles, **plus** a one-tap guest account | The contract needs `signup`, `login`, `fan` and `admin`. Guests are ordinary fan accounts, so nothing is special-cased. |
| Over buckets 0–6, 7–11, 12+ worth 25–40, with a 1.5x streak | 0-5, 6-10, 11+ worth 10 / 3 / 0, no multiplier | Contract rule M4. A multiplier would make the leaderboard wrong. Streaks are shown, not scored. |
| Next-ball predictions on the same leaderboard | Kept as "Call the next ball", with its own table | Mixing the two would corrupt the tested leaderboard. |
| Ball every 3.5 s, with pause | Every 2.5 s; a pause ends by itself after 60 s | "At least one ball every 3 seconds, looping forever." |
| Simulator controls for everyone | Admin only | Contract: `simulate` is admin only. |
| Chat: 1 message per 1.5 s, word filter | 5 per 10 s, rules then AI, HTTP 422 | Contract rule M5. |
| `gemini-3.8-flash` for everything | The model whose free limit fits the job | 20 free requests a day would not last ten minutes of commentary. |
| Separate web and API containers | One image, one origin | The tests hit one live link for `/api/*` and `/ws`. It also removes CORS and proxy failure modes. |
| One model provider | Gemini first, Groq as a spare, OpenRouter last | Google's free models are overloaded at busy hours. Groq's 100 free requests a day are too few to go first. |
| `google-genai` SDK | Plain HTTPS calls to Gemini, Groq or OpenRouter | One small client with a shared timeout, quota breaker and fallback across providers. |
| Model writes the answer from context | Model **chooses facts**; the server writes every number | "Never inventing a number" becomes a property of the design. |
| Real player names | Fictional players | A model cannot recall career statistics for people who do not exist, and no real person is given a made-up score. |
| Sportmonks adapter | Real scores from CricketData.org, on a page of their own | Sportmonks needs a paid token. The free service gives scores minutes late, 100 requests a day: enough for a score list, not for ball-by-ball. The tested `demo` match stays simulated, because real cricket has gaps, breaks and days without play. |
| Demo match shown as simply "Live" | Labelled "Demo" wherever its score appears | Its teams share names with real ones, so a visitor could take the score for real. |

Unchanged: the Stadium Twilight palette, fonts, three-column desktop, sticky mini score, bottom navigation, watch rooms, win probability, over chart, matchup and turning point, PWA.
