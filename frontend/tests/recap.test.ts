import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { recap, WORTH_TELLING } from "../src/lib/recap.ts";
import type { Ball } from "../src/types/index.ts";

const { matches } = JSON.parse(readFileSync(new URL("./fixture.json", import.meta.url), "utf8")) as {
  matches: { balls: Ball[] }[];
};
const team = (code: string) => ({ IND: "India", AUS: "Australia", ENG: "England", NZ: "New Zealand" })[code] ?? code;

test("after every absence in five matches, the figures are the difference between then and now", () => {
  let told = 0;
  for (const { balls } of matches) {
    for (let from = 0; from < balls.length - WORTH_TELLING; from += 9) {
      const before = balls[from]!;
      for (const gone of [5, WORTH_TELLING, 30, 150]) {
        const now = balls.slice(0, from + gone + 1),
          last = now.at(-1)!;
        const said = recap(before, now, team);
        if (last.seq - before.seq < WORTH_TELLING) {
          assert.equal(said, null, "two overs are still on the screen");
          continue;
        }
        told++;
        const missed = last.seq - before.seq,
          total = (b: Ball) =>
            b.innings === 2 ? b.score.runs + balls.findLast((x) => x.innings === 1)!.score.runs : b.score.runs;
        assert.ok(said!.title.startsWith(`You missed ${missed} balls: `));
        assert.equal(
          said!.title.match(/: (no|\d+) runs?/)![1],
          String(total(last) - total(before) || "no"),
          "runs in both innings together",
        );
        assert.ok(said!.lines[0]!.includes(`${last.score.runs}/${last.score.wickets}`));
        assert.ok(!said!.lines.join(" ").match(/undefined|NaN/));
        assert.ok(said!.wickets.length <= 3 && said!.wickets.every((b) => b.isWicket && b.seq > before.seq));
        if (last.result) assert.ok(said!.lines.includes(`${last.result.text}.`));
      }
    }
  }
  assert.ok(told > 200);
});

test("whoever comes back from the other match is not told that a new one has begun", () => {
  const { balls } = matches[0]!;
  const there = { ...balls[0]!, matchId: "demo-2", round: 3, seq: 1 };
  assert.notEqual(
    recap({ ...there, matchId: balls[0]!.matchId }, balls, team),
    null,
    "in the same match it would be told",
  );
  assert.equal(recap(there, balls, team), null);
});

test("a match that ended meanwhile is told by its result, if it was the one the fan was watching", () => {
  const old = matches[0]!.balls.at(-30)!;
  const next = matches[0]!.balls
    .slice(0, 20)
    .map((b, i) => ({ ...b, round: old.round + 1, seq: old.seq + 40 + i })) as Ball[];
  const previous = { round: old.round, result: { text: "India won by 6 wickets" } };
  const said = recap(old, next, team, previous)!;
  assert.equal(said.title, "A new match has begun");
  assert.equal(said.lines[0], "India won by 6 wickets.");
  assert.equal(recap(old, next, team, { ...previous, round: old.round + 5 })!.lines.length, 1);
  assert.equal(recap(old, next, team, null)!.lines.length, 1);
});
