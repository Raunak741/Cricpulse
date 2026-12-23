/**
 * The live connection. No React in here, so it can be tested on its own.
 *
 * It remembers the last seq it has seen and reconnects with it; the server then sends every missed
 * ball, in order, before anything new. Balls are accepted only if they are exactly the next one.
 * If the socket cannot be opened at all, it falls back to asking over HTTP every 3 seconds, and less
 * and less often while nothing answers: a server that is down must not come back to a stampede.
 */
import type { Ball, ServerEvent } from "../types/index.ts";

export type FeedStatus = "connecting" | "waking" | "live" | "reconnecting" | "polling" | "offline";

export interface FeedOptions {
  socketUrl: (since: number) => string;
  fetchBalls: (since: number) => Promise<Ball[]>;
  since: number;
  onBalls: (balls: Ball[]) => void;
  onEvent: (e: Exclude<ServerEvent, Ball>) => void;
  onStatus: (s: FeedStatus) => void;
  onLatency?: (ms: number) => void;
  /** The server's history does not reach back to us, or is a different database: start again. */
  onReset: () => void;
  onOpen?: (send: (data: unknown) => void) => void;
  WebSocketImpl?: typeof WebSocket;
}

const POLL_MS = 3000;
const POLL_MAX_MS = 30_000;
const PING_MS = 4000;
const SILENCE_MS = 8000; // two pings without an answer

export class Feed {
  last: number;
  private ws: WebSocket | null = null;
  private failures = 0;
  private polling = false;
  private misses = 0;
  private timers = new Set<ReturnType<typeof setTimeout>>();
  private closed = false;
  private offset: number | null = null;
  private bestTrip = Infinity;
  private heard = 0;
  private pinged = 0;
  private looking = true;
  private batch: Ball[] = [];
  /** The newest ball there was when the server let us in, until we have it. */
  private behind: number | null = null;
  private o: FeedOptions;

  constructor(options: FeedOptions) {
    this.o = options;
    this.last = options.since;
  }

  /** With `history`, a long way behind is first caught up over HTTP, which is compressed. Most proxies pass a socket's
   *  replay on at full size. `asked` are the balls that somebody has asked for already. */
  async start(history = 0, asked: Promise<Ball[] | null> | null = null) {
    if (history > 20) {
      try {
        this.accept((await asked) ?? (await this.o.fetchBalls(this.last)));
      } catch {
        /* then the socket brings it all */
      }
      if (this.closed) return;
    }
    this.connect();
    this.every(PING_MS / 2, () => this.heartbeat());
  }

  stop() {
    this.closed = true;
    this.timers.forEach(clearTimeout);
    this.ws?.close();
  }

  /** The browser says the network is gone. Say so at once; a dead socket can look alive for a long time. */
  lost() {
    if (this.closed) return;
    this.abandon();
    this.o.onStatus("offline");
  }

  /** Give this socket up now, without waiting for it to agree, and come back from the last ball we have. */
  private abandon() {
    const ws = this.ws;
    if (!ws) return;
    this.dropped();
    ws.close();
  }

  /** Try again now, e.g. when the phone comes back online or the tab is reopened. */
  nudge() {
    if (this.closed || this.ws?.readyState === 1) return;
    this.failures = this.misses = 0;
    this.connect();
  }

  /** A tab in the background is no audience: the server keeps its few quick AI calls for somebody who reads. */
  look(on: boolean) {
    if (on !== this.looking) this.send({ type: "look", on });
    this.looking = on;
  }

  send(data: unknown) {
    if (this.ws?.readyState === 1) this.ws.send(JSON.stringify(data));
  }

  private later(ms: number, f: () => void) {
    const t = setTimeout(() => {
      this.timers.delete(t);
      if (!this.closed) f();
    }, ms);
    this.timers.add(t);
  }

  private every(ms: number, f: () => void) {
    this.later(ms, () => {
      f();
      this.every(ms, f);
    });
  }

  private connect() {
    if (this.closed || (this.ws && this.ws.readyState <= 1)) return;
    const WS = this.o.WebSocketImpl ?? WebSocket;
    const ws = (this.ws = new WS(this.o.socketUrl(this.last)));
    ws.onopen = () => {
      if (ws !== this.ws) return;
      this.heard = Date.now();
      this.send({ type: "ping", t: Date.now() });
      if (!this.looking) this.send({ type: "look", on: false });
      this.o.onOpen?.((d) => this.send(d));
    };
    ws.onmessage = (e) => {
      if (ws === this.ws) this.receive(JSON.parse(String(e.data)) as ServerEvent);
    };
    ws.onclose = () => {
      if (ws === this.ws) this.dropped();
    };
  }

  private dropped() {
    this.ws = null;
    this.behind = null;
    if (this.closed) return;
    this.failures++;
    if (typeof navigator !== "undefined" && navigator.onLine === false) this.o.onStatus("offline");
    else this.o.onStatus(this.failures > 3 ? "polling" : "reconnecting");
    if (this.failures > 3 && !this.polling) {
      this.polling = true;
      void this.poll();
    }
    // 0.5s, 1s, 2s ... up to 15s, with jitter so a restarted server is not hit by everyone at once
    const wait = Math.min(15_000, 500 * 2 ** (this.failures - 1));
    this.later(wait / 2 + Math.random() * (wait / 2), () => this.connect());
  }

  private async poll(): Promise<void> {
    if (this.closed || this.ws?.readyState === 1) {
      this.polling = false;
      return;
    }
    try {
      this.accept(await this.o.fetchBalls(this.last));
      this.misses = 0;
      if (this.failures > 3) this.o.onStatus("polling");
    } catch {
      this.misses++;
      this.o.onStatus("offline");
    }
    const wait = Math.min(POLL_MAX_MS, POLL_MS * 2 ** Math.max(0, this.misses - 1));
    this.later(this.misses ? wait * (0.75 + Math.random() / 2) : wait, () => void this.poll());
  }

  private receive(m: ServerEvent) {
    this.heard = Date.now();
    if (m.type === "ball") {
      this.batch.push(m);
      if (this.batch.length === 1) this.later(16, () => this.flush());
      return;
    }
    // Commentary can follow its ball within a millisecond. The ball has to land first.
    this.flush();
    if (m.type === "bye") return this.abandon(); // the server is going away, and not every proxy passes the closing on
    if (m.type === "hello") {
      this.failures = 0;
      if (m.lastSeq < this.last || m.firstStoredSeq > this.last + 1) return this.o.onReset();
      this.offset ??= m.serverTime - Date.now();
      this.behind = m.lastSeq;
      this.caughtUp();
    }
    if (m.type === "pong" && m.t !== null) {
      const trip = Date.now() - m.t;
      if (trip <= this.bestTrip + 5) {
        // the fastest round trip gives the best clock estimate
        this.bestTrip = Math.min(trip, this.bestTrip);
        this.offset = m.serverTime - (m.t + trip / 2);
      }
      return;
    }
    this.o.onEvent(m);
  }

  private flush() {
    const balls = this.batch;
    if (!balls.length) return;
    this.batch = [];
    const newest = balls.at(-1);
    this.accept(balls);
    if (newest && balls.length === 1 && this.offset !== null)
      this.o.onLatency?.(Math.max(0, Date.now() + this.offset - newest.at));
  }

  private accept(balls: Ball[]) {
    const fresh: Ball[] = [];
    for (const b of balls) {
      if (b.seq <= this.last) continue; // seen it
      if (b.seq !== this.last + 1) {
        // a hole: reconnect from what we have
        this.ws?.close();
        break;
      }
      this.last = b.seq;
      fresh.push(b);
    }
    if (fresh.length) this.o.onBalls(fresh);
    this.caughtUp();
  }

  /** Live is whoever has the newest ball. The missed ones may come in one go, or trickle in from a slow server. */
  private caughtUp() {
    if (this.behind === null || this.last < this.behind) return;
    this.behind = null;
    this.o.onStatus("live");
  }

  private heartbeat() {
    if (this.ws?.readyState !== 1) return;
    // A phone that changed networks can hold a dead socket for minutes. Silence means dead.
    if (Date.now() - this.heard > SILENCE_MS) return this.abandon();
    if (Date.now() - this.pinged < PING_MS - 200) return;
    this.pinged = Date.now();
    this.send({ type: "ping", t: Date.now() });
  }
}
