import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { MatchSummary } from "@/types";

/** Every match this server runs, for the switcher, and whether it also has real scores to show (null: not known yet). */
export function useMatches() {
  const [state, setState] = useState<{ matches: MatchSummary[]; hasReal: boolean | null }>({
    matches: [],
    hasReal: null,
  });
  useEffect(() => {
    const load = () => {
      if (document.visibilityState === "visible")
        api<{ matches: MatchSummary[]; realScores?: boolean }>("/api/matches")
          .then((r) => setState({ matches: r.matches, hasReal: !!r.realScores }))
          .catch(() => null);
    };
    load();
    const t = setInterval(load, 15_000);
    document.addEventListener("visibilitychange", load); // whoever comes back should not wait for the next turn
    return () => {
      clearInterval(t);
      document.removeEventListener("visibilitychange", load);
    };
  }, []);
  return state;
}
