"use client";
import { Check, TriangleAlert } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, message, socketUrl } from "@/lib/api";
import { cheat, loseTheNetwork, sendInFans, type Cheated, type Crowd, type Outage } from "@/lib/trials";
import type { Match, Status } from "@/types";
import { BallBubble, plural } from "./ui";

const FANS = 50,
  SECONDS = 15,
  LIMIT = 1000;
const connect = (since: number) => new WebSocket(socketUrl("demo", since));
const newest = async () => (await api<{ match: Match }>("/api/matches/demo")).match.lastSeq;

export function Proof() {
  return (
    <>
      <LostNetwork />
      <FiftyFans />
      <Cheating />
      <Overruled />
    </>
  );
}

/** Runs one trial at a time, and ends it when the page is left. */
function useTrial<T>(run: (tell: (state: T) => void, signal: AbortSignal) => Promise<T>) {
  const [state, setState] = useState<T | null>(null);
  // The page can be seen before its scripts are there. Until then a click would be lost, so the button has to wait.
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const ending = useRef<AbortController | null>(null);
  useEffect(() => {
    setBusy(false);
    return () => ending.current?.abort();
  }, []);
  const start = async () => {
    const { signal } = (ending.current = new AbortController());
    const tell = (s: T) => {
      if (!signal.aborted) setState(s);
    };
    setBusy(true);
    setError(null);
    setState(null);
    try {
      tell(await run(tell, signal));
    } catch (e) {
      if (!signal.aborted) setError(message(e));
    }
    if (!signal.aborted) setBusy(false);
  };
  return { state, busy, error, start: () => void start() };
}

function Trial({
  title,
  about,
  button,
  busy,
  error,
  onStart,
  children,
}: {
  title: string;
  about: string;
  button?: string;
  busy?: boolean;
  error?: string | null;
  onStart?: () => void;
  children: ReactNode;
}) {
  return (
    <section aria-label={title} className="panel p-5">
      <h2 className="text-xl font-bold tracking-tight">{title}</h2>
      <p className="mt-1.5 leading-relaxed text-ink/90">{about}</p>
      {button && (
        <button className="btn btn-main mt-4" disabled={busy} onClick={onStart}>
          {button}
        </button>
      )}
      {error && (
        <p role="alert" className="mt-4 text-coral">
          {error}
        </p>
      )}
      {children}
    </section>
  );
}

function Verdict({ good, children }: { good: boolean; children: ReactNode }) {
  const Icon = good ? Check : TriangleAlert;
  return (
    <p className="flex gap-2.5 leading-relaxed">
      <Icon aria-hidden className={`mt-1 size-4 shrink-0 ${good ? "text-sage" : "text-coral"}`} />
      <span className="min-w-0">{children}</span>
    </p>
  );
}

// ---- lose the network ------------------------------------------------------------
function LostNetwork() {
  const t = useTrial<Outage>(async (tell, signal) => loseTheNetwork(connect, await newest(), SECONDS, tell, signal));
  const o = t.state;
  const strip = (balls: Outage["before"]) =>
    balls.map((b) => <BallBubble key={b.seq} symbol={b.symbol} small fresh={o?.step !== "done"} />);
  return (
    <Trial
      title="Lose the network, miss nothing"
      about="Every ball has a number. A phone that comes out of a tunnel tells the server the last number it saw, and gets everything since then, before the match goes on."
      button={`Cut my connection for ${SECONDS} seconds`}
      busy={t.busy}
      error={t.error}
      onStart={t.start}
    >
      {o && (
        <div className="mt-5 space-y-3">
          <div className="flex flex-wrap items-center gap-1.5">
            {strip(o.before)}
            {o.step !== "watching" && (
              <span className="rounded-full border border-dashed border-coral/70 px-3 py-0.5 text-[13px] text-coral">
                {o.step === "away" ? (
                  <>
                    no network, <span className="num">{o.left}</span> s to go
                  </>
                ) : (
                  <>
                    <span className="num">{SECONDS}</span> s without a network
                  </>
                )}
              </span>
            )}
            {strip(o.missed)}
            {o.after.length > 0 && <span className="px-1 text-[13px] text-muted">live again</span>}
            {strip(o.after)}
          </div>
          <div role="status">
            {o.step === "watching" && (
              <p className="text-muted">Waiting for the next ball. Then the connection goes.</p>
            )}
            {o.step === "away" && <p className="text-muted">The match goes on without you.</p>}
            {o.step === "back" && <p className="text-muted">Back. Asking for what was missed.</p>}
            {o.step === "failed" && (
              <Verdict good={false}>The server could not be reached. Check your own network and try again.</Verdict>
            )}
            {o.step === "done" && (
              <Verdict good={o.faults === 0 && o.missed.length > 0}>
                {o.faults === 0 ? (
                  <>
                    <b>
                      {plural(o.missed.length, "ball was", "balls were")} bowled while you were away, and all of them
                      are here.
                    </b>{" "}
                    In order, each of them once, {Math.max(1, Math.round(o.took))} ms after you were back, and before
                    the next live one.
                  </>
                ) : (
                  <b>{plural(o.faults, "ball is", "balls are")} missing, double or in the wrong place.</b>
                )}
              </Verdict>
            )}
          </div>
        </div>
      )}
    </Trial>
  );
}

// ---- fifty fans --------------------------------------------------------------------
const LANE = "grid grid-cols-[4.75rem_1fr_4.25rem] items-center gap-3 py-1.5";

function FiftyFans() {
  const t = useTrial<Crowd>(async (tell, signal) => sendInFans(connect, await newest(), FANS, 3, tell, signal));
  const c = t.state;
  const worst = Math.max(0, ...(c?.balls ?? []).map((b) => b.delays.at(-1)!));
  return (
    <Trial
      title="Fifty fans, one ball, one second"
      about="Your browser plays fifty fans at once, each with a connection of its own. How long does a ball need to reach the last of them?"
      button={`Send in ${FANS} fans`}
      busy={t.busy}
      error={t.error}
      onStart={t.start}
    >
      {c && (
        <div className="mt-5 space-y-3">
          {c.balls.length > 0 && (
            <div>
              {c.balls.map(({ ball, delays }) => (
                <div key={ball.seq} className={LANE}>
                  <span className="flex items-center gap-2">
                    <span className="num w-9 text-sm text-muted">{ball.label}</span>
                    <BallBubble symbol={ball.symbol} small />
                  </span>
                  <span aria-hidden className="relative h-6 rounded bg-night">
                    {delays.map((ms, i) => (
                      <span
                        key={i}
                        className="absolute inset-y-1 w-0.5 rounded bg-sky/60"
                        style={{ left: `min(${(100 * ms) / LIMIT}%, calc(100% - 2px))` }}
                      />
                    ))}
                  </span>
                  <span className="num text-right text-sm">{Math.round(delays.at(-1)!)} ms</span>
                </div>
              ))}
              <p aria-hidden className={`${LANE} !py-0 text-xs text-muted`}>
                <span className="col-start-2 flex justify-between">
                  <span>bowled</span>
                  <span>1 second</span>
                </span>
              </p>
            </div>
          )}
          <div role="status">
            {c.step === "arriving" && (
              <p className="text-muted">
                <span className="num">{c.inside}</span> of {FANS} are in.
              </p>
            )}
            {c.step === "watching" && <p className="text-muted">All {FANS} are in. Waiting for three balls.</p>}
            {c.step === "failed" && (
              <Verdict good={false}>
                {c.inside < FANS
                  ? `Only ${c.inside} of ${FANS} connections were opened. Some networks and browsers allow fewer.`
                  : "Not every ball reached everybody."}
              </Verdict>
            )}
            {c.step === "done" && (
              <Verdict good={worst < LIMIT}>
                <b>
                  All three balls reached all {FANS} fans. The slowest needed {Math.round(worst)} ms,
                </b>{" "}
                measured from the moment it was bowled, by the server's own clock. Your network is part of that.
              </Verdict>
            )}
          </div>
        </div>
      )}
    </Trial>
  );
}

// ---- cheat ---------------------------------------------------------------------------
function Cheating() {
  const t = useTrial<Cheated>(() => cheat((path, init) => api(path, init)));
  const c = t.state;
  return (
    <Trial
      title="Cheat"
      about="A prediction counts only before its over starts, and only once. That is for the server to decide, whatever the app on a phone may send. This joins as a guest, tries both, and deletes the guest again."
      button="Try to cheat"
      busy={t.busy}
      error={t.error}
      onStart={t.start}
    >
      <div role="status">
        {t.busy && <p className="mt-5 text-muted">Trying.</p>}
        {c && (
          <div className="mt-5 space-y-3">
            <Verdict good={c.late !== ""}>
              <b>A prediction for the over that is being bowled: {c.late ? "refused." : "accepted!"}</b>{" "}
              {c.late && <span className="text-muted">“{c.late}”</span>}
            </Verdict>
            <Verdict good={c.accepted === 1}>
              <b>
                {c.accepted + c.refused} taps at once for the next over: {c.accepted} counted, {c.refused} refused.
              </b>{" "}
              {c.why && <span className="text-muted">“{c.why}”</span>}
            </Verdict>
          </div>
        )}
      </div>
    </Trial>
  );
}

// ---- what the AI was not allowed to say ------------------------------------------------
const since = (at: number) => {
  const minutes = Math.max(1, Math.round((Date.now() - at) / 60_000));
  return minutes < 90 ? plural(minutes, "minute") : plural(Math.round(minutes / 60), "hour");
};

function Overruled() {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let gone = false;
    const look = () => {
      if (document.visibilityState === "visible")
        api<Status>("/api/status").then(
          (s) => {
            if (gone) return;
            setStatus(s);
            setError(null);
          },
          (e) => !gone && setError(message(e)),
        );
    };
    look();
    const timer = setInterval(look, 10_000);
    return () => {
      gone = true;
      clearInterval(timer);
    };
  }, []);
  const c = status?.commentary;
  return (
    <Trial
      title="What the AI was not allowed to say"
      about="The lines with a star are written by an AI. Before a fan sees one, ten checks compare it with the ball, and a second AI looks for anything made up. A refused line is thrown away and the first AI tries again. Until it does better, a line of our own stays."
      error={status ? null : error}
    >
      {!status && !error && <p className="mt-5 text-muted">Asking the server.</p>}
      {status && c && (
        <div className="mt-5">
          <p className="leading-relaxed">
            This server started {since(status.startedAt)} ago.{" "}
            {c.shown + c.refused === 0 ? (
              "The AI has not written a line since then."
            ) : (
              <>
                Since then{" "}
                <b>
                  <span className="num">{c.shown}</span> lines of the AI were good enough and{" "}
                  <span className="num">{c.refused}</span> were refused.
                </b>{" "}
                {c.overruled.length > 0 && "These are the last ones:"}
              </>
            )}
          </p>
          {c.overruled.length > 0 && (
            <ul className="mt-4 divide-y divide-line border-y border-line">
              {c.overruled.map((x) => (
                <li key={`${x.at}${x.line}`} className="py-3">
                  <p className="text-[13px] text-muted">{x.ball}</p>
                  <p className="mt-0.5">“{x.line}”</p>
                  <p className="mt-0.5 text-sm text-coral">
                    {x.why.charAt(0).toUpperCase()}
                    {x.why.slice(1)}
                  </p>
                </li>
              ))}
            </ul>
          )}
          {status.models.length > 0 && <Models models={status.models} />}
        </div>
      )}
    </Trial>
  );
}

function Models({ models }: { models: Status["models"] }) {
  return (
    <>
      <p className="mt-6 leading-relaxed">
        All models are on free plans, and those are often overloaded or used up. Then the next one is asked, and if none
        answers, the rules do the work. How it went on this server:
      </p>
      <table className="mt-3 w-full text-left text-sm">
        <thead className="text-muted">
          <tr>
            <th className="py-1.5 pr-3 font-medium">Model</th>
            <th className="py-1.5 pr-3 text-right font-medium">Answered</th>
            <th className="py-1.5 pr-3 text-right font-medium">Failed</th>
            <th className="py-1.5 text-right font-medium">On average</th>
          </tr>
        </thead>
        <tbody>
          {models.map((m) => (
            <tr key={m.name} className="border-t border-line">
              <td className="break-all py-2 pr-3">{m.name}</td>
              <td className="num py-2 pr-3 text-right">{m.good}</td>
              <td className="num py-2 pr-3 text-right">{m.failed}</td>
              <td className="num whitespace-nowrap py-2 text-right">{m.seconds === null ? "" : `${m.seconds} s`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
