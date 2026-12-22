"use client";
import { useEffect, useRef, useState } from "react";
import { useMatch } from "@/hooks/useMatch";
import { SessionProvider, useSession } from "@/hooks/useSession";
import { ToastProvider } from "@/hooks/useToast";
import { AskMatchAI } from "./AskMatchAI";
import { AuthDialog } from "./AuthDialog";
import { Header, MobileNav, SimulatorControls, type Section } from "./Chrome";
import { MatchIntelligence } from "./MatchIntelligence";
import { Leaderboard, PredictionCard } from "./PredictionCard";
import { MiniScore, Scoreboard } from "./Scoreboard";
import { ScorecardTabs } from "./ScorecardTabs";
import { WatchRoom } from "./WatchRoom";

export function MatchCentre() {
  return <ToastProvider><SessionProvider><Centre /></SessionProvider></ToastProvider>;
}

function Centre() {
  const [matchId, setMatchId] = useState("demo");
  const [section, setSection] = useState<Section>("score");
  const [heroGone, setHeroGone] = useState(false);
  const { session } = useSession();
  const live = useMatch(matchId, session?.token ?? null);
  const hero = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    if (q.get("match")) setMatchId(q.get("match")!);
    if (q.get("room")) setSection("room");
    if ("serviceWorker" in navigator && process.env.NODE_ENV === "production") navigator.serviceWorker.register("/sw.js").catch(() => null);
  }, []);
  useEffect(() => {
    if (!hero.current) return;
    const o = new IntersectionObserver(([e]) => setHeroGone(!e!.isIntersecting), { rootMargin: "-120px 0px 0px" });
    o.observe(hero.current);
    return () => o.disconnect();
  }, [live.error, section]);

  const pick = (id: string) => { setMatchId(id); window.history.replaceState(null, "", id === "demo" ? "/" : `/?match=${id}`); };
  const go = (s: Section) => { setSection(s); window.scrollTo({ top: 0 }); };
  const show = (s: Section) => (section === s ? "" : "max-lg:hidden");
  const { last, match } = live;

  // Screen readers hear the moments that matter, not all 240 balls.
  const spoken = last && (last.isWicket || last.isFour || last.isSix || last.overEnd) ? `${last.text}. ${last.battingTeam} ${last.score.runs} for ${last.score.wickets}` : "";

  return (
    <>
      <a href="#main" className="sr-only z-50 rounded-lg bg-ink px-4 py-2 text-night focus:not-sr-only focus:fixed focus:left-4 focus:top-4">Skip to the match</a>
      <p className="sr-only" aria-live="polite">{spoken}</p>
      <Header live={live} matchId={matchId} onMatch={pick} />
      <MiniScore live={live} className={`sticky top-0 z-30 ${section === "score" && !heroGone ? "hidden" : heroGone ? "" : "lg:hidden"}`} />
      <main id="main" className="mx-auto max-w-[1680px] space-y-4 px-3 pb-28 pt-3 sm:px-4 lg:px-6 lg:pb-10 lg:pt-5">
        {live.error ? (
          <div role="alert" className="panel mx-auto mt-10 max-w-md p-8 text-center">
            <h1 className="text-xl font-bold">The match didn't load</h1>
            <p className="mt-2 text-muted">{live.error}.</p>
            <div className="mt-5 flex justify-center gap-2"><button className="btn btn-main" onClick={live.retry}>Try again</button>{matchId !== "demo" && <button className="btn btn-quiet" onClick={() => pick("demo")}>Go to the live match</button>}</div>
          </div>
        ) : (
          <>
            {live.status === "offline" && last && <p role="status" className="rounded-lg border border-coral/40 bg-coral/10 px-4 py-2.5 text-sm">You're offline. This is the match as of <span className="num">{last.score.overs}</span> overs. It will catch up by itself when you're back.</p>}
            {match?.previous && last && last.innings === 1 && last.score.balls < 24 && <p className={`text-sm text-muted ${show("score")}`}>Last match: <span className="font-semibold text-ink">{match.previous.result.text}</span>. {match.previous.innings.map((i) => `${i.battingTeam} ${i.runs}/${i.wickets}`).join(", ")}</p>}
            <div ref={hero} className={show("score")}><Scoreboard live={live} /></div>
            <SimulatorControls matchId={matchId} />
            <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)_minmax(0,0.92fr)]">
              <div className={`min-w-0 space-y-4 ${show("score")}`}><ScorecardTabs live={live} /></div>
              <div className="min-w-0 space-y-4 max-lg:contents">
                <div className={`max-lg:order-1 ${show("predict")}`}><PredictionCard live={live} /></div>
                <div className={`max-lg:order-2 ${show("ai")}`}><MatchIntelligence live={live} /></div>
              </div>
              <div className="min-w-0 space-y-4 max-lg:contents">
                <div className={`max-lg:order-1 ${show("ai")}`}><AskMatchAI matchId={matchId} /></div>
                <div className={`max-lg:order-1 ${show("room")}`}><WatchRoom live={live} /></div>
                <div className={`max-lg:order-2 ${show("predict")}`}><Leaderboard live={live} /></div>
              </div>
            </div>
            <footer className="pt-2 text-center text-[13px] text-muted">{match ? `${match.venue}. ` : ""}A simulated match with fictional players. It never stops, so there's always something to watch.</footer>
          </>
        )}
      </main>
      <MobileNav value={section} onChange={go} />
      <AuthDialog />
    </>
  );
}
