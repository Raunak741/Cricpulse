import assert from "node:assert/strict";
import test from "node:test";
import { ageText, byState, dayText, startText } from "../src/lib/real.ts";

const at = (d: number, h: number, m = 0) => new Date(2026, 11, d, h, m).getTime();

test("start times read the way people say them", () => {
  const now = at(23, 14);
  assert.match(startText(at(23, 19, 30), now), /^Today, 7:30\s?pm$/i);
  assert.match(startText(at(24, 0, 5), at(23, 23, 55)), /^Tomorrow, /); // ten minutes away, but tomorrow
  assert.equal(dayText(at(22, 23, 59), at(23, 0, 1)), "Yesterday");
  assert.match(startText(at(22, 9), now), /^Yesterday, 9:00\s?am$/i);
  assert.match(startText(at(26, 9, 30), now), /^Sat.*26.*Dec.*, 9:30\s?am$/i);
});

test("ages are rounded, and never claim to be fresher than they are", () => {
  assert.deepEqual([0, 89, 90, 3000, 3600, 90_000].map(ageText), [
    "Updated just now",
    "Updated just now",
    "Updated 2 min ago",
    "Updated 50 min ago",
    "Updated 1 h ago",
    "Updated more than a day ago",
  ]);
});

test("matches are grouped and keep their order", () => {
  const now = at(23, 4),
    m = (id: string, state: string, startsAt = now - 1) => ({ id, state, startsAt }) as never;
  const g = byState(
    [
      m("a", "live"),
      m("b", "finished"),
      m("c", "live"),
      m("d", "upcoming", now + 60_000),
      m("e", "upcoming", now - 45 * 60_000),
    ],
    now,
  );
  assert.deepEqual(
    [g.live.map((x) => x.id), g.upcoming.map((x) => x.id), g.finished.map((x) => x.id)],
    [["a", "c", "e"], ["d"], ["b"]],
    "a match that should have started is not called upcoming",
  );
});
