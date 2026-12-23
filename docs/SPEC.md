# What we are building, and what changed from the first prompt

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
