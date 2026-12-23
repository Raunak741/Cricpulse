import { useCallback, useEffect, useState } from "react";
import { api, message } from "@/lib/api";
import type { RealScores } from "@/types";

/** Asks our own server once a minute while the page is on screen. The server decides when to ask the provider. */
export function useRealMatches() {
  const [data, setData] = useState<RealScores | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(
    () =>
      api<RealScores>("/api/real-matches")
        .then((r) => {
          setData(r);
          setError(null);
        })
        .catch((e) => setError(message(e))),
    [],
  );
  const waiting = !data || (data.on && data.ageSeconds === null);
  useEffect(() => {
    const look = () => {
      if (document.visibilityState === "visible") void load();
    };
    look();
    const t = setInterval(look, waiting ? 15_000 : 60_000);
    document.addEventListener("visibilitychange", look);
    return () => {
      clearInterval(t);
      document.removeEventListener("visibilitychange", look);
    };
  }, [load, waiting]);
  return {
    data,
    error,
    retry: () => {
      setError(null);
      void load();
    },
  };
}
