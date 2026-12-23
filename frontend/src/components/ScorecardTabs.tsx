"use client";
import { useMemo, useState } from "react";
import { Sparkles } from "lucide-react";
import { overs, rate, strikeRate, type Innings } from "@/lib/scorecard";
import type { LiveMatch } from "@/hooks/useMatch";
import type { Ball } from "@/types";
import { BallBubble, plural, Segmented, Skeleton, Tabs } from "./ui";

type Tab = "feed" | "card" | "wickets";

export function ScorecardTabs({ live }: { live: LiveMatch }) {
  const [tab, setTab] = useState<Tab>("feed");
  const [picked, setPicked] = useState<number | null>(null);
  const inn = live.innings.find((i) => i.innings === picked) ?? live.innings.at(-1);
  const name = (c: string) => live.match?.teams[c]?.name ?? c;
  return (
    <section aria-label="Scorecard and commentary" className="panel overflow-clip">
      <Tabs
        label="Match detail"
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "feed", label: "Ball by ball" },
          { id: "card", label: "Scorecard" },
          { id: "wickets", label: "Wickets" },
        ]}
      >
        {!inn ? (
          <div className="space-y-3 p-4">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-12" />
            ))}
          </div>
        ) : (
          <>
            {tab !== "feed" && live.innings.length > 1 && (
              <div className="px-4 pt-3">
                <Segmented
                  label="Innings"
                  value={String(inn.innings)}
                  onChange={(v) => setPicked(Number(v))}
                  options={live.innings.map((i) => ({ id: String(i.innings), label: name(i.battingTeam) }))}
                />
              </div>
            )}
            {tab === "feed" && <FeedList balls={live.balls} name={name} />}
            {tab === "card" && <Card inn={inn} squad={live.match?.squads[inn.battingTeam] ?? []} />}
            {tab === "wickets" && <Wickets inn={inn} />}
          </>
        )}
      </Tabs>
    </section>
  );
}

function FeedList({ balls, name }: { balls: Ball[]; name: (c: string) => string }) {
  const [count, setCount] = useState(18);
  const shown = useMemo(() => balls.slice(-count).reverse(), [balls, count]);
  return (
    <div>
      <ol className="divide-y divide-line/60">
        {shown.map((b) => (
          <li key={b.seq}>
            {b.overEnd && (
              <p className="flex justify-between gap-3 bg-raised/60 px-4 py-2 text-[13px] font-semibold">
                <span>
                  {b.matchEnd
                    ? b.result?.text
                    : b.inningsEnd
                      ? `${name(b.battingTeam)} innings closed`
                      : `End of over ${b.over}: ${plural(b.overRuns, "run")}`}
                </span>
                <span className="num text-muted">
                  {b.battingTeam} {b.score.runs}/{b.score.wickets}
                </span>
              </p>
            )}
            <div className="grid grid-cols-[2.6rem_2.4rem_1fr] items-start gap-x-2 px-4 py-3">
              <span className="num pt-1.5 text-[13px] text-muted">{b.label}</span>
              <BallBubble symbol={b.symbol} />
              <div className="min-w-0 pl-1">
                <p
                  className={`leading-snug ${b.isWicket ? "font-semibold text-coral" : b.isFour || b.isSix ? "font-semibold" : ""}`}
                >
                  {b.text}
                </p>
                <p className="mt-1 min-h-5 text-sm leading-snug text-muted">
                  {b.commentarySource === "ai" && (
                    <Sparkles
                      aria-label="AI commentary"
                      className="mr-1.5 inline size-3.5 -translate-y-px text-indigo"
                    />
                  )}
                  {b.commentary}
                </p>
              </div>
            </div>
          </li>
        ))}
      </ol>
      {balls.length > count && (
        <div className="p-3">
          <button className="btn btn-quiet w-full" onClick={() => setCount((n) => n + 36)}>
            Show earlier balls
          </button>
        </div>
      )}
    </div>
  );
}

const th = "px-1 sm:px-1.5 py-2 text-right text-xs font-normal text-muted last:pr-4";
const td = "num px-1 sm:px-1.5 py-2.5 text-right text-[13px] sm:text-sm last:pr-4";

function Card({ inn, squad }: { inn: Innings; squad: { id: string; name: string }[] }) {
  const toBat = squad.filter((p) => !inn.batting.some((b) => b.id === p.id));
  return (
    <div className="pb-4 text-sm">
      <table className="w-full">
        <caption className="sr-only">Batting</caption>
        <thead>
          <tr className="border-b border-line">
            <th scope="col" className="py-2 pl-4 text-left text-xs font-normal text-muted">
              Batting
            </th>
            <th scope="col" className={th}>
              R
            </th>
            <th scope="col" className={th}>
              B
            </th>
            <th scope="col" className={th}>
              4s
            </th>
            <th scope="col" className={th}>
              6s
            </th>
            <th scope="col" className={th}>
              SR
            </th>
          </tr>
        </thead>
        <tbody>
          {inn.batting.map((b) => (
            <tr key={b.id} className="border-b border-line/60">
              <th scope="row" className="py-2 pl-4 text-left font-semibold">
                {b.name}
                {b.id === inn.strikerId && !b.out && (
                  <span className="ml-1 text-amber" aria-label="on strike">
                    *
                  </span>
                )}
                <span className={`block text-xs font-normal ${b.out ? "text-muted" : "text-sage"}`}>
                  {b.out ?? "not out"}
                </span>
              </th>
              <td className={`${td} font-bold ${b.runs >= 50 ? "text-amber" : ""}`}>{b.runs}</td>
              <td className={td}>{b.balls}</td>
              <td className={td}>{b.fours}</td>
              <td className={td}>{b.sixes}</td>
              <td className={td}>{strikeRate(b.runs, b.balls).toFixed(1)}</td>
            </tr>
          ))}
          <tr className="border-b border-line/60">
            <th scope="row" className="py-2.5 pl-4 text-left font-semibold">
              Extras
            </th>
            <td className={`${td} font-bold`}>{inn.extras.total}</td>
            <td colSpan={4} className="num px-1.5 pr-4 text-right text-xs text-muted">
              wd {inn.extras.wide}, nb {inn.extras.noball}, b {inn.extras.bye}, lb {inn.extras.legbye}
            </td>
          </tr>
          <tr>
            <th scope="row" className="py-2.5 pl-4 text-left font-bold">
              Total
            </th>
            <td colSpan={5} className="num px-1.5 pr-4 text-right font-bold">
              {inn.runs}/{inn.wickets}{" "}
              <span className="font-normal text-muted">
                ({overs(inn.balls)} ov, {rate(inn.runs, inn.balls).toFixed(2)} an over)
              </span>
            </td>
          </tr>
        </tbody>
      </table>
      {toBat.length > 0 && (
        <p className="border-t border-line px-4 py-2.5 text-[13px] text-muted">
          Yet to bat: {toBat.map((p) => p.name).join(", ")}
        </p>
      )}
      <table className="w-full border-t border-line">
        <caption className="sr-only">Bowling</caption>
        <thead>
          <tr className="border-b border-line">
            <th scope="col" className="py-2 pl-4 text-left text-xs font-normal text-muted">
              Bowling
            </th>
            <th scope="col" className={th}>
              O
            </th>
            <th scope="col" className={th}>
              M
            </th>
            <th scope="col" className={th}>
              R
            </th>
            <th scope="col" className={th}>
              W
            </th>
            <th scope="col" className={th}>
              Econ
            </th>
          </tr>
        </thead>
        <tbody>
          {inn.bowling.map((b) => (
            <tr key={b.id} className="border-b border-line/60 last:border-0">
              <th scope="row" className="py-2.5 pl-4 text-left font-semibold">
                {b.name}
              </th>
              <td className={td}>{overs(b.balls)}</td>
              <td className={td}>{b.maidens}</td>
              <td className={td}>{b.runs}</td>
              <td className={`${td} font-bold ${b.wickets ? "text-coral" : ""}`}>{b.wickets}</td>
              <td className={td}>{rate(b.runs, b.balls).toFixed(1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Wickets({ inn }: { inn: Innings }) {
  if (!inn.fallOfWickets.length)
    return <p className="p-6 text-center text-muted">No wickets yet. The openers are still in.</p>;
  return (
    <ol className="divide-y divide-line/60 pb-2">
      {inn.fallOfWickets.map((w) => (
        <li key={w.wicket} className="flex items-center gap-4 px-4 py-3">
          <span className="num w-16 text-lg font-bold">
            {w.runs}/{w.wicket}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block font-semibold">{w.player}</span>
            <span className="block text-sm text-muted">{inn.batting.find((b) => b.id === w.playerId)?.out}</span>
          </span>
          <span className="num text-sm text-muted">{w.over} ov</span>
        </li>
      ))}
    </ol>
  );
}
