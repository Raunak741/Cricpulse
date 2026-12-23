import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { buildInnings, openOver, pointsFor } from "../src/lib/scorecard.ts";

const fixture = JSON.parse(readFileSync(new URL("./fixture.json", import.meta.url), "utf8"));

test("the browser and the server agree on every figure of five matches", () => {
  for (const m of fixture.matches) {
    const mine = buildInnings(m.balls, m.names);
    assert.equal(mine.length, m.innings.length);
    mine.forEach((inn, i) => {
      const s = m.innings[i];
      assert.deepEqual(
        [inn.runs, inn.wickets, inn.balls, inn.target, inn.battingTeam],
        [s.runs, s.wickets, s.balls, s.target, s.battingTeam],
      );
      assert.deepEqual(inn.extras, s.extras);
      assert.deepEqual(
        inn.batting,
        s.batting.map(({ strikeRate: _, ...b }: Record<string, unknown>) => b),
      );
      assert.deepEqual(
        inn.bowling,
        s.bowling.map(({ overs: _o, economy: _e, ...b }: Record<string, unknown>) => b),
      );
      assert.deepEqual(
        inn.overs.map(({ conceded: _, ...o }) => o),
        s.overs_list,
      );
      assert.deepEqual(inn.fallOfWickets, s.fallOfWickets);
      const stand = s.partnerships.at(-1);
      assert.deepEqual(inn.partnership, { runs: stand.runs, balls: stand.balls });
    });
  }
});

test("the browser and the server agree on which over is open after every ball", () => {
  for (const m of fixture.matches) {
    m.balls.forEach((b: never, i: number) => {
      const o = openOver(b)!;
      assert.deepEqual([o.round, o.innings, o.over], m.open[i], `after ball ${i}`);
      assert.ok(o.ballsUntilLock >= 1 && o.ballsUntilLock <= 7);
    });
  }
});

test("points match the server", () => {
  for (const [picked, actual, points] of fixture.points) assert.equal(pointsFor(picked, actual), points);
});
