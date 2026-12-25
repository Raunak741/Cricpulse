/**
 * The tests behind the page "Put it to the test". They talk to the server the way any other program would, and not
 * through the app's own feed: that one drops a ball that comes twice, and here it has to be seen.
 */
import type { Ball, Bucket, Match, ServerEvent } from "../types/index.ts";

type Socket = Pick<WebSocket, "close" | "send"> & { onopen: unknown; onmessage: unknown; onclose: unknown };
type Connect = (since: number) => Socket;
type OpenOver = { innings: number; over: number };
const BUCKETS: Bucket[] = ["0-5", "6-10", "11+"];
const now = () => performance.timeOrigin + performance.now();
const pause = (ms: number, signal: AbortSignal) =>
  new Promise<void>((done) => {
    const t = setTimeout(done, ms);
    signal.addEventListener("abort", () => (clearTimeout(t), done()), { once: true });
  });

/** One connection. Resolves when `heard` says that it has enough, when the server hangs up, or after `limit` ms. */
function listen(
  socket: Socket,
  heard: (m: ServerEvent, socket: Socket) => boolean | void,
  limit: number,
  signal: AbortSignal,
): Promise<boolean> {
  return new Promise((done) => {
    const end = (well: boolean) => {
      clearTimeout(timer);
      socket.onclose = socket.onmessage = null;
      socket.close();
      done(well);
    };
    const timer = setTimeout(() => end(false), limit);
    signal.addEventListener("abort", () => end(false), { once: true });
    socket.onclose = () => end(false);
    socket.onmessage = (e: { data: unknown }) => {
      if (heard(JSON.parse(String(e.data)) as ServerEvent, socket)) end(true);
    };
  });
}

/** What is wrong with the numbers that came after `last`: 0 if each came once and in order. */
export function faults(last: number, seqs: number[]): number {
  return seqs.filter((s, i) => s !== last + 1 + i).length;
}

// ---- lose the network ------------------------------------------------------------
export interface Outage {
  step: "watching" | "away" | "back" | "done" | "failed";
  before: Ball[];
  missed: Ball[];
  after: Ball[];
  /** Seconds until the connection comes back. */
  left: number;
  /** From the moment we were back until the last missed ball was here, in ms. */
  took: number;
  faults: number;
}

export async function loseTheNetwork(
  connect: Connect,
  lastSeq: number,
  seconds: number,
  tell: (o: Outage) => void,
  signal: AbortSignal,
): Promise<Outage> {
  let o: Outage = { step: "watching", before: [], missed: [], after: [], left: seconds, took: 0, faults: 0 };
  const set = (more: Partial<Outage>) => tell((o = { ...o, ...more }));
  set({});
  let head = Infinity;
  const watched = await listen(
    connect(lastSeq - 3),
    (m) => {
      if (m.type === "hello") head = m.lastSeq;
      if (m.type !== "ball") return false;
      set({ before: [...o.before, m] });
      return m.seq > head;
    },
    20_000,
    signal,
  );
  const last = o.before.at(-1)?.seq;
  if (!watched || last === undefined) return (set({ step: "failed" }), o);

  for (let left = seconds; left > 0 && !signal.aborted; left--) {
    set({ step: "away", left });
    await pause(1000, signal);
  }

  const seqs: number[] = [];
  let began = 0;
  set({ step: "back", left: 0 });
  const caughtUp = await listen(
    connect(last),
    (m) => {
      if (m.type === "hello") {
        head = m.lastSeq;
        began = now();
      }
      if (m.type !== "ball") return false;
      seqs.push(m.seq);
      if (m.seq > head) set({ after: [...o.after, m] });
      else set({ missed: [...o.missed, m], took: now() - began });
      return m.seq > head;
    },
    20_000,
    signal,
  );
  set({ step: caughtUp ? "done" : "failed", faults: faults(last, seqs) });
  return o;
}

// ---- a crowd -----------------------------------------------------------------------
export interface Reach {
  ball: Ball;
  /** How long after it was bowled this ball reached each fan, in ms, the quickest first. */
  delays: number[];
}
export interface Crowd {
  step: "arriving" | "watching" | "done" | "failed";
  inside: number;
  balls: Reach[];
}

export async function sendInFans(
  connect: Connect,
  lastSeq: number,
  fans: number,
  wanted: number,
  tell: (c: Crowd) => void,
  signal: AbortSignal,
): Promise<Crowd> {
  let c: Crowd = { step: "arriving", inside: 0, balls: [] };
  const set = (more: Partial<Crowd>) => tell((c = { ...c, ...more }));
  set({});
  const arrivals = new Map<number, { ball: Ball; at: number[] }>();
  // The server's clock and ours differ. The quickest of a few round trips says by how much.
  let trip = Infinity,
    offset = 0,
    heads = 0,
    from = Infinity;
  const enough = () => c.balls.length >= wanted;
  const one = (n: number) =>
    listen(
      connect(lastSeq),
      (m, socket) => {
        if (m.type === "hello") {
          set({ inside: ++heads });
          if (heads === fans) set({ step: "watching" });
          if (n === 0) for (let i = 0; i < 6; i++) setTimeout(() => ask(socket), i * 80);
        } else if (m.type === "pong" && m.t !== null) {
          const took = now() - m.t;
          if (took < trip) [trip, offset] = [took, m.serverTime - (m.t + took / 2)];
        } else if (m.type === "ball") {
          if (heads === fans && !arrivals.has(m.seq)) from = Math.min(from, m.seq); // the first with everybody inside
          const seen = arrivals.get(m.seq) ?? { ball: m, at: [] };
          arrivals.set(m.seq, seen);
          seen.at.push(now());
          if (m.seq >= from && seen.at.length === fans && !enough())
            set({ balls: [...c.balls, { ball: m, delays: seen.at.map((t) => Math.max(0, t + offset - m.at)) }] });
        }
        return enough();
      },
      40_000,
      signal,
    );
  const ask = (socket: Socket) => {
    try {
      socket.send(JSON.stringify({ type: "ping", t: now() }));
    } catch {
      /* it is over already */
    }
  };
  await Promise.all(Array.from({ length: fans }, (_, n) => one(n)));
  set({ step: enough() ? "done" : "failed" });
  return c;
}

// ---- cheat ---------------------------------------------------------------------------
type Api = <T>(path: string, init?: { body?: unknown; token?: string }) => Promise<T>;
export interface Cheated {
  /** What the server said to a prediction for the over being bowled. "" if it took it, which it must not. */
  late: string;
  accepted: number;
  refused: number;
  why: string;
}

/** With a guest account that is deleted at the end: a prediction that comes too late, then twenty at once for the next over. */
export async function cheat(api: Api, taps = 20, tries = 4): Promise<Cheated> {
  const { token } = await api<{ token: string }>("/api/auth/guest", { body: { name: "Put to the test" } });
  const predict = ({ innings, over }: OpenOver, bucket: Bucket) =>
    api("/api/matches/demo/predictions", { body: { innings, over, bucket }, token }).then(
      () => "",
      (e: Error) => e.message,
    );
  let result: Cheated;
  try {
    const { match } = await api<{ match: Match }>("/api/matches/demo");
    const { balls } = await api<{ balls: Ball[] }>(`/api/matches/demo/balls?since=${match.lastSeq - 1}`);
    const { innings, over } = balls.at(-1)!;
    const late = await predict({ innings, over }, "6-10");
    const answers = await Promise.all(
      Array.from({ length: taps }, (_, n) => predict(match.openPrediction, BUCKETS[n % 3]!)),
    );
    const refused = answers.filter(Boolean);
    result = { late, accepted: taps - refused.length, refused: refused.length, why: refused[0] ?? "" };
  } finally {
    await api("/api/auth/delete-account", { body: {}, token }).catch(() => null);
  }
  // None at all: the next over began in that very moment. Once more, as somebody else.
  return result.accepted === 0 && tries > 1 ? cheat(api, taps, tries - 1) : result;
}
