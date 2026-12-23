"use client";
import { BrainCircuit, Check, Flame, Lock } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, message } from "@/lib/api";
import { bucketOf, openOver, pointsFor } from "@/lib/scorecard";
import { board } from "@/lib/standings";
import type { LiveMatch } from "@/hooks/useMatch";
import { useNewest } from "@/hooks/useNewest";
import { useSession } from "@/hooks/useSession";
import { useToast } from "@/hooks/useToast";
import type { Bucket, CallOutcome, ModelRecord, Prediction, Session, Standing, Versus } from "@/types";
import { plural, Segmented, Skeleton } from "./ui";

const BUCKETS: { id: Bucket; label: string }[] = [
  { id: "0-5", label: "0–5" },
  { id: "6-10", label: "6–10" },
  { id: "11+", label: "11+" },
];
const same = (p: Prediction, o: { round: number; innings: number; over: number }) =>
  p.round === o.round && p.innings === o.innings && p.over === o.over;
const say = (b: string) => BUCKETS.find((x) => x.id === b)?.label ?? b;
const CALLS: { id: CallOutcome; label: string; points: number }[] = [
  { id: "dot", label: "Dot", points: 15 },
  { id: "runs", label: "Runs", points: 20 },
  { id: "boundary", label: "4 or 6", points: 35 },
  { id: "wicket", label: "Wicket", points: 60 },
];
interface Mine {
  predictions: Prediction[];
  standing: Standing | null;
  callStanding: Standing | null;
  versus: Versus | null;
}

export function PredictionCard({ live }: { live: LiveMatch }) {
  const { session, withSession } = useSession();
  const toast = useToast();
  const { match, last, balls } = live;
  const id = match?.id;
  const [mine, setMine] = useState<Mine | null>(null);
  const [busy, setBusy] = useState<Bucket | null>(null);
  const [error, setError] = useState<string | null>(null);
  const open = openOver(last);
  const token = session?.token;

  // A reply that set out before our latest pick knows nothing of it, and must not wipe it off the screen.
  const picks = useRef(0);
  const begin = useNewest();
  const load = useCallback(async () => {
    const newest = begin();
    if (!id || !token) return setMine(null);
    try {
      for (let at = -1; at !== picks.current;) {
        at = picks.current;
        const fresh = await api<Mine>(`/api/matches/${id}/predictions/me`, { token });
        if (!newest()) return;
        if (at === picks.current) setMine(fresh);
      }
    } catch {
      /* the next over refreshes it */
    }
  }, [id, token, begin]);
  const online = live.status === "live" || live.status === "polling";
  useEffect(() => {
    if (online) void load();
  }, [load, online]); // again after a reconnect: overs may have ended meanwhile

  // The balls say what each over went for, also the ones that arrive in a replay. Our points follow from that.
  const mineRef = useRef(mine);
  mineRef.current = mine;
  const checked = useRef(0);
  useEffect(() => {
    const ends = balls.filter((b) => b.seq > checked.current && b.overEnd);
    checked.current = last?.seq ?? 0;
    const told = ends.flatMap((b) => {
      const p = mineRef.current?.predictions.find((x) => x.status === "open" && same(x, b));
      return p ? [{ p, b }] : [];
    });
    for (const { p, b } of told) {
      const points = pointsFor(p.bucket, bucketOf(b.overRuns)),
        model = p.model && pointsFor(p.model, bucketOf(b.overRuns));
      toast(
        `Over ${b.over} went for ${b.overRuns}. You said ${say(p.bucket)}: ${points ? `+${points} points` : "no points this time"}${model === null || model === points ? "" : points > model ? ". You beat the model" : `. The model got ${model}`}`,
        points === 10 ? "good" : points ? "plain" : "bad",
      );
    }
    if (told.length) void load();
  }, [balls, last, load, toast]);

  const chosen = open && mine?.predictions.find((p) => same(p, open));
  const running = last && !last.overEnd ? mine?.predictions.find((p) => same(p, last)) : undefined;
  const done = mine?.predictions.filter((p) => p.status === "settled").slice(0, 6) ?? [];

  const place = (bucket: Bucket) =>
    withSession(async (s: Session) => {
      if (!open || !id) return;
      setBusy(bucket);
      setError(null);
      try {
        const { prediction } = await api<{ prediction: Prediction }>(`/api/matches/${id}/predictions`, {
          token: s.token,
          body: { innings: open.innings, over: open.over, bucket },
        });
        picks.current++;
        setMine((m) => ({
          standing: m?.standing ?? null,
          callStanding: m?.callStanding ?? null,
          versus: m?.versus ?? null,
          predictions: [prediction, ...(m?.predictions ?? []).filter((p) => p.id !== prediction.id)],
        }));
      } catch (e) {
        setError(
          e instanceof ApiError && e.status === 409 && !e.message.startsWith("You have")
            ? `Over ${open.over} has started, so it is locked. Predict the next one`
            : message(e),
        );
        void load();
      } finally {
        setBusy(null);
      }
    });

  if (!match || !last || !open)
    return (
      <section className="panel min-h-[335px] space-y-5 p-4 lg:p-5">
        <Skeleton className="h-6 w-56" />
        <Skeleton className="h-[4.5rem]" />
        <Skeleton className="h-10" />
        <Skeleton className="h-16" />
      </section>
    );
  const newInnings = open.innings !== last.innings || open.round !== last.round;

  return (
    <section aria-labelledby="predict-title" className="panel p-4 lg:p-5">
      <div className="flex items-start justify-between gap-3">
        <h2 id="predict-title" className="panel-title">
          How many runs in over {open.over}
          {newInnings ? (open.round !== last.round ? " of the next match" : " of the chase") : ""}?
        </h2>
        <span
          className={`inline-flex shrink-0 items-center gap-1.5 text-[13px] font-semibold ${open.ballsUntilLock <= 1 ? "text-coral" : "text-muted"}`}
        >
          <Lock aria-hidden className="size-3.5" />
          {open.ballsUntilLock <= 1 ? "Locks next ball" : `Locks in ${open.ballsUntilLock} balls`}
        </span>
      </div>
      <div role="group" aria-label={`Runs in over ${open.over}`} className="mt-4 grid grid-cols-3 gap-2">
        {BUCKETS.map((b) => {
          const mineNow = chosen?.bucket === b.id;
          return (
            <button
              key={b.id}
              onClick={() => place(b.id)}
              disabled={!!chosen || busy !== null}
              aria-pressed={mineNow}
              className={`relative flex min-h-[4.5rem] flex-col items-center justify-center rounded-[10px] border transition-colors ${mineNow ? "border-amber bg-amber/15" : chosen ? "border-line opacity-45" : "border-line bg-raised hover:border-amber/70"}`}
            >
              <span className="num text-2xl font-bold">{b.label}</span>{" "}
              <span className="text-xs text-muted">{busy === b.id ? "Saving" : "runs"}</span>
              {mineNow && <Check aria-hidden className="absolute right-2 top-2 size-4 text-amber" />}
            </button>
          );
        })}
      </div>
      <p className={`mt-3 text-sm ${error ? "text-coral" : "text-muted"}`} role={error ? "alert" : undefined}>
        {error ??
          (chosen
            ? `You're in with ${say(chosen.bucket)} for over ${chosen.over}. ${!chosen.model ? "Results land when the over ends." : chosen.model === chosen.bucket ? "The model says the same." : `The model says ${say(chosen.model)}.`}`
            : "10 points for the right range, 3 if you're one range out. The model has made its pick, and shows it after yours.")}
      </p>
      {running && (
        <p className="mt-3 rounded-lg bg-raised px-3 py-2.5 text-sm">
          Over {running.over} now: you said <b className="num">{say(running.bucket)}</b>, and it has gone for{" "}
          <b className="num">{last.overRuns}</b> so far.
        </p>
      )}
      {done.length > 0 && (
        <div className="mt-4 flex items-center gap-2 text-sm text-muted">
          <span>Your last overs</span>
          <ul className="flex gap-1.5">
            {done.map((p) => (
              <li
                key={p.id}
                title={`Over ${p.over}: you said ${say(p.bucket)}, it went for ${p.runs}`}
                className={`num rounded-md px-2 py-0.5 text-[13px] font-semibold ${p.points === 10 ? "bg-sage/15 text-sage" : p.points ? "bg-amber/15 text-amber" : "bg-raised text-muted"}`}
              >
                +{p.points}
              </li>
            ))}
          </ul>
        </div>
      )}
      {mine?.versus && <AgainstTheModel v={mine.versus} />}
      <BallCall live={live} />
    </section>
  );
}

/** Points on the overs that both predicted, so nobody is ahead just for having played more. */
function AgainstTheModel({ v }: { v: Versus }) {
  const top = Math.max(v.you, v.model, 1),
    gap = v.you - v.model;
  return (
    <div className="mt-5 border-t border-line pt-4">
      <h3 className="text-[15px] font-semibold">
        {gap > 0 ? `You lead the model by ${gap}` : gap < 0 ? `The model leads by ${-gap}` : "Level with the model"}
      </h3>
      <dl className="mt-2.5 grid grid-cols-[auto_1fr_auto] items-center gap-x-3 gap-y-1.5 text-sm">
        {(
          [
            ["You", v.you, "bg-amber"],
            ["The model", v.model, "bg-indigo"],
          ] as const
        ).map(([who, points, colour]) => (
          <div key={who} className="contents">
            <dt className="text-muted">{who}</dt>
            <dd aria-hidden className="h-2 overflow-hidden rounded-full bg-raised">
              <div
                className={`h-full rounded-full transition-[width] duration-500 ${colour}`}
                style={{ width: `${(100 * points) / top}%` }}
              />
            </dd>
            <dd className="num text-right font-bold">{points}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-2 text-xs text-muted">
        Points on the {plural(v.overs, "over")} you both predicted. It picks as soon as an over opens; you may wait
        until it starts.
      </p>
    </div>
  );
}

function BallCall({ live }: { live: LiveMatch }) {
  const { withSession } = useSession();
  const [call, setCall] = useState<{ seq: number; outcome: CallOutcome } | null>(null);
  const [result, setResult] = useState<string | null>(null);
  const [run, setRun] = useState(0);
  const { last, match, balls } = live;

  useEffect(() => {
    if (!call || !last || last.seq < call.seq) return;
    const b = balls.find((x) => x.seq === call.seq);
    if (b) {
      const actual: CallOutcome = b.isWicket ? "wicket" : b.isFour || b.isSix ? "boundary" : b.runs ? "runs" : "dot";
      const hit = actual === call.outcome;
      setResult(
        hit
          ? `Called it. +${CALLS.find((c) => c.id === actual)!.points}`
          : `Not this time. ${b.isWicket ? "Wicket" : actual === "dot" ? "Dot ball" : plural(b.runs, "run")}`,
      );
      setRun((n) => (hit ? n + 1 : 0));
    }
    setCall(null);
  }, [last, call, balls]);

  const place = (outcome: CallOutcome) =>
    withSession(async (s) => {
      if (!match) return;
      setResult(null);
      try {
        const r = await api<{ call: { seq: number; outcome: CallOutcome } }>(`/api/matches/${match.id}/ball-calls`, {
          token: s.token,
          body: { outcome },
        });
        setCall(r.call);
      } catch (e) {
        setResult(message(e));
      }
    });

  return (
    <div className="mt-5 border-t border-line pt-4">
      <div className="flex min-h-6 items-baseline justify-between gap-3">
        <h3 className="text-[15px] font-semibold">Call the next ball</h3>
        <p role="status" className="flex items-center gap-1.5 text-[13px] text-muted">
          {run >= 2 && (
            <span className="inline-flex items-center gap-1 text-amber">
              <Flame aria-hidden className="size-3.5" />
              {run} in a row
            </span>
          )}
          {call ? "Waiting for the ball" : result}
        </p>
      </div>
      <div role="group" aria-label="Next ball" className="mt-2.5 grid grid-cols-4 gap-2">
        {CALLS.map((c) => (
          <button
            key={c.id}
            onClick={() => place(c.id)}
            disabled={!!call}
            aria-pressed={call?.outcome === c.id}
            className={`min-h-14 rounded-[10px] border px-1 text-sm font-semibold transition-colors ${call?.outcome === c.id ? "border-amber bg-amber/15" : call ? "border-line opacity-45" : "border-line hover:border-amber/70"}`}
          >
            {c.label}
            <span className="num block text-xs font-normal text-muted">+{c.points}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

export function Leaderboard({ live, room }: { live: LiveMatch; room?: string }) {
  const { session } = useSession();
  const [game, setGame] = useState<"overs" | "balls">("overs");
  const [rows, setRows] = useState<Standing[] | null>(null);
  const [me, setMe] = useState<Standing | null>(null);
  const [model, setModel] = useState<ModelRecord>(); // a server from before there was a model does not send it
  const [failed, setFailed] = useState(false);
  const id = live.match?.id,
    token = session?.token;

  const begin = useNewest();
  const load = useCallback(async () => {
    if (!id) return;
    const newest = begin();
    try {
      const r = await api<{ leaderboard: Standing[]; me: Standing | null; model?: ModelRecord }>(
        `/api/matches/${id}/leaderboard?limit=20&game=${game}${room ? `&room=${room}` : ""}`,
        { token },
      );
      if (newest()) {
        setRows(r.leaderboard);
        setMe(r.me);
        setModel(r.model);
        setFailed(false);
      }
    } catch {
      if (newest()) setFailed(true);
    }
  }, [id, game, room, token, begin]);
  useEffect(() => {
    setRows(null);
    void load();
  }, [load]);

  // The public table arrives with each settled over. Only fans who are playing ask for their own row.
  useEffect(() => {
    if (!live.settled) return;
    setModel(live.settled.model);
    if (game === "overs" && !room) setRows(live.settled.leaderboard);
    if (!token) return;
    const t = setTimeout(() => void load(), 300 + Math.random() * 1500);
    return () => clearTimeout(t);
  }, [live.settled, game, room, token, load]);

  const { top, mine } = board(rows ?? [], me);
  return (
    <section aria-label="Leaderboard" className={room ? "" : "panel overflow-clip"}>
      <div className="flex items-center justify-between gap-3 px-4 pb-2 pt-3">
        <h2 className="panel-title">Leaderboard</h2>
        <Segmented
          label="Game"
          value={game}
          onChange={setGame}
          options={[
            { id: "overs", label: "Overs" },
            { id: "balls", label: "Balls" },
          ]}
        />
      </div>
      {failed && !rows ? (
        <p className="px-4 pb-5 text-sm text-muted">
          The leaderboard didn't load.{" "}
          <button className="font-semibold text-ink underline" onClick={() => void load()}>
            Try again
          </button>
        </p>
      ) : !rows ? (
        <div className="space-y-2 px-4 pb-4">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-10" />
          ))}
        </div>
      ) : rows.length === 0 ? (
        <p className="px-4 pb-4 pt-2 text-sm text-muted">
          Nobody has scored yet.{" "}
          {game === "overs" ? "Predict the next over and the top spot is yours." : "Call a ball to open the table."}
        </p>
      ) : (
        <ol className="pb-2">
          {top.map((r) => (
            <Row key={r.userId} r={r} me={r.userId === session?.user.id} />
          ))}
          {mine && (
            <>
              <li aria-hidden className="mx-4 border-t border-dashed border-line" />
              <Row r={mine} me />
            </>
          )}
        </ol>
      )}
      {game === "overs" && model && model.played > 0 && (
        <p className="flex items-center gap-3 border-t border-line px-4 py-3 text-sm text-muted">
          <BrainCircuit aria-hidden className="size-4 w-7 shrink-0 text-indigo" />
          <span className="min-w-0 flex-1">
            <b className="font-semibold text-ink">The model to beat</b>
            <span className="num block text-xs">
              {Math.round((100 * model.correct) / model.played)}% right of {plural(model.played, "over")} in this match
            </span>
          </span>
          <span className="num text-lg font-bold text-ink">{model.points}</span>
        </p>
      )}
    </section>
  );
}

function Row({ r, me }: { r: Standing; me: boolean }) {
  return (
    <li className={`flex items-center gap-3 px-4 py-2 ${me ? "bg-raised" : ""}`}>
      <span className={`num w-7 text-center text-sm font-bold ${r.rank <= 3 ? "text-amber" : "text-muted"}`}>
        {r.rank}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate font-semibold">
          {r.name}
          {me && <span className="ml-1.5 text-xs font-normal text-muted">you</span>}
        </span>
        <span className="num block text-xs text-muted">
          {r.accuracy}% right of {r.played}
        </span>
      </span>
      {r.streak >= 3 && (
        <span className="inline-flex items-center gap-1 rounded-full bg-amber/15 px-2 py-0.5 text-xs font-semibold text-amber">
          <Flame aria-hidden className="size-3" />
          <span className="sr-only">Streak of </span>
          {r.streak}
        </span>
      )}
      <span className="num text-lg font-bold">{r.points}</span>
    </li>
  );
}
