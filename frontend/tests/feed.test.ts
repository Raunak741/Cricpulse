import assert from "node:assert/strict";
import test, { afterEach } from "node:test";
import { Feed } from "../src/lib/feed.ts";

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const ball = (seq: number) => ({ type: "ball", seq, at: Date.now() });

// A test that fails must not leave its feed running: its timers would keep the whole run from ending.
const running: Feed[] = [];
afterEach(() => running.splice(0).forEach((f) => f.stop()));

class FakeSocket {
  static all: FakeSocket[] = [];
  readyState = 0;
  sent: string[] = [];
  onopen?: () => void;
  onmessage?: (e: { data: string }) => void;
  onclose?: () => void;
  url: string;
  constructor(url: string) {
    this.url = url;
    FakeSocket.all.push(this);
  }
  open(hello: object) {
    this.readyState = 1;
    this.onopen?.();
    this.say({ type: "hello", serverTime: Date.now(), firstStoredSeq: 1, ...hello });
  }
  say(m: object) {
    this.onmessage?.({ data: JSON.stringify(m) });
  }
  send(s: string) {
    this.sent.push(s);
  }
  close() {
    if (this.readyState === 3) return;
    this.readyState = 3;
    this.onclose?.();
  }
}

function setup(since = 0, fetchBalls: (since: number) => Promise<never[]> = async () => []) {
  FakeSocket.all = [];
  const got: number[] = [],
    states: string[] = [];
  let resets = 0;
  const feed = new Feed({
    since,
    socketUrl: (s) => `ws://x/ws?since=${s}`,
    fetchBalls,
    onBalls: (b) => got.push(...b.map((x) => x.seq)),
    onEvent: () => {},
    onStatus: (s) => states.push(s),
    onReset: () => {
      resets++;
    },
    WebSocketImpl: FakeSocket as unknown as typeof WebSocket,
  });
  running.push(feed);
  feed.start();
  return { feed, got, states, resets: () => resets, socket: () => FakeSocket.all.at(-1)! };
}

test("reconnects with the last seq it saw and drops repeats", async () => {
  const t = setup();
  t.socket().open({ lastSeq: 3 });
  [1, 2, 3].forEach((n) => t.socket().say(ball(n)));
  await wait(40);
  t.socket().close();
  assert.equal(t.states.at(-1), "reconnecting");
  await wait(700);
  assert.equal(FakeSocket.all.length, 2);
  assert.match(t.socket().url, /since=3$/);
  t.socket().open({ lastSeq: 6 });
  [3, 4, 5, 6].forEach((n) => t.socket().say(ball(n)));
  await wait(40);
  assert.deepEqual(t.got, [1, 2, 3, 4, 5, 6]);
  assert.equal(t.states.at(-1), "live");
  t.feed.stop();
});

test("live is whoever has the newest ball, also when the missed ones trickle in", async () => {
  // From a small server the replay arrives in pieces. The page said "live" at the greeting, saw five small steps
  // instead of one gap of 13 balls, and never told the fan what had happened in the meantime.
  const t = setup(20);
  t.socket().open({ lastSeq: 20 });
  assert.equal(t.states.at(-1), "live", "nothing was missed");
  t.socket().close();
  await wait(700);
  t.socket().open({ lastSeq: 33 });
  for (let seq = 21; seq <= 33; seq++) {
    assert.equal(t.states.at(-1), "reconnecting", `still catching up at ${seq}`);
    t.socket().say(ball(seq));
    if (seq % 3 === 0) await wait(25);
  }
  await wait(25);
  assert.equal(t.states.at(-1), "live");
  assert.equal(t.states.filter((s) => s === "live").length, 2);
  assert.equal(t.got.at(-1), 33);
  t.feed.stop();
});

test("an event never overtakes the ball it is about", () => {
  FakeSocket.all = [];
  const order: string[] = [];
  const feed = new Feed({
    since: 0,
    socketUrl: () => "ws://x",
    fetchBalls: async () => [],
    onBalls: (b) => order.push(...b.map((x) => `ball ${x.seq}`)),
    onEvent: (e) => order.push(e.type),
    onStatus: () => {},
    onReset: () => {},
    WebSocketImpl: FakeSocket as unknown as typeof WebSocket,
  });
  feed.start();
  const s = FakeSocket.all[0]!;
  s.open({ lastSeq: 0 });
  s.say(ball(1));
  s.say({ type: "commentary", lines: [] });
  assert.deepEqual(order.slice(-2), ["ball 1", "commentary"]);
  feed.stop();
});

test("a newcomer gets the history over HTTP and only what follows over the socket", async () => {
  FakeSocket.all = [];
  const got: number[] = [],
    asked: number[] = [];
  const feed = new Feed({
    since: 10,
    socketUrl: (s) => `ws://x/ws?since=${s}`,
    onBalls: (b) => got.push(...b.map((x) => x.seq)),
    onEvent: () => {},
    onStatus: () => {},
    onReset: () => {},
    WebSocketImpl: FakeSocket as unknown as typeof WebSocket,
    fetchBalls: async (since) => {
      asked.push(since);
      return Array.from({ length: 100 }, (_, i) => ball(since + 1 + i)) as never[];
    },
  });
  await feed.start(100);
  assert.deepEqual([asked, got.length, got.at(-1)], [[10], 100, 110]);
  assert.match(FakeSocket.all[0]!.url, /since=110$/);
  feed.stop();
});

test("a hole in the sequence is never shown: it asks again from the last good ball", async () => {
  const t = setup();
  t.socket().open({ lastSeq: 2 });
  [1, 2, 4].forEach((n) => t.socket().say(ball(n)));
  await wait(700);
  assert.deepEqual(t.got, [1, 2]);
  assert.match(t.socket().url, /since=2$/);
  t.feed.stop();
});

test("takes the balls that the page has asked for already, and asks itself if they do not fit", async () => {
  const match = Array.from({ length: 100 }, (_, i) => ball(i + 1)) as never[];
  for (const [early, asks, got] of [
    [match, 0, 100],
    [null, 1, 100], // that request failed
    [match.slice(40), 0, 0], // a new match has begun in between: nothing fits, and the socket brings everything
  ] as const) {
    let asked = 0;
    FakeSocket.all = [];
    const seqs: number[] = [];
    const feed = new Feed({
      since: 0,
      socketUrl: (s) => `ws://x/ws?since=${s}`,
      fetchBalls: async () => (asked++, match),
      onBalls: (b) => seqs.push(...b.map((x) => x.seq)),
      onEvent: () => {},
      onStatus: () => {},
      onReset: () => {},
      WebSocketImpl: FakeSocket as unknown as typeof WebSocket,
    });
    running.push(feed);
    await feed.start(100, Promise.resolve(early as never[] | null));
    assert.deepEqual([asked, seqs.length, FakeSocket.all.at(-1)!.url], [asks, got, `ws://x/ws?since=${got}`]);
  }
});

test("starts again when the server's history cannot join up with ours", () => {
  const a = setup(500);
  a.socket().open({ lastSeq: 20 });
  assert.equal(a.resets(), 1);
  a.feed.stop();
  const b = setup(5);
  b.socket().open({ lastSeq: 900, firstStoredSeq: 400 });
  assert.equal(b.resets(), 1);
  b.feed.stop();
});

test("a lost network is shown at once, and the missed balls are asked for as soon as it is back", async () => {
  const t = setup();
  t.socket().open({ lastSeq: 2 });
  [1, 2].forEach((n) => t.socket().say(ball(n)));
  await wait(40);
  const dead = t.socket();
  t.feed.lost();
  assert.equal(t.states.at(-1), "offline");
  assert.equal(dead.readyState, 3, "a socket without a network is not trusted, however alive it looks");
  t.feed.nudge(); // the browser says the network is back
  assert.match(t.socket().url, /since=2$/);
  t.socket().open({ lastSeq: 5 });
  [3, 4, 5].forEach((n) => t.socket().say(ball(n)));
  await wait(40);
  assert.equal(t.states.at(-1), "live");
  t.feed.stop();
});

test("when the server says goodbye, the fan is back within a second, even if the socket itself never closes", async () => {
  const t = setup();
  t.socket().open({ lastSeq: 2 });
  [1, 2].forEach((n) => t.socket().say(ball(n)));
  t.socket().close = () => {}; // Render's proxy: the closing never arrives
  t.socket().say({ type: "bye" });
  assert.equal(t.states.at(-1), "reconnecting");
  await wait(700);
  assert.equal(FakeSocket.all.length, 2);
  assert.match(t.socket().url, /since=2$/, "with every ball that came before the goodbye");
  t.feed.stop();
});

test("a tab in the background says so, also after a new connection, and says it only once", async () => {
  const t = setup(),
    said = () =>
      t
        .socket()
        .sent.filter((x) => x.includes("look"))
        .map((x) => JSON.parse(x).on);
  t.socket().open({ lastSeq: 0 });
  assert.deepEqual(said(), [], "a server takes everybody for a reader until told otherwise");
  t.feed.look(false);
  t.feed.look(false);
  assert.deepEqual(said(), [false]);
  t.socket().close();
  await wait(700);
  t.socket().open({ lastSeq: 0 });
  assert.deepEqual(said(), [false]);
  t.feed.look(true);
  assert.deepEqual(said(), [false, true]);
  t.feed.stop();
});

test("a connection that goes silent is given up within 10 seconds, a quiet one is not", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const f = setup(),
    s = f.socket(),
    second = (answer: boolean) => {
      const n = s.sent.length;
      t.mock.timers.tick(1000);
      if (answer)
        s.sent
          .slice(n)
          .filter((x) => x.includes("ping"))
          .forEach(() => s.say({ type: "pong", t: Date.now(), serverTime: Date.now() }));
    };
  s.open({ lastSeq: 0 });
  for (let i = 0; i < 120; i++) second(true); // two minutes between innings: no balls, only answers to our pings
  assert.equal(f.states.at(-1), "live");
  assert.ok(s.sent.length < 40, `${s.sent.length} pings in two minutes`);
  let silent = 0;
  while (f.states.at(-1) === "live" && silent < 60) {
    second(false);
    silent++;
  }
  assert.ok(silent >= 6 && silent <= 12, `given up after ${silent} seconds`);
  f.feed.stop();
});

test("falls back to HTTP when sockets keep failing", { timeout: 12_000 }, async () => {
  let n = 0;
  const t = setup(0, async (since) => [ball(since + 1)] as never[]);
  while (!t.got.length && n++ < 100) {
    FakeSocket.all.at(-1)!.close();
    await wait(100);
  }
  assert.equal(t.got[0], 1);
  assert.ok(t.states.includes("polling"));
  t.feed.stop();
});

test("while the server is down, one fan asks less and less often, and picks up again when it is back", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  t.mock.method(Math, "random", () => 0.5);
  let asks = 0,
    up = false;
  const got: number[] = [],
    states: string[] = [];
  class Dead {
    readyState = 0;
    onclose?: () => void;
    constructor() {
      asks++;
      setTimeout(() => {
        this.readyState = 3;
        this.onclose?.();
      }, 40);
    }
    send() {}
    close() {}
  }
  const feed = new Feed({
    since: 0,
    socketUrl: () => "ws://x",
    onBalls: (b) => got.push(...b.map((x) => x.seq)),
    onEvent: () => {},
    onStatus: (s) => states.push(s),
    onReset: () => {},
    WebSocketImpl: Dead as unknown as typeof WebSocket,
    fetchBalls: async (since) => {
      asks++;
      if (!up) throw new Error("down");
      return [ball(since + 1)] as never[];
    },
  });
  feed.start();
  const minute = async () => {
    const before = asks;
    for (let s = 0; s < 60; s++) {
      t.mock.timers.tick(1000);
      await new Promise(setImmediate);
    }
    return asks - before;
  };
  const perMinute: number[] = [];
  for (let m = 0; m < 12; m++) perMinute.push(await minute());
  assert.ok(perMinute[0]! <= 20 && perMinute.slice(3).every((n) => n <= 9), `requests a minute: ${perMinute}`);
  assert.equal(states.at(-1), "offline");
  up = true;
  await minute();
  await minute();
  assert.ok(
    got.length > 10 && got.every((n, i) => n === i + 1) && states.at(-1) === "polling",
    "asks every 3 seconds again once it answers",
  );
  feed.stop();
});
