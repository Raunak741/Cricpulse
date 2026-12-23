import assert from "node:assert/strict";
import test from "node:test";
import { board } from "../src/lib/standings.ts";
import type { Standing } from "../src/types/index.ts";

test("every fan sees their own place, also behind the best ten", () => {
  const rows = Array.from({ length: 30 }, (_, i) => ({ userId: `u${i + 1}`, rank: i + 1 }) as Standing);
  const at = (rank: number) => board(rows, { userId: `u${rank}`, rank } as Standing);
  assert.equal(at(1).top.length, 10);
  assert.equal(at(1).mine, null, "in the list already");
  assert.equal(at(10).mine, null);
  assert.equal(at(11).mine?.rank, 11, "it was looked for among all hundred rows, found at 11, and not shown");
  assert.equal(at(30).mine?.rank, 30);
  assert.equal(at(250).mine?.rank, 250, "not even among those the server sent");
  assert.equal(board(rows, null).mine, null, "nobody has joined");
});
