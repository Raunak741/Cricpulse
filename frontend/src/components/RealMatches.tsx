"use client";
import { ArrowLeft } from "lucide-react";
import type { ReactNode } from "react";
import { useRealMatches } from "@/hooks/useRealMatches";
import { ageText, byState, dayText, isLate, startText } from "@/lib/real";
import type { RealMatch } from "@/types";
import { Skeleton } from "./ui";

export function RealMatches({ onDemo }: { onDemo: () => void }) {
  const { data, error, retry } = useRealMatches();
  const back = (
    <button className="btn btn-quiet" onClick={onDemo}>
      <ArrowLeft aria-hidden className="size-4" />
      Demo match
    </button>
  );
  const now = Date.now();

  if (!data && error)
    return (
      <Message title="Real matches didn't load" text={`${error}.`}>
        <button className="btn btn-main" onClick={retry}>
          Try again
        </button>
        {back}
      </Message>
    );
  if (data && !data.on)
    return (
      <Message title="Real scores aren't switched on" text="This site is only showing its demo match for now.">
        {back}
      </Message>
    );
  if (data && data.ageSeconds === null)
    return (
      <Message
        title="Real scores can't be reached right now"
        text="The service we get them from isn't answering. This page keeps trying by itself."
      >
        {back}
      </Message>
    );

  const { live, upcoming, finished } = byState(data?.matches ?? [], now);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div>
          <h1 className="text-2xl font-extrabold tracking-tight lg:text-3xl">Real matches</h1>
          <p className="mt-1 max-w-[62ch] text-sm text-muted">
            {data && (
              <>
                <span className="font-semibold text-ink">{ageText(data.ageSeconds!)}</span>.{" "}
              </>
            )}
            Scores come from{" "}
            <a
              className="underline underline-offset-2 hover:text-ink"
              href={data?.source.url ?? "https://cricketdata.org/"}
              target="_blank"
              rel="noreferrer"
            >
              CricketData.org
            </a>
            , a free service: they run a few minutes behind play, and some matches get no live score. Predictions, chat
            and Ask the match belong to the demo match.
          </p>
        </div>
        <div className="max-sm:hidden">{back}</div>
      </div>
      {data?.stale && (
        <p role="status" className="rounded-lg border border-amber/40 bg-amber/10 px-4 py-2.5 text-sm">
          These scores are old: new ones aren't coming through at the moment. Play may have moved on.
        </p>
      )}
      {/* Phones read down: now, next, results. Wide screens put the results under what is on now. */}
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
        <div className="min-w-0 space-y-4 max-lg:contents">
          <div className="min-w-0 max-lg:order-1">
            <Group
              title={data?.stale ? "On at the last update" : "On now"}
              loading={!data}
              empty="No matches are being played right now."
            >
              {live.map((m) => (
                <Row key={m.id} m={m} now={now} />
              ))}
            </Group>
          </div>
          <div className="min-w-0 max-lg:order-3">
            <Group title="Finished" loading={!data} empty="No recent results.">
              {finished.map((m) => (
                <Row key={m.id} m={m} now={now} />
              ))}
            </Group>
          </div>
        </div>
        <div className="min-w-0 max-lg:order-2">
          <Group title="Coming up" loading={!data} empty="Nothing is listed for the next three days.">
            {upcoming.map((m) => (
              <Row key={m.id} m={m} now={now} />
            ))}
          </Group>
        </div>
      </div>
    </div>
  );
}

function Message({ title, text, children }: { title: string; text: string; children: ReactNode }) {
  return (
    <div role="alert" className="panel mx-auto mt-10 max-w-md p-8 text-center">
      <h1 className="text-xl font-bold">{title}</h1>
      <p className="mt-2 text-muted">{text}</p>
      <div className="mt-5 flex flex-wrap justify-center gap-2">{children}</div>
    </div>
  );
}

function Group({
  title,
  loading,
  empty,
  children,
}: {
  title: string;
  loading: boolean;
  empty: string;
  children: ReactNode[];
}) {
  return (
    <section aria-label={title} aria-busy={loading} className="panel min-w-0 overflow-hidden">
      <h2 className="panel-title border-b border-line px-4 py-3 lg:px-5">{title}</h2>
      {loading ? (
        <div className="space-y-3 p-4 lg:p-5">
          <Skeleton className="h-4 w-40" />
          <Skeleton className="h-6 w-full" />
          <Skeleton className="h-6 w-full" />
        </div>
      ) : children.length ? (
        <ul className="divide-y divide-line">{children}</ul>
      ) : (
        <p className="px-4 py-5 text-sm text-muted lg:px-5">{empty}</p>
      )}
    </section>
  );
}

function Row({ m, now }: { m: RealMatch; now: number }) {
  const big = m.state === "live";
  return (
    <li className="px-4 py-3.5 lg:px-5">
      <p className="flex justify-between gap-4 text-[13px] text-muted">
        <span className="min-w-0">{[m.format, m.series].filter(Boolean).join(", ")}</span>
        {m.state === "finished" && <span className="shrink-0">{dayText(m.startsAt, now)}</span>}
      </p>
      <div className={big ? "mt-1.5 space-y-0.5" : "mt-1"}>
        {m.teams.map((t) => (
          <p key={t.name} className="flex items-baseline justify-between gap-4">
            <span className={`min-w-0 font-semibold ${big ? "text-base lg:text-lg" : "text-[15px]"}`}>{t.name}</span>
            {t.score ? (
              <span className="shrink-0 text-right">
                <span className={`num font-bold ${big ? "text-xl lg:text-2xl" : "text-[15px]"}`}>{t.score}</span>
                {t.overs && <span className="num ml-2 text-[13px] text-muted">{t.overs} ov</span>}
              </span>
            ) : (
              m.state !== "upcoming" && (
                <span className="shrink-0 text-[13px] text-muted">{big ? "No score yet" : "No score"}</span>
              )
            )}
          </p>
        ))}
      </div>
      <p className={`mt-1.5 text-sm ${m.state === "upcoming" ? "font-semibold" : "text-muted"}`}>
        {isLate(m, now)
          ? `Due to start: ${startText(m.startsAt, now)}. No score has reached us yet`
          : m.state === "upcoming"
            ? startText(m.startsAt, now)
            : m.note}
      </p>
    </li>
  );
}
