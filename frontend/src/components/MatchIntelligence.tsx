"use client";
import { Sparkles } from "lucide-react";
import { useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import type { LiveMatch } from "@/hooks/useMatch";
import type { Innings } from "@/lib/scorecard";
import type { Ball } from "@/types";
import { plural, Segmented, Skeleton } from "./ui";

export function MatchIntelligence({ live }: { live: LiveMatch }) {
  const { match, last, innings, balls } = live;
  if (!match || !last)
    return (
      <section className="panel space-y-4 p-4">
        <Skeleton className="h-6 w-40" />
        <Skeleton className="h-10" />
        <Skeleton className="h-52" />
      </section>
    );
  const name = (c: string) => match.teams[c]?.name ?? c;
  const colour = (c: string) => (c === match.home ? "var(--color-home)" : "var(--color-away)");
  const summary = match.summaries.find((s) => s.round === last.round) ?? match.summaries[0];
  return (
    <section aria-labelledby="intel-title" className="panel divide-y divide-line">
      <div className="p-4 lg:p-5">
        <h2 id="intel-title" className="panel-title">
          Who's winning
        </h2>
        <WinMeter win={last.win} home={match.home} away={match.away} name={name} />
        <TurningPoint balls={balls} home={match.home} away={match.away} name={name} />
      </div>
      <div className="p-4 lg:p-5">
        <RunsChart innings={innings} name={name} colour={colour} />
      </div>
      <div className="p-4 lg:p-5">
        <Matchup balls={balls} inn={innings.at(-1)!} />
      </div>
      {summary && (
        <div className="p-4 lg:p-5">
          <h3 className="flex items-center gap-2 text-[15px] font-semibold">
            {summary.source === "ai" && <Sparkles aria-label="Written by AI" className="size-4 text-indigo" />}
            {summary.headline}
          </h3>
          <p className="num mt-0.5 text-[13px] text-muted">
            {name(summary.battingTeam)} {summary.score}
            {summary.round !== last.round && ", previous match"}
          </p>
          <ul className="mt-2.5 space-y-1.5 text-sm">
            {summary.highlights.map((h) => (
              <li key={h} className="flex gap-2.5">
                <span aria-hidden className="mt-2 size-1.5 shrink-0 rounded-full bg-indigo" />
                {h}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function WinMeter({
  win,
  home,
  away,
  name,
}: {
  win: Record<string, number>;
  home: string;
  away: string;
  name: (c: string) => string;
}) {
  const h = win[home] ?? 50,
    a = 100 - h;
  return (
    <div className="mt-3" role="img" aria-label={`Win chance: ${name(home)} ${h}%, ${name(away)} ${a}%`}>
      <div className="flex justify-between">
        <span className="font-semibold">
          {name(home)} <b className="num ml-1 text-xl">{h}%</b>
        </span>
        <span className="font-semibold">
          <b className="num mr-1 text-xl">{a}%</b> {name(away)}
        </span>
      </div>
      <div className="mt-2 flex h-3 gap-0.5 overflow-hidden rounded-full">
        <div className="bg-home transition-[flex-grow] duration-700 ease-out" style={{ flexGrow: h, flexBasis: 0 }} />
        <div className="bg-away transition-[flex-grow] duration-700 ease-out" style={{ flexGrow: a, flexBasis: 0 }} />
      </div>
    </div>
  );
}

function TurningPoint({
  balls,
  home,
  away,
  name,
}: {
  balls: Ball[];
  home: string;
  away: string;
  name: (c: string) => string;
}) {
  const best = useMemo(() => {
    let top: { b: Ball; from: number; to: number } | null = null;
    for (let i = 1; i < balls.length; i++) {
      if (balls[i - 1]!.innings !== balls[i]!.innings) continue;
      const from = balls[i - 1]!.win[home]!,
        to = balls[i]!.win[home]!;
      if (!top || Math.abs(to - from) > Math.abs(top.to - top.from)) top = { b: balls[i]!, from, to };
    }
    return top;
  }, [balls, home]);
  if (!best || best.from === best.to) return null;
  const up = best.to > best.from;
  return (
    <p className="mt-4 text-sm text-muted">
      <span className="font-semibold text-ink">
        Biggest swing: {name(up ? home : away)}{" "}
        <span className="num">
          {up ? best.from : 100 - best.from}% to {up ? best.to : 100 - best.to}%
        </span>
      </span>
      <br />
      At <span className="num">{best.b.label}</span> in the {best.b.innings === 1 ? "first" : "second"} innings.{" "}
      {best.b.text}.
    </p>
  );
}

/** Runs by over. A line per innings, a dot for every over in which a wicket fell. */
function RunsChart({
  innings,
  name,
  colour,
}: {
  innings: Innings[];
  name: (c: string) => string;
  colour: (c: string) => string;
}) {
  const [view, setView] = useState<"chart" | "table">("chart");
  const [hover, setHover] = useState<number | null>(null);
  const svg = useRef<SVGSVGElement>(null);
  const series = innings.map((i) => {
    let total = 0;
    return {
      code: i.battingTeam,
      points: [
        { over: 0, runs: 0, added: 0, wickets: 0 },
        ...i.overs.map((o) => ({ over: o.over, runs: (total += o.runs), added: o.runs, wickets: o.wickets })),
      ],
    };
  });
  const top = Math.max(60, ...series.map((s) => s.points.at(-1)!.runs));
  const stepY = top > 160 ? 50 : top > 80 ? 40 : 20;
  const max = Math.ceil(top / stepY) * stepY;
  const W = 420,
    H = 210,
    L = 30,
    R = 12,
    T = 12,
    B = 24;
  const x = (o: number) => L + (o / 20) * (W - L - R),
    y = (r: number) => T + (1 - r / max) * (H - T - B);
  const furthest = Math.max(...series.map((s) => s.points.length - 1));
  const locate = (e: PointerEvent) => {
    const r = svg.current!.getBoundingClientRect();
    setHover(
      Math.max(1, Math.min(furthest, Math.round((((e.clientX - r.left) / r.width) * W - L) / ((W - L - R) / 20)))),
    );
  };
  const key = (e: KeyboardEvent) => {
    const d = e.key === "ArrowLeft" ? -1 : e.key === "ArrowRight" ? 1 : 0;
    if (!d) return;
    e.preventDefault();
    setHover((h) => Math.max(1, Math.min(furthest, (h ?? furthest) + d)));
  };
  return (
    <div>
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-[15px] font-semibold">Runs by over</h3>
        <Segmented
          label="View"
          value={view}
          onChange={setView}
          options={[
            { id: "chart", label: "Chart" },
            { id: "table", label: "Table" },
          ]}
        />
      </div>
      <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-sm">
        {series.map((s) => (
          <li key={s.code} className="flex items-center gap-2">
            <span aria-hidden className="h-0.5 w-4 rounded" style={{ background: colour(s.code) }} />
            {name(s.code)} <b className="num">{s.points.at(-1)!.runs}</b>
          </li>
        ))}
        <li className="flex items-center gap-2 text-muted">
          <span aria-hidden className="size-2 rounded-full bg-coral" />
          Wicket
        </li>
      </ul>
      {view === "chart" ? (
        <div className="relative mt-2">
          <svg
            ref={svg}
            viewBox={`0 0 ${W} ${H}`}
            className="block w-full touch-pan-y rounded"
            role="img"
            tabIndex={0}
            aria-label={`Runs by over. ${series.map((s) => `${name(s.code)} ${s.points.at(-1)!.runs} after ${plural(s.points.length - 1, "over")}`).join(". ")}. Use the table view for every figure.`}
            onPointerMove={locate}
            onPointerDown={locate}
            onPointerLeave={() => setHover(null)}
            onKeyDown={key}
            onBlur={() => setHover(null)}
          >
            {Array.from({ length: max / stepY + 1 }, (_, i) => i * stepY).map((r) => (
              <g key={r}>
                <line x1={L} x2={W - R} y1={y(r)} y2={y(r)} stroke="var(--color-line)" strokeWidth={r ? 0.6 : 1} />
                <text x={L - 6} y={y(r) + 3.5} textAnchor="end" className="num fill-muted text-[10px]">
                  {r}
                </text>
              </g>
            ))}
            {[5, 10, 15, 20].map((o) => (
              <text key={o} x={x(o)} y={H - 7} textAnchor="middle" className="num fill-muted text-[10px]">
                {o}
              </text>
            ))}
            {hover && (
              <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} stroke="var(--color-muted)" strokeWidth={0.8} />
            )}
            {series.map((s) => (
              <g key={s.code}>
                <polyline
                  points={s.points.map((p) => `${x(p.over)},${y(p.runs)}`).join(" ")}
                  fill="none"
                  stroke={colour(s.code)}
                  strokeWidth={2}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                />
                {s.points
                  .filter((p) => p.wickets)
                  .map((p) => (
                    <circle
                      key={p.over}
                      cx={x(p.over)}
                      cy={y(p.runs)}
                      r={3.6}
                      fill="var(--color-coral)"
                      stroke="var(--color-card)"
                      strokeWidth={1.6}
                    />
                  ))}
                {hover && s.points[hover] && (
                  <circle
                    cx={x(hover)}
                    cy={y(s.points[hover]!.runs)}
                    r={4.5}
                    fill={colour(s.code)}
                    stroke="var(--color-card)"
                    strokeWidth={2}
                  />
                )}
              </g>
            ))}
          </svg>
          {hover && (
            <div
              className="pointer-events-none absolute top-1 rounded-lg border border-line bg-raised px-3 py-2 text-[13px] shadow-lg shadow-black/40"
              style={
                hover > 10 ? { right: `${100 - (x(hover) / W) * 100 + 3}%` } : { left: `${(x(hover) / W) * 100 + 3}%` }
              }
            >
              <p className="text-muted">After over {hover}</p>
              {series.map(
                (s) =>
                  s.points[hover] && (
                    <p key={s.code} className="flex items-center gap-2 whitespace-nowrap">
                      <span aria-hidden className="h-0.5 w-3" style={{ background: colour(s.code) }} />
                      {s.code} <b className="num">{s.points[hover]!.runs}</b>
                      <span className="num text-muted">
                        +{s.points[hover]!.added}
                        {s.points[hover]!.wickets ? `, ${plural(s.points[hover]!.wickets, "wicket")}` : ""}
                      </span>
                    </p>
                  ),
              )}
            </div>
          )}
        </div>
      ) : (
        <div className="scroll mt-3 max-h-64" role="region" aria-label="Runs by over, every figure" tabIndex={0}>
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-card">
              <tr>
                <th scope="col" className="py-1.5 text-left text-xs font-normal text-muted">
                  Over
                </th>
                {series.map((s) => (
                  <th key={s.code} scope="col" className="text-right text-xs font-normal text-muted">
                    {name(s.code)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {Array.from({ length: furthest }, (_, i) => i + 1).map((o) => (
                <tr key={o} className="border-t border-line/60">
                  <th scope="row" className="num py-1.5 text-left font-normal">
                    {o}
                  </th>
                  {series.map((s) => {
                    const p = s.points[o];
                    return (
                      <td key={s.code} className="num text-right">
                        {p ? (
                          <>
                            <b>{p.runs}</b>{" "}
                            <span className="text-muted">
                              +{p.added}
                              {p.wickets ? `, ${p.wickets}w` : ""}
                            </span>
                          </>
                        ) : (
                          ""
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function Matchup({ balls, inn }: { balls: Ball[]; inn: Innings }) {
  const batter = inn.batting.find((b) => b.id === inn.strikerId),
    bowler = inn.bowling.find((b) => b.id === inn.bowlerId);
  if (!batter || !bowler) return <p className="text-sm text-muted">The next matchup appears when play resumes.</p>;
  const faced = balls.filter(
    (b) => b.innings === inn.innings && b.batterId === batter.id && b.bowlerId === bowler.id && b.extraType !== "wide",
  );
  const runs = faced.reduce((n, b) => n + b.batRuns, 0);
  return (
    <div>
      <h3 className="text-[15px] font-semibold">
        {batter.name} against {bowler.name}
      </h3>
      {faced.length === 0 ? (
        <p className="mt-1 text-sm text-muted">They haven't met yet in this innings.</p>
      ) : (
        <>
          <p className="mt-1 text-sm text-muted">
            <b className="num text-ink">{runs}</b> {runs === 1 ? "run" : "runs"} from{" "}
            <b className="num text-ink">{faced.length}</b> {faced.length === 1 ? "ball" : "balls"},{" "}
            {plural(faced.filter((b) => !b.batRuns).length, "dot ball")}
          </p>
          <div className="mt-2.5 flex flex-wrap gap-1" aria-hidden>
            {faced.slice(-24).map((b) => (
              <span
                key={b.seq}
                className={`num flex size-6 items-center justify-center rounded text-[11px] font-semibold ${b.isWicket ? "bg-coral text-night" : b.isSix ? "bg-violet text-night" : b.isFour ? "bg-sage text-night" : "bg-raised text-muted"}`}
              >
                {b.isWicket ? "W" : b.batRuns || "•"}
              </span>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
