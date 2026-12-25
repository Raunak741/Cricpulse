"use client";
import { useEffect, useRef, useState } from "react";
import { useMatch } from "@/hooks/useMatch";
import { useMatches } from "@/hooks/useMatches";
import { SessionProvider, useSession } from "@/hooks/useSession";
import { ToastProvider } from "@/hooks/useToast";
import { AskMatchAI } from "./AskMatchAI";
import { AuthDialog } from "./AuthDialog";
import { Header, MobileNav, SimulatorControls, type Section } from "./Chrome";
import { MatchIntelligence } from "./MatchIntelligence";
import { Leaderboard, PredictionCard } from "./PredictionCard";
import { RealMatches } from "./RealMatches";
import { MiniScore, Scoreboard } from "./Scoreboard";
import { ScorecardTabs } from "./ScorecardTabs";
import { WatchRoom } from "./WatchRoom";
import { WhileAway } from "./WhileAway";

export function MatchCentre() {
  return (
    <ToastProvider>
      <SessionProvider>
        <Centre />
      </SessionProvider>
    </ToastProvider>
  );
}

function Centre() {
  const [matchId, setMatchId] = useState("demo");
  const [section, setSection] = useState<Section>("score");
  const [real, setReal] = useState(false);
  const [heroGone, setHeroGone] = useState(false);
  const { session } = useSession();
  const live = useMatch(matchId, session?.token ?? null);
  const { matches, hasReal } = useMatches();
  const hero = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    if (q.get("match")) setMatchId(q.get("match")!);
    if (q.get("room")) setSection("room");
    if (q.get("view") === "real") setReal(true);
    if ("serviceWorker" in navigator && process.env.NODE_ENV === "production")
      navigator.serviceWorker.register("/sw.js").catch(() => null);
  }, []);
  useEffect(() => {
    if (!hero.current) return;
    const o = new IntersectionObserver(([e]) => setHeroGone(!e!.isIntersecting), { rootMargin: "-120px 0px 0px" });
    o.observe(hero.current);
    return () => o.disconnect();
  }, [live.error, section, real]);

  const pick = (id: string) => {
    setReal(false);
    setMatchId(id);
    window.history.replaceState(null, "", id === "demo" ? "/" : `/?match=${id}`);
  };
  const showReal = () => {
    setReal(true);
    window.history.replaceState(null, "", "/?view=real");
    window.scrollTo({ top: 0 });
  };
  const go = (s: Section) => {
    if (real) pick(matchId);
    setSection(s);
    window.scrollTo({ top: 0 });
  };
  const show = (s: Section) => (section === s ? "" : "max-lg:hidden");
  const { last, match } = live;

  // Screen readers hear the moments that matter, not all 240 balls.
  const spoken =
    last && (last.isWicket || last.isFour || last.isSix || last.overEnd)
      ? `${last.text}. ${last.battingTeam} ${last.score.runs} for ${last.score.wickets}`
      : "";

  return (
    <>
      <a
        href="#main"
        className="sr-only z-50 rounded-lg bg-ink px-4 py-2 text-night focus:not-sr-only focus:fixed focus:left-4 focus:top-4"
      >
        Skip to the match
      </a>
      <p className="sr-only" aria-live="polite">
        {real ? "" : spoken}
      </p>
      <Header
        live={live}
        matches={matches}
        matchId={matchId}
        onMatch={pick}
        hasReal={hasReal}
        real={real}
        onReal={showReal}
      />
      {!real && (
        <MiniScore
          live={live}
          className={`sticky top-0 z-30 ${section === "score" && !heroGone ? "hidden" : heroGone ? "" : "lg:hidden"}`}
        />
      )}
      <main id="main" className="mx-auto max-w-[1680px] space-y-4 px-3 pb-28 pt-3 sm:px-4 lg:px-6 lg:pb-10 lg:pt-5">
        {!real && !live.error && (
          <h1 className="sr-only">
            {match ? `${match.teams[match.home]?.name} v ${match.teams[match.away]?.name}, demo match` : "CricPulse"}
          </h1>
        )}
        {real ? (
          <RealMatches onDemo={() => pick(matchId)} />
        ) : live.error ? (
          <div role="alert" className="panel mx-auto mt-10 max-w-md p-8 text-center">
            <h1 className="text-xl font-bold">The match didn't load</h1>
            <p className="mt-2 text-muted">{live.error}.</p>
            <div className="mt-5 flex justify-center gap-2">
              <button className="btn btn-main" onClick={live.retry}>
                Try again
              </button>
              {matchId !== "demo" && (
                <button className="btn btn-quiet" onClick={() => pick("demo")}>
                  Go to the demo match
                </button>
              )}
            </div>
          </div>
        ) : (
          <>
            {live.status === "waking" && (
              <p role="status" className="rounded-lg border border-amber/40 bg-amber/10 px-4 py-2.5 text-sm">
                Waking the server up. It sleeps when nobody visits, and needs up to a minute.
                {last && (
                  <>
                    {" "}
                    Until then, this is the match as of <span className="num">{last.score.overs}</span> overs.
                  </>
                )}
              </p>
            )}
            {live.status === "offline" && last && (
              <p role="status" className="rounded-lg border border-coral/40 bg-coral/10 px-4 py-2.5 text-sm">
                {navigator.onLine ? "The server can't be reached." : "You're offline."} This is the match as of{" "}
                <span className="num">{last.score.overs}</span> overs. It will catch up by itself
                {navigator.onLine ? "" : " when you're back"}.
              </p>
            )}
            <WhileAway key={matchId} live={live} />
            {(match?.simulated ?? true) && (
              <p className={`text-sm text-muted ${show("score")}`}>
                <b className="font-semibold text-ink">Demo match.</b> Simulated, with made-up players.
                {hasReal !== false && (
                  <>
                    {" "}
                    <button
                      onClick={showReal}
                      className={`py-1 font-semibold text-ink underline underline-offset-2 ${hasReal ? "" : "invisible"}`}
                    >
                      See real matches
                    </button>
                  </>
                )}
              </p>
            )}
            <div ref={hero} className={show("score")}>
              <Scoreboard live={live} />
            </div>
            {match?.previous && last && last.innings === 1 && last.score.balls < 24 && (
              <p className={`text-sm text-muted ${show("score")}`}>
                Last match: <span className="font-semibold text-ink">{match.previous.result.text}</span>.{" "}
                {match.previous.innings.map((i) => `${i.battingTeam} ${i.runs}/${i.wickets}`).join(", ")}
              </p>
            )}
            <SimulatorControls matchId={matchId} />
            <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)_minmax(0,0.92fr)]">
              <div className={`min-w-0 space-y-4 ${show("score")}`}>
                <ScorecardTabs live={live} />
              </div>
              <div className="min-w-0 space-y-4 max-lg:contents">
                <div className={`max-lg:order-1 ${show("predict")}`}>
                  <PredictionCard key={matchId} live={live} />
                </div>
                <div className={`max-lg:order-2 ${show("ai")}`}>
                  <MatchIntelligence live={live} />
                </div>
              </div>
              <div className="min-w-0 space-y-4 max-lg:contents">
                <div className={`max-lg:order-1 ${show("ai")}`}>
                  <AskMatchAI matchId={matchId} />
                </div>
                <div className={`max-lg:order-1 ${show("room")}`}>
                  <WatchRoom live={live} />
                </div>
                <div className={`max-lg:order-2 ${show("predict")}`}>
                  <Leaderboard live={live} />
                </div>
              </div>
            </div>
            <footer className="pt-2 text-center text-[13px] text-muted">
              <p>{match ? `${match.venue}. ` : ""}This demo match never stops, so there's always something to watch.</p>
              <p className="flex flex-wrap justify-center gap-x-5 font-semibold text-ink underline underline-offset-2">
                <a href="/proof" className="py-1.5">
                  Put this site to the test
                </a>
                <a href="/privacy" className="py-1.5">
                  What we keep and who sees it
                </a>
              </p>
            </footer>
          </>
        )}
      </main>
      <MobileNav value={real ? null : section} onChange={go} />
      <AuthDialog />
    </>
  );
}
