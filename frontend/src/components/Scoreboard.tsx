"use client";
import { rate, strikeRate, type Innings } from "@/lib/scorecard";
import type { LiveMatch } from "@/hooks/useMatch";
import type { FeedStatus } from "@/lib/feed";
import { BallBubble, plural, Skeleton } from "./ui";
import { Pulse } from "./Pulse";

export function StatusPill({ status, latency }: { status: FeedStatus; latency: number | null }) {
  const [text, tone] = {
    live: ["Live", "bg-sage"],
    connecting: ["Connecting", "bg-amber"],
    waking: ["Waking up", "bg-amber"],
    reconnecting: ["Reconnecting", "bg-amber"],
    polling: ["Checking every 3 s", "bg-amber"],
    offline: ["Offline", "bg-coral"],
  }[status] as [string, string];
  return (
    <span
      className="inline-flex h-7 min-w-0 max-w-full items-center gap-2 whitespace-nowrap rounded-full bg-raised px-3 text-xs font-semibold"
      title={status === "live" ? "Time from the ball being bowled on the server to reaching this screen" : undefined}
    >
      <span aria-hidden className="relative flex size-2 shrink-0">
        {status === "live" && <span className={`ring-live absolute inset-0 rounded-full ${tone}`} />}
        <span className={`relative size-2 rounded-full ${tone}`} />
      </span>
      <span className="truncate">{text}</span>
      {status === "live" && latency !== null && (
        <span className="num min-w-[5ch] shrink-0 text-right font-medium text-muted max-[359px]:hidden">
          {latency} ms
        </span>
      )}
    </span>
  );
}

/** The teams share their names with real ones, so every score from the simulator says what it is. */
export const DemoTag = () => (
  <span className="rounded bg-violet/15 px-1.5 py-0.5 text-xs font-semibold text-violet">Demo</span>
);

export function equation(live: LiveMatch): string {
  const { last, match } = live;
  if (!last || !match) return "";
  if (last.result) return last.result.text;
  const s = last.score;
  const name = (c: string) => match.teams[c]?.name ?? c;
  if (last.inningsEnd) return `${name(last.bowlingTeam)} need ${s.runs + 1} to win`;
  if (s.need !== null) return `Need ${plural(s.need, "run")} in ${plural(s.ballsLeft, "ball")}`;
  return `First innings, ${plural(s.ballsLeft, "ball")} left`;
}

export function MiniScore({ live, className = "" }: { live: LiveMatch; className?: string }) {
  const { last, match } = live;
  if (!last || !match) return null;
  const s = last.score;
  return (
    <section aria-label="Score" className={`border-b border-line bg-card/95 px-4 py-2 backdrop-blur ${className}`}>
      <div className="flex items-center justify-between gap-3">
        <p className="flex shrink-0 items-baseline gap-2 whitespace-nowrap">
          {match.simulated && <DemoTag />}
          <span className="text-sm font-semibold">{last.battingTeam}</span>
          <span className="num text-xl font-bold">
            {s.runs}/{s.wickets}
          </span>
          <span className="num text-sm text-muted">{s.overs}</span>
        </p>
        <StatusPill status={live.status} latency={live.latency} />
      </div>
      <p className="mt-0.5 flex justify-between gap-3 text-xs text-muted">
        <span className="truncate">{equation(live)}</span>
        <span className="num shrink-0">
          CRR {s.runRate.toFixed(2)}
          {s.requiredRate !== null && s.requiredRate > 0 ? `  RRR ${s.requiredRate.toFixed(2)}` : ""}
        </span>
      </p>
    </section>
  );
}

const Stat = ({ label, value, alert = false }: { label: string; value: string; alert?: boolean }) => (
  <div>
    <dt className="text-xs text-muted">{label}</dt>
    <dd className={`num text-base font-semibold ${alert ? "text-coral" : ""}`}>{value}</dd>
  </div>
);

export function Scoreboard({ live }: { live: LiveMatch }) {
  const { match, last, innings, balls } = live;
  const inn = innings.at(-1);
  if (!match || !last || !inn) return <ScoreboardSkeleton />;
  const s = last.score;
  const name = (c: string) => match.teams[c]?.name ?? c;
  const other = innings.length === 2 ? innings[0]! : null;
  const over = inn.overs.at(-1)!;
  const pressure = s.requiredRate !== null && s.requiredRate > 10;

  return (
    <section aria-label="Scoreboard" className="panel px-4 pb-3 pt-4 lg:px-7 lg:pb-5 lg:pt-6">
      <div className="grid gap-x-10 gap-y-4 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
        <div>
          <div className="flex items-center justify-between gap-3">
            <h2 className="text-lg font-bold tracking-tight lg:text-xl">{name(inn.battingTeam)}</h2>
            <span className="flex min-w-0 lg:hidden">
              <StatusPill status={live.status} latency={live.latency} />
            </span>
          </div>
          <p className="mt-1 flex flex-wrap items-baseline gap-x-4">
            <span className="num text-[3.5rem] font-extrabold leading-none tracking-[-0.06em] lg:text-[5.25rem]">
              {s.runs}
              <span className="text-muted">/</span>
              {s.wickets}
            </span>
            <span className="num text-xl font-medium text-muted lg:text-2xl">
              {s.overs} <span className="font-sans text-sm">overs</span>
            </span>
          </p>
          <p className={`mt-3 text-lg font-semibold lg:text-xl ${pressure && !last.result ? "text-coral" : ""}`}>
            {equation(live)}
          </p>
          <p className="mt-0.5 truncate text-sm text-muted">
            {other ? (
              <>
                {name(other.battingTeam)} made{" "}
                <span className="num">
                  {other.runs}/{other.wickets}
                </span>{" "}
                in{" "}
                <span className="num">
                  {Math.floor(other.balls / 6)}.{other.balls % 6}
                </span>
              </>
            ) : (
              `${name(match.toss.winner)} won the toss and chose to ${match.toss.decision}`
            )}
          </p>
          <dl className="mt-3 flex gap-7">
            <Stat label="Run rate" value={s.runRate.toFixed(2)} />
            {s.target !== null && <Stat label="Required" value={(s.requiredRate ?? 0).toFixed(2)} alert={pressure} />}
            {s.target !== null && <Stat label="Target" value={String(s.target)} />}
            <Stat label="Partnership" value={`${inn.partnership.runs} (${inn.partnership.balls})`} />
          </dl>
        </div>
        <div className="flex flex-col justify-between gap-4 border-t border-line pt-4 lg:border-l lg:border-t-0 lg:pl-10 lg:pt-0">
          <Crease inn={inn} />
          <div>
            <p className="mb-2 flex justify-between text-sm text-muted">
              <span>{last.overEnd ? `Over ${over.over} complete` : `Over ${over.over}`}</span>
              <span className="num">{plural(over.runs, "run")}</span>
            </p>
            <div className="flex min-h-9 flex-wrap gap-1.5">
              {over.balls.map((b, i) => (
                <BallBubble key={`${over.over}-${i}`} symbol={b} fresh={i === over.balls.length - 1} />
              ))}
            </div>
          </div>
        </div>
      </div>
      <div className="mt-5">
        <Pulse balls={balls} teamName={name} />
      </div>
    </section>
  );
}

function Crease({ inn }: { inn: Innings }) {
  const at = [inn.strikerId, inn.nonStrikerId]
    .map((id) => inn.batting.find((b) => b.id === id))
    .filter((b) => b && !b.out);
  const order = inn.batting.filter((b) => at.includes(b)); // keep each batter on the same line when the strike changes
  const bowler = inn.bowling.find((b) => b.id === inn.bowlerId);
  const head = "pb-1 text-right text-xs font-normal text-muted";
  return (
    <table className="w-full text-sm">
      <caption className="sr-only">At the crease</caption>
      <thead>
        <tr>
          <th scope="col" className="pb-1 text-left text-xs font-normal text-muted">
            Batting
          </th>
          <th scope="col" className={head}>
            Runs
          </th>
          <th scope="col" className={head}>
            <abbr title="Fours" className="no-underline">
              4s
            </abbr>
          </th>
          <th scope="col" className={head}>
            <abbr title="Sixes" className="no-underline">
              6s
            </abbr>
          </th>
          <th scope="col" className={head}>
            <abbr title="Strike rate" className="no-underline">
              SR
            </abbr>
          </th>
        </tr>
      </thead>
      <tbody>
        {order.map(
          (b) =>
            b && (
              <tr key={b.id}>
                <th scope="row" className="py-1 pr-2 text-left font-semibold">
                  {b.name}
                  {b.id === inn.strikerId && (
                    <span className="ml-1.5 text-amber" title="On strike" aria-label="on strike">
                      *
                    </span>
                  )}
                </th>
                <td className="num whitespace-nowrap text-right">
                  <b className={b.runs >= 50 ? "text-amber" : ""}>{b.runs}</b>{" "}
                  <span className="text-muted">({b.balls})</span>
                </td>
                <td className="num w-7 text-right sm:w-9">{b.fours}</td>
                <td className="num w-7 text-right sm:w-9">{b.sixes}</td>
                <td className="num w-11 text-right text-sky sm:w-14">{strikeRate(b.runs, b.balls).toFixed(0)}</td>
              </tr>
            ),
        )}
      </tbody>
      {bowler && (
        <tbody>
          <tr>
            <td colSpan={5} className="h-1.5 p-0" />
          </tr>
          <tr className="border-t border-line">
            <td colSpan={5} className="h-2 p-0" />
          </tr>
          <tr>
            <th scope="col" className="pb-1 text-left text-xs font-normal text-muted">
              Bowling
            </th>
            <th scope="col" className={head}>
              Overs
            </th>
            <th scope="col" className={head}>
              <abbr title="Runs" className="no-underline">
                R
              </abbr>
            </th>
            <th scope="col" className={head}>
              <abbr title="Wickets" className="no-underline">
                W
              </abbr>
            </th>
            <th scope="col" className={head}>
              Econ
            </th>
          </tr>
          <tr>
            <th scope="row" className="py-1 text-left font-semibold">
              {bowler.name}
            </th>
            <td className="num text-right">
              {Math.floor(bowler.balls / 6)}.{bowler.balls % 6}
            </td>
            <td className="num text-right">{bowler.runs}</td>
            <td className={`num text-right font-bold ${bowler.wickets ? "text-coral" : ""}`}>{bowler.wickets}</td>
            <td className="num text-right">{rate(bowler.runs, bowler.balls).toFixed(1)}</td>
          </tr>
        </tbody>
      )}
    </table>
  );
}

/** Exactly as tall as the board that takes its place, so that nothing below it jumps. */
export function ScoreboardSkeleton() {
  return (
    <section
      aria-busy="true"
      aria-label="Loading the scoreboard"
      className="panel grid min-h-[590px] content-between gap-8 p-4 lg:min-h-[398px] lg:grid-cols-2 lg:p-7"
    >
      <div className="space-y-4">
        <Skeleton className="h-6 w-28" />
        <Skeleton className="h-20 w-56" />
        <Skeleton className="h-6 w-48" />
        <Skeleton className="h-10 w-72 max-w-full" />
      </div>
      <div className="space-y-4">
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-9 w-64 max-w-full" />
      </div>
      <Skeleton className="h-16 w-full lg:col-span-2" />
    </section>
  );
}
