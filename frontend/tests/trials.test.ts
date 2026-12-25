import assert from "node:assert/strict";
import test from "node:test";
import { cheat, faults, loseTheNetwork, sendInFans, type Crowd, type Outage } from "../src/lib/trials.ts";

/** A match that bowls every few milliseconds, and a server that may make mistakes on purpose. */
class Game {
  last = 100;
  open = new Set<Fan>();
  asked: number[] = [];
  spoil: (seqs: number[]) => number[] = (s) => s;
  private timer = setInterval(() => {
    this.last++;
    for (const f of this.open) f.balls([this.last]);
  }, 15);
  connect = (since: number) => {
    this.asked.push(since);
    return new Fan(this, since) as never;
  };
  stop() {
    clearInterval(this.timer);
  }
}
class Fan {
  onopen: unknown;
  onclose: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  private game: Game;
  constructor(game: Game, since: number) {
    this.game = game;
    setTimeout(() => {
      const old = Array.from({ length: game.last - since }, (_, i) => since + 1 + i);
      this.say({ type: "hello", lastSeq: game.last });
      this.balls(game.spoil(old));
      game.open.add(this);
    }, 2);
  }
  say(m: object) {
    this.onmessage?.({ data: JSON.stringify(m) });
  }
  balls(seqs: number[]) {
    for (const seq of seqs)
      this.say({ type: "ball", seq, at: performance.timeOrigin + performance.now(), symbol: "1" });
  }
  send(text: string) {
    const m = JSON.parse(text) as { t: number };
    this.say({ type: "pong", t: m.t, serverTime: performance.timeOrigin + performance.now() });
  }
  close() {
    this.game.open.delete(this);
  }
}
const calm = new AbortController().signal;

test("counts what is missing, double or in the wrong place", () => {
  assert.equal(faults(10, [11, 12, 13]), 0);
  assert.equal(faults(10, []), 0);
  assert.ok(faults(10, [12, 13]) > 0, "one is missing");
  assert.ok(faults(10, [11, 11, 12]) > 0, "one came twice");
  assert.ok(faults(10, [12, 11, 13]) > 0, "two changed places");
});

test("a lost network: asks from the last ball it saw, and gets the rest in order", async () => {
  const g = new Game();
  const steps: string[] = [];
  const o = await loseTheNetwork(g.connect, g.last, 0.05, (s) => steps.push(s.step), calm);
  g.stop();
  assert.deepEqual([...new Set(steps)], ["watching", "away", "back", "done"]);
  assert.equal(g.asked[1], o.before.at(-1)!.seq, "the second connection starts where the first one ended");
  const all = [...o.before, ...o.missed, ...o.after].map((b) => b.seq);
  assert.deepEqual(
    all,
    Array.from({ length: all.length }, (_, i) => all[0]! + i),
  );
  assert.ok(o.missed.length > 10 && o.after.length === 1 && o.faults === 0 && o.took >= 0);
  assert.equal(g.open.size, 0, "nothing stays open");
});

for (const [what, spoil] of Object.entries({
  "loses one": (s: number[]) => s.filter((_, i) => i !== 3),
  "sends one twice": (s: number[]) => s.flatMap((x, i) => (i === 3 ? [x, x] : [x])),
}))
  test(`a lost network: it is seen when the server ${what}`, async () => {
    const g = new Game();
    const last: { o?: Outage } = {};
    const o = await loseTheNetwork(
      g.connect,
      g.last,
      0.05,
      (s) => {
        last.o = s;
        if (s.step === "away") g.spoil = spoil;
      },
      calm,
    );
    g.stop();
    assert.ok(o.step === "done" && o.faults > 0);
    assert.equal(last.o, o);
  });

test("a crowd: every ball reaches every fan, and the first ones do not count until all are in", async () => {
  const g = new Game();
  const seen: Crowd[] = [];
  const c = await sendInFans(g.connect, g.last, 20, 3, (s) => seen.push(s), calm);
  g.stop();
  assert.equal(c.step, "done");
  assert.ok(c.inside === 20 && c.balls.length === 3 && c.balls.every((b) => b.delays.length === 20));
  assert.ok(c.balls.every((b) => b.delays.every((ms, i) => ms >= (b.delays[i - 1] ?? 0) && ms < 200)));
  assert.equal(g.open.size, 0);
});

test("a crowd: a page that is left closes its connections", async () => {
  const g = new Game(),
    leaving = new AbortController();
  setTimeout(() => leaving.abort(), 10);
  const c = await sendInFans(g.connect, g.last, 5, 1e9, () => null, leaving.signal);
  g.stop();
  assert.ok(c.step === "failed" && g.open.size === 0);
});

/** A server with these answers to predictions, in turn. */
function server(answers: (string | null)[]) {
  const calls: { path: string; body?: Record<string, unknown> }[] = [];
  const api = async (path: string, init: { body?: unknown } = {}) => {
    calls.push({ path, body: init.body as Record<string, unknown> });
    if (path.endsWith("/guest")) return { token: "t" };
    if (path.endsWith("/predictions")) {
      const no = answers.shift();
      if (no) throw new Error(no);
      return {};
    }
    if (path.includes("/balls")) return { balls: [{ innings: 1, over: 7 }] };
    return { match: { lastSeq: 50, openPrediction: { round: 1, innings: 1, over: 8, buckets: [] } } };
  };
  return { api: api as never, calls };
}
const TWICE = "You have already predicted over 8";

test("cheating: the late one and all but one of twenty are refused, and the guest is gone", async () => {
  const { api, calls } = server(["That over is locked", null, ...Array(19).fill(TWICE)]);
  assert.deepEqual(await cheat(api), { late: "That over is locked", accepted: 1, refused: 19, why: TWICE });
  const sent = calls.filter((c) => c.path.endsWith("/predictions")).map((c) => c.body);
  assert.deepEqual(sent[0], { innings: 1, over: 7, bucket: "6-10" });
  assert.ok(sent.length === 21 && sent.slice(1).every((b) => b?.over === 8));
  assert.ok(calls.at(-1)!.path.endsWith("/delete-account"));
});

test("cheating: a server that takes a late prediction, or two for one over, is found out", async () => {
  const { api } = server([null, null, null, ...Array(18).fill(TWICE)]);
  const c = await cheat(api);
  assert.ok(c.late === "" && c.accepted === 2);
});

test("cheating: if the over begins in that moment, it is tried once more with a new guest", async () => {
  const { api, calls } = server([...Array(21).fill("locked"), "late", null, ...Array(19).fill(TWICE)]);
  assert.equal((await cheat(api)).accepted, 1);
  assert.equal(calls.filter((c) => c.path.endsWith("/guest")).length, 2);
  assert.equal(calls.filter((c) => c.path.endsWith("/delete-account")).length, 2);
});
