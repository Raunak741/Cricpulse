import assert from "node:assert/strict";
import test from "node:test";
import { audience, IDLE_MS } from "../src/lib/audience.ts";

test("a page counts as watched while it is on screen and somebody has moved in the last ten minutes", (t) => {
  t.mock.timers.enable({ apis: ["setInterval", "Date"] });
  const page = new EventTarget() as EventTarget & { visibilityState: string },
    windows = new EventTarget();
  page.visibilityState = "visible";
  Object.assign(globalThis, { document: page, window: windows });
  const said: boolean[] = [],
    stop = audience((on) => said.push(on));
  assert.deepEqual(said, [true]);
  t.mock.timers.tick(IDLE_MS - 60_000);
  windows.dispatchEvent(new Event("scroll"));
  t.mock.timers.tick(IDLE_MS - 60_000);
  assert.deepEqual(said, [true], "whoever scrolls now and then is still there");
  t.mock.timers.tick(120_000);
  assert.deepEqual(said, [true, false], "nothing has moved for ten minutes");
  windows.dispatchEvent(new Event("pointermove"));
  assert.deepEqual(said, [true, false, true], "back at the first sign, without waiting for the clock");
  page.visibilityState = "hidden";
  page.dispatchEvent(new Event("visibilitychange"));
  assert.deepEqual(said, [true, false, true, false]);
  stop();
  page.visibilityState = "visible";
  page.dispatchEvent(new Event("visibilitychange"));
  assert.equal(said.length, 4, "and it stops when told to");
});
