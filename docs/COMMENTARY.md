# The commentary engine

Every ball gets a line written on the server from a bank of templates, before the ball is saved and sent. It needs no network, costs nothing and cannot fail because Google is busy. In the background the AI then tries to write a better one, and replaces ours only if it does.

```mermaid
flowchart TD
  ball[Ball and the innings so far] --> engine[CommentaryEngine<br/>what happened, what it means]
  bank[(commentary_templates.json)] --> engine
  engine -->|saved and sent with the ball| fan[Every fan]
  engine -->|in the background, with two of our lines as the voice| ai[AI writes two]
  ai --> checks[Ten checks, and a second AI]
  checks -->|the first good one, milestone kept| fan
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

## How the AI's line is made (`services/commentary.py`)

A ball keeps our own line until the AI writes a better one.

**What the AI gets.** For each ball: who bowled, who batted, what happened, and two of our own lines that would fit this ball, as the voice to write in. A figure comes along only at a turning point, such as a wicket, an expensive over or the last 30 balls of a chase, because a model that always hears the score does little more than read it out. It also hears the words of the last twelve lines, so that it finds others. It writes two lines for each ball.

**What happens to them.** They are taken in turn, and the first one that gets through all of this is shown:

1. It has no word that would be rude about a player.
2. The ten checks below find nothing false in it.
3. It says something: at least two words that are neither in the description of the ball nor said about every other ball, no figure that nobody gave it, and no scoreboard that keeps ticking (`bland`).
4. It is not one of our two lines with a word changed (`copied`).
5. None of its phrases was used in the last twelve balls (`_worn`). Facts are no phrases: "35 needed from 20" may be said as often as it is true.
6. A second model doesn't object (`commentary_judge.py`). It writes nothing. It only says how likely it is that a line is made up or clumsy, and from 70% or 60% on the line is not shown. If it doesn't answer within 3 seconds, the checks have the last word.

If neither line gets through, the ball is asked about again, up to five times in all, each time with two other lines as the voice. If that brings nothing, ours stays for good.

| Check (`commentary_checks.py`) | Refuses, for example |
|---|---|
| `strangers` | names from outside the ball, records, crowds, other days |
| `sentence` | "Nash still 15 from 14; 86/5", and "A quick single dabs it to third man" |
| `players` | "Gill's single brings Nash to 20" when Gill bowled |
| `shots` | a drive that was a cut, "lovely shot" for an edge, a four that was none |
| `places` | "works it to fine leg" for a ball that went to midwicket |
| `claims` | "comes back for two" after a single, "hits it hard" for a ball that was defended, "gives him width" for a flick, "the required rate drops" when it rose, "cruising" at a win chance of 40%. A table in `commentary_claims.py`: the words, the test of the ball, the reason |
| `standing` | "stays on 20" after a run, "keeps the strike" after a single |
| `moment` | a chase in the first innings, the end of an over or innings that goes on, a side that is "reeling" at 177/5 |
| `wickets` | a wicket that did not fall, or fell in another way |
| `numbers` | "9 needed" when 9 is what the over went for, and "the target is 39" when 39 is what is left |

The last lines that were refused are at the bottom of [/proof](https://cricpulse-9md0.onrender.com/proof), with the reasons.

### How it came to this

* **23 December 2026.** A second model joined, and for a few hours a quarter of the AI's lines were wrong or unreadable. It read "Gill to Nash, 1 run" and took Gill, the bowler, for the batter. Since then the model is told who is who, and the ten checks exist. Reading live lines found the mistakes that had been made already. Writing 157 false ones to get past the checks found more: 87 got through at first.
* **25 December, morning.** Hardly any line was false by the checks, but the feed was dull. 65% of the AI's lines read out a figure and 75% said nothing that the ball itself didn't, by the measure used now. They replaced better lines of ours, on purpose: "a dull AI line is still an AI line". And of 230 lines read with fresh eyes, about 1 in 12 was false or garbled in a way no check knew.
* **25 December, afternoon.** The model hears two of our lines for every ball, and has to beat them. Nearly every ball still gets an AI line at the first or second try. Of 343 lines that were read since then, 4 were false and about 14 clumsy. The four, such as "a tricky one that nipped away late", became rules.

The real lines among the tests, 506 of them, are in `backend/tests/commentary_lines.jsonl`, each marked good, false or broken. Another 253 false ones are made up. All 814 templates pass the same checks. `python scripts/commentary_check.py https://your-app` runs the checks on a running app and prints lines to read, because checks only find the mistakes that somebody has thought of.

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
