"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, socketUrl } from "@/lib/api";
import { audience } from "@/lib/audience";
import { Feed, type FeedStatus } from "@/lib/feed";
import { buildInnings, type Innings } from "@/lib/scorecard";
import { Version } from "@/lib/version";
import type { Ball, ChatMessage, Match, ServerEvent, Settled } from "@/types";

interface Saved {
  match: Match;
  balls: Ball[];
}
const key = (id: string) => `cricpulse:match:${id}`;
/** A free server sleeps after a quiet quarter of an hour. Its host keeps the first request waiting while it starts, about a minute. */
const SLOW_MS = 5_000,
  WAKE_MS = 90_000;

function restore(id: string): Saved | null {
  try {
    return JSON.parse(localStorage.getItem(key(id)) ?? "null") as Saved | null;
  } catch {
    return null;
  }
}

export interface LiveMatch {
  match: Match | null;
  balls: Ball[];
  innings: Innings[];
  last: Ball | undefined;
  names: Record<string, string>;
  status: FeedStatus;
  latency: number | null;
  viewers: number;
  error: string | null;
  retry: () => void;
  chat: { incoming: ChatMessage | null; removed: number | null };
  settled: Settled | null;
  refreshRooms: () => void;
}

export function useMatch(matchId: string, token: string | null): LiveMatch {
  const [match, setMatch] = useState<Match | null>(null);
  const [balls, setBalls] = useState<Ball[]>([]);
  const [status, setStatus] = useState<FeedStatus>("connecting");
  const [latency, setLatency] = useState<number | null>(null);
  const [viewers, setViewers] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [chat, setChat] = useState<LiveMatch["chat"]>({ incoming: null, removed: null });
  const [settled, setSettled] = useState<Settled | null>(null);
  const feed = useRef<Feed | null>(null);
  const version = useRef(new Version());
  const tokenRef = useRef(token);
  tokenRef.current = token;

  useEffect(() => {
    let gone = false,
      tries = 0,
      asking = false,
      looking = true;
    const nobody = audience((on) => {
      looking = on;
      feed.current?.look(on);
      version.current.audience(on);
    });
    const since = Date.now();
    setMatch(null);
    setBalls([]);
    setError(null);
    setSettled(null);
    setLatency(null);
    setStatus("connecting");
    setChat({ incoming: null, removed: null });
    const saved = restore(matchId);
    if (saved) {
      setMatch(saved.match);
      setBalls(saved.balls);
    } // something to look at straight away, or offline

    const begin = async () => {
      if (asking) return; // the last request may still be waiting for the server to wake up
      asking = true;
      let m: Match;
      // A first visit needs the whole match. Asking for both at once saves a round trip.
      const all = saved
        ? null
        : api<{ balls: Ball[] }>(`/api/matches/${matchId}/balls?since=0`).then(
            (r) => r.balls,
            () => null,
          );
      const slow = setTimeout(() => {
        if (!gone && navigator.onLine) setStatus("waking");
      }, SLOW_MS);
      try {
        m = (await api<{ match: Match }>(`/api/matches/${matchId}`)).match;
      } catch (e) {
        if (gone) return;
        const answered = e instanceof ApiError && e.status > 0 && e.status < 500; // no such match, for one
        if (!answered && navigator.onLine && Date.now() - since < WAKE_MS) {
          setStatus("waking");
          again = setTimeout(() => void begin(), 2000 + Math.random() * 2000);
        } else if (saved) {
          setStatus("offline");
          again = setTimeout(() => void begin(), Math.min(30_000, 3000 * 2 ** tries++) * (0.75 + Math.random() / 2));
        } else setError(e instanceof Error ? e.message : "Could not load the match");
        return;
      } finally {
        clearTimeout(slow);
        asking = false;
      }
      if (gone) return;
      const kept =
        saved &&
        saved.match.round === m.round &&
        (saved.balls.at(-1)?.seq ?? 0) <= m.lastSeq &&
        saved.balls[0]?.seq === m.roundStartSeq
          ? saved.balls
          : [];
      setMatch(m);
      setBalls(kept);
      setViewers(m.viewers);

      const onEvent = (e: Exclude<ServerEvent, Ball>) => {
        if (e.type === "hello") version.current.serves(e.build);
        else if (e.type === "viewers") setViewers(e.count);
        else if (e.type === "chat") setChat((c) => ({ ...c, incoming: e.message }));
        else if (e.type === "chat_removed") setChat((c) => ({ ...c, removed: e.id }));
        else if (e.type === "settled") setSettled(e);
        else if (e.type === "summary")
          setMatch(
            (x) =>
              x && {
                ...x,
                summaries: [
                  e.summary,
                  ...x.summaries.filter((s) => s.round !== e.summary.round || s.innings !== e.summary.innings),
                ].slice(0, 4),
              },
          );
        else if (e.type === "commentary") {
          const lines = new Map(e.lines.map((l) => [l.seq, l]));
          setBalls((all) =>
            all.map((b) => {
              const l = lines.get(b.seq);
              return l ? { ...b, commentary: l.text, commentarySource: l.source } : b;
            }),
          );
        }
      };
      const f = (feed.current = new Feed({
        since: kept.at(-1)?.seq ?? m.roundStartSeq - 1,
        socketUrl: (since) => socketUrl(matchId, since),
        fetchBalls: async (since) =>
          (await api<{ balls: Ball[] }>(`/api/matches/${matchId}/balls?since=${since}`)).balls,
        onBalls: (fresh) => {
          const round = fresh.at(-1)!.round;
          setBalls((all) => {
            // A new match has begun: keep only its balls, and remember how the last one ended.
            const ended = [...all, ...fresh].findLast((b) => b.round < round && b.matchEnd);
            if (ended?.result) {
              const inns = buildInnings([...all, ...fresh].filter((b) => b.round === ended.round));
              setMatch(
                (x) =>
                  x && {
                    ...x,
                    previous: {
                      round: ended.round,
                      result: ended.result!,
                      innings: inns.map((i) => ({
                        battingTeam: i.battingTeam,
                        runs: i.runs,
                        wickets: i.wickets,
                        balls: i.balls,
                      })),
                    },
                  },
              );
            }
            return [...all, ...fresh].filter((b) => b.round === round);
          });
          setMatch((x) =>
            x && x.round !== round ? { ...x, round, roundStartSeq: fresh.find((b) => b.round === round)!.seq } : x,
          );
        },
        onEvent,
        onStatus: setStatus,
        onLatency: (ms) => setLatency(Math.round(ms)),
        onReset: () => {
          localStorage.removeItem(key(matchId));
          setAttempt((n) => n + 1);
        },
        onOpen: (send) => {
          if (tokenRef.current) send({ type: "auth", token: tokenRef.current });
        },
      }));
      f.look(looking);
      void f.start(m.lastSeq - f.last, kept.length ? null : all);
    };
    let again: ReturnType<typeof setTimeout> | undefined;
    void begin();

    const nudge = () => {
      if (document.visibilityState !== "visible") return;
      if (feed.current) feed.current.nudge();
      else if (saved) {
        clearTimeout(again);
        tries = 0;
        void begin();
      } // opened offline: look again now
    };
    const lost = () => feed.current?.lost();
    window.addEventListener("online", nudge);
    window.addEventListener("offline", lost);
    document.addEventListener("visibilitychange", nudge);
    return () => {
      gone = true;
      nobody();
      clearTimeout(again);
      feed.current?.stop();
      feed.current = null;
      window.removeEventListener("online", nudge);
      window.removeEventListener("offline", lost);
      document.removeEventListener("visibilitychange", nudge);
    };
  }, [matchId, attempt]);

  const refreshRooms = useCallback(() => feed.current?.send({ type: "auth", token: tokenRef.current }), []); // without a token: logged out, no more room messages
  useEffect(refreshRooms, [token, refreshRooms]);

  // Keep the scorecard for offline use. Every few balls is plenty.
  const last = balls.at(-1);
  useEffect(() => {
    if (!match || !last || last.matchId !== match.id || (last.seq % 5 && !last.overEnd)) return;
    try {
      localStorage.setItem(key(match.id), JSON.stringify({ match, balls } satisfies Saved));
    } catch {
      /* storage full or blocked: the live view does not need it */
    }
  }, [match, balls, last]);

  const names = useMemo(
    () =>
      Object.fromEntries(
        Object.values(match?.squads ?? {})
          .flat()
          .map((p) => [p.id, p.name]),
      ),
    [match?.squads],
  );
  const innings = useMemo(() => buildInnings(balls, names), [balls, names]);
  return {
    match,
    balls,
    innings,
    last,
    names,
    status,
    latency,
    viewers,
    error,
    retry: () => setAttempt((n) => n + 1),
    chat,
    settled,
    refreshRooms,
  };
}
