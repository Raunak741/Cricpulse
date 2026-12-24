# The commentary engine

Every ball gets a line written on the server from a bank of templates, before the ball is saved and sent. It needs no network, costs nothing and cannot fail because Google is busy. The AI then replaces that line in the background.

```mermaid
flowchart TD
  ball[Ball and the innings so far] --> engine[CommentaryEngine<br/>what happened, what it means]
  bank[(commentary_templates.json)] --> engine
  engine -->|saved and sent with the ball| fan[Every fan]
  engine -->|in the background| ai[AI writes a livelier line]
  ai -->|checked, milestone kept| fan
```

## What changed from the first brief

The brief asked for a template engine that replaces the AI. Where it disagreed with the assignment or with the data we have, this is what was built.

| The brief said | Now | Why |
|---|---|---|
| Templates for 90% of balls, AI only for rare ones | Templates for every ball at once, AI for every ball after that. `COMMENTARY_AI=key` or `off` gives the brief's version | Rule M6 of the assignment is mandatory: "one line of AI commentary for every ball". |
| `data/commentary_templates.json` in the root | `backend/app/data/` | The Docker image copies only `backend/app`. In the root the live server would not find the file. |
| Never repeat the last 3 templates | That, and a line rests until half of its group has been used | With 10 lines and only 3 blocked, the same dot-ball line is back within minutes. |
| "Stateless or Redis" memory | In memory, per match | Only one server bowls a match at a time. After a restart one line may come back early, which is harmless. |
| Fallback defaults for missing data | Names fall back to "the batter" and so on. A template with a missing **number** is skipped | A default number is an invented score. |
| Lines for edges, yorkers, upper cuts | Used only if the ball says so. The simulator now bowls them. An edge is never praised as a good shot | Commentary must come from the ball data only. |
| `{batter}` for every wicket | `{out}` is whoever is out | In a run out that can be the batter at the other end. |
| Combine or prioritise milestones | Up to two, most important first, and the same number is not said twice | One six can bring up a fifty, the team's 150 and the win. |
| `close_finish` under 10 runs | Under 10 runs **and** at most 12 balls left, or one wicket | 8 needed from 50 balls is not a close finish. |
| AI for "DRS overturns" | AI flag for collapses, hat-tricks, hundreds, big swings, big overs, ends of innings | There are no reviews in our data. |
| 44 kinds of event | 68, with 814 lines | Missing were: 5 runs, wides and no-balls with runs, catches by the keeper, diamond duck, four wickets, wicket maiden, a hat-trick denied, collapse, all out, a tie, the end of a stand, runs of dots or boundaries, big and tidy overs, the start of an innings or chase. |

`super_over_ball` is in the bank because the brief asks for it. The demo has no super overs (a tie is a tie), so it only speaks if a ball carries `"superOver": true`.

## How a line is made (`services/commentary_engine.py`)

1. **Read the ball.** Names, scores and tags such as `chase`, `death`, `edged`, from the ball and the innings so far. Figures that need the whole innings (stands, bowling figures, hat-tricks) are left out if part of it is missing, because counting from a part would be wrong.
2. **Find the moments.** Fifty, hat-trick, collapse, last over and so on, in order of importance.
3. **Pick the words.** Only templates whose tag fits and whose numbers are all known, least recently used first. The choice is random but seeded by match and ball, so the same match always reads the same.
4. **Join them.** What happened, then what it means: "Clean as you like. Fifty for Iyer, 52 (34)."

When the AI's line arrives it replaces what happened and **keeps the milestone**. The AI is not allowed to claim fifties or hat-tricks itself, because it only sees one ball; the engine counts them.

## What the AI is told, and what is checked

On 23 December 2026 a second model joined, and for a few hours about a quarter of the AI's lines were wrong or unreadable. Of 260 random lines, all of them read, 27 were false and about 40 were notes instead of sentences. Two causes:

* **What it was told.** "Gill to Nash, 1 run" and a score without a name. The new model took Gill, the bowler, for the batter: "Gill nudges a single". Now `told` names the bowler and the batter as such. It also gives each ball only a fact or two, in turn, because a model that hears the score every time does little more than read it out.
* **What was checked.** Whether a name belongs to the ball, but not whether that player could have done it. Now `commentary_checks.py` asks ten questions of every line, and says in plain words what is wrong:

| Check | Refuses, for example |
|---|---|
| `strangers` | names from outside the ball, records, crowds, other days |
| `sentence` | "Nash still 15 from 14; 86/5", and "No run, India need 56 from 29 balls", which the fan has just read |
| `players` | "Gill's single brings Nash to 20" when Gill bowled |
| `shots` | a drive that was a cut, "lovely shot" for an edge, a four that was none |
| `places` | "works it to fine leg" for a ball that went to midwicket |
| `claims` | "comes back for two" after a single, "finds the fence" for two runs, "a free hit" after a dot, "the required rate drops" when it rose, "cruising" at a win chance of 40% |
| `standing` | "stays on 20" after a run, "keeps the scoreboard ticking" after a dot |
| `moment` | a chase in the first innings, the end of an over or innings that goes on, a side that is "reeling" at 177/5 |
| `wickets` | a wicket that did not fall, or fell in another way |
| `numbers` | "9 needed" when 9 is what the over went for |

After that went live, 70 new lines had 2 false ones ("the debutant", "a dead ball") and 5 that only read out the score. The checks had also refused good lines, such as "Reddy's yorker is dug out", for the word "out". Both are fixed.

The next 70 again had 2 false ones: a ball to midwicket was said to have gone to fine leg. Nobody had thought of asking where the ball went, so `places` does now. And they were true but all alike: every eighth line said "finds the gap". A model does not remember what it wrote ten seconds ago. So it is told the words of the last twelve lines, and a line that uses one of their phrases again is sent back (`phrases`, and `_worn` in `commentary.py`). Facts are no phrases: "35 needed from 20" may be said as often as it is true.

Then 300 lines, all of them read: about 9 false ones, 3 in 100, and again of kinds nobody had thought of, such as "a brace of runs" for a single. Reading only finds the mistakes that were made already. So the next step went the other way: 157 false lines, written to get past the checks, for fifteen kinds of ball. 87 got through. Now `commentary_claims.py` holds a table with one row for each kind of claim: the words, the test of the ball, and the reason for the log. None of the 157, and of the 7 added since, gets through any more, and of the 300 real lines it refuses the 20 that are wrong or garbled, and no good one. The same was done for the headline of an innings: 60 false ones, 10 of which got through before.

The 79 lines after that: 1 false ("stuck on 0", he had 7), 2 debatable, 1 with broken grammar. And the 120 after those: none clearly false, 2 debatable, about 7 clumsy, on a free server with free models. All of them are tests now. Some will still be wrong, because a table only knows the claims somebody has thought of.

The lines in `backend/tests/commentary_lines.jsonl` are real, 486 of them, each marked good, false or broken, and every one is a test. All 814 templates pass the same checks. `python scripts/commentary_check.py https://your-app` does the same for a running app and prints lines to read, because checks only find the mistakes that somebody has thought of.

## Plugging it in (`services/live.py`, `Runner._bowl`)

```python
nxt, ball = state.play(next_delivery(state, self.rng, force), at=now_ms())
ball["commentary"], ball["commentarySource"] = engine.generate(ball, nxt.balls).text, "rules"
# then: saved in one transaction, sent to every WebSocket, and only after that the AI is asked
```

`generate` returns a `Line`: `text`, the `templates` used, the `milestone` part, and `requires_ai_insight`.

| `COMMENTARY_AI` | What the AI writes |
|---|---|
| `all` (default) | Every ball, as the assignment demands |
| `key` | Only balls with `requires_ai_insight`, about 1 in 20 |
| `off` | Nothing |

## What checks the templates (`tests/test_commentary_engine.py`, `test_commentary_truth.py`)

* Whole simulated matches, where **every template that fits a ball**, not only the one picked, goes through the same checks as the AI's lines.
* Fifties, stands, spells and maidens are compared with the scorecard, which counts them separately.
* Hat-tricks, ducks, last overs, ties and every kind of extra and dismissal, each with balls made up for it.
* No sentence comes back within three, a dot-ball line rests for at least eight dots, and no line is longer than 180 characters.

A line takes about 0.1 ms on a laptop.

## Adding lines

Edit `backend/app/data/commentary_templates.json`. Each event has groups: `any` always fits, the others only if the ball has that tag. The server checks every tag and placeholder when it starts, and the tests check that each event keeps at least 8 lines, 4 of them without numbers.
