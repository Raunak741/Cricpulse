"use client";
import {
  Bell,
  BellRing,
  ChartNoAxesColumn,
  Globe,
  ListOrdered,
  MessagesSquare,
  Settings2,
  Target,
  UserRound,
} from "lucide-react";
import { useEffect, useState } from "react";
import { api, message } from "@/lib/api";
import type { LiveMatch } from "@/hooks/useMatch";
import { useSession } from "@/hooks/useSession";
import { useToast } from "@/hooks/useToast";
import type { MatchSummary } from "@/types";
import { AccountDialog } from "./AccountDialog";
import { DemoTag, StatusPill } from "./Scoreboard";
import { Segmented } from "./ui";

export type Section = "score" | "predict" | "ai" | "room";

export function MobileNav({ value, onChange }: { value: Section | null; onChange: (s: Section) => void }) {
  const items = [
    ["score", "Scorecard", ListOrdered],
    ["predict", "Predict", Target],
    ["ai", "Match AI", ChartNoAxesColumn],
    ["room", "Watch room", MessagesSquare],
  ] as const;
  return (
    <nav
      aria-label="Sections"
      className="fixed inset-x-0 bottom-0 z-40 grid grid-cols-4 border-t border-line bg-card pb-[env(safe-area-inset-bottom)] lg:hidden"
    >
      {items.map(([id, label, Icon]) => (
        <button
          key={id}
          aria-current={value === id ? "page" : undefined}
          onClick={() => onChange(id)}
          className={`relative flex min-h-[3.75rem] flex-col items-center justify-center gap-1 text-xs font-semibold ${value === id ? "text-ink" : "text-muted"}`}
        >
          {value === id && <span aria-hidden className="absolute top-0 h-0.5 w-10 rounded-b bg-ink" />}
          <Icon aria-hidden className="size-5" />
          {label}
        </button>
      ))}
    </nav>
  );
}

export interface Switcher {
  live: LiveMatch;
  matches: MatchSummary[];
  matchId: string;
  onMatch: (id: string) => void;
  hasReal: boolean | null;
  real: boolean;
  onReal: () => void;
}

export function Header(p: Switcher) {
  const { live, matchId, real } = p;
  const { session, openDialog } = useSession();
  const [account, setAccount] = useState(false);
  useEffect(() => {
    if (!session) setAccount(false);
  }, [session]);
  return (
    <header className="border-b border-line">
      <div className="mx-auto flex max-w-[1680px] flex-wrap items-center gap-x-6 gap-y-2 px-4 py-2.5 lg:flex-nowrap lg:px-6">
        <p className="flex items-center gap-2.5 text-lg font-extrabold tracking-tight">
          <Logo />
          CricPulse
        </p>
        <div className="order-3 w-full min-w-0 lg:order-none lg:w-auto lg:flex-1">
          <MatchSwitcher {...p} />
        </div>
        <div className="ml-auto flex min-h-11 items-center gap-2">
          {!real && (
            <>
              <span className="hidden lg:block">
                <StatusPill status={live.status} latency={live.latency} />
              </span>
              <WicketAlerts matchId={matchId} round={live.match?.round} />
            </>
          )}
          {session ? (
            <button
              onClick={() => setAccount(true)}
              aria-haspopup="dialog"
              title="Your account"
              className="flex min-h-11 items-center gap-2 rounded-lg px-2 text-sm font-semibold hover:bg-raised"
            >
              <UserRound aria-hidden className="size-4 text-muted" />
              <span className="max-w-28 truncate">{session.user.name}</span>
              <span className="sr-only">, your account</span>
            </button>
          ) : (
            <button onClick={() => openDialog()} className="btn btn-main !min-h-10 !px-4 !text-sm">
              Join
            </button>
          )}
          <AccountDialog open={account && session !== null} onClose={() => setAccount(false)} />
        </div>
      </div>
    </header>
  );
}

export const Logo = () => (
  <svg aria-hidden viewBox="0 0 28 28" className="size-7">
    {[
      [2, 12, "#5b6b85"],
      [7, 7, "#34d399"],
      [12, 12, "#5b6b85"],
      [17, 2, "#a78bfa"],
      [22, 19, "#f87171"],
    ].map(([x, y, c]) => (
      <rect key={x} x={x} width="3.6" y={y} height={y === 19 ? 8 : 17 - Number(y)} rx="1" fill={String(c)} />
    ))}
  </svg>
);

function MatchSwitcher({ live, matches, matchId, onMatch, hasReal, real, onReal }: Switcher) {
  const look = (on: boolean) =>
    `flex min-h-11 shrink-0 items-center gap-2.5 rounded-lg border px-3 text-sm ${on ? "border-muted/60 bg-card" : "border-line text-muted hover:text-ink"}`;
  return (
    <nav
      aria-label="Matches"
      className="-mx-4 flex min-h-11 gap-2 overflow-x-auto px-4 [scrollbar-width:none] lg:mx-0 lg:px-0"
    >
      {hasReal && (
        <button aria-current={real ? "true" : undefined} onClick={onReal} className={`${look(real)} font-semibold`}>
          <Globe aria-hidden className="size-4" />
          Real matches
        </button>
      )}
      {matches.map((m) => {
        const on = !real && m.id === matchId,
          mine = m.id === matchId ? live.last : undefined;
        const s = mine ? { team: mine.battingTeam, ...mine.score } : { team: m.battingTeam, ...m.score };
        return (
          <button key={m.id} aria-current={on ? "true" : undefined} onClick={() => onMatch(m.id)} className={look(on)}>
            <DemoTag />
            <span className="font-semibold">
              {m.home} v {m.away}
            </span>
            <span className="num text-[13px]">
              {s.team} {s.runs}/{s.wickets} <span className="text-muted">{s.overs}</span>
            </span>
          </button>
        );
      })}
    </nav>
  );
}

const bytes = (b64: string) => Uint8Array.from(atob(b64.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

/** Push notifications for wickets, for the match being played now. They stop by themselves when it ends. */
function WicketAlerts({ matchId, round }: { matchId: string; round: number | undefined }) {
  const toast = useToast();
  const [can, setCan] = useState(false);
  const [onFor, setOnFor] = useState<string | null>(null);
  const on = onFor === `${matchId}:${round}`;
  useEffect(() => {
    setCan("serviceWorker" in navigator && "PushManager" in window && "Notification" in window);
  }, []);
  if (!can) return null;
  const toggle = async () => {
    try {
      const reg = await navigator.serviceWorker.ready;
      const old = await reg.pushManager.getSubscription();
      if (on) {
        await old?.unsubscribe();
        setOnFor(null);
        return toast("Wicket alerts are off");
      }
      if ((await Notification.requestPermission()) !== "granted")
        return toast("Allow notifications in your browser to get wicket alerts", "bad");
      const { publicKey } = await api<{ publicKey: string }>(`/api/matches/${matchId}/push-key`);
      const sub =
        old ?? (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(publicKey) }));
      const r = await api<{ round: number }>(`/api/matches/${matchId}/push`, { body: sub.toJSON() });
      setOnFor(`${matchId}:${r.round}`);
      toast("You'll get an alert for every wicket until this match ends", "good");
    } catch (e) {
      toast(e instanceof DOMException ? "This browser couldn't turn on alerts" : message(e), "bad");
    }
  };
  return (
    <button
      onClick={toggle}
      aria-pressed={on}
      aria-label="Wicket alerts"
      title="Wicket alerts"
      className="flex size-11 items-center justify-center rounded-lg text-muted hover:text-ink"
    >
      {on ? <BellRing className="size-5 text-amber" /> : <Bell className="size-5" />}
    </button>
  );
}

/** Only admins see this, and the server checks the role again on every request. */
export function SimulatorControls({ matchId }: { matchId: string }) {
  const { session } = useSession();
  const toast = useToast();
  const [speed, setSpeed] = useState<"1" | "2" | "4">("1");
  if (session?.user.role !== "admin") return null;
  const run = (body: Record<string, unknown>) =>
    api(`/api/matches/${matchId}/simulate`, { token: session.token, body }).catch((e) => toast(message(e), "bad"));
  return (
    <details className="panel px-4">
      <summary className="flex min-h-11 items-center gap-2 text-sm font-semibold">
        <Settings2 aria-hidden className="size-4 text-muted" />
        Simulator controls
      </summary>
      <div className="flex flex-wrap items-center gap-2 pb-4 pt-1">
        <Segmented
          label="Speed"
          value={speed}
          onChange={(v) => {
            setSpeed(v);
            void run({ action: "speed", speed: Number(v) });
          }}
          options={[
            { id: "1", label: "1x" },
            { id: "2", label: "2x" },
            { id: "4", label: "4x" },
          ]}
        />
        <button className="btn btn-quiet" onClick={() => void run({ action: "pause" })}>
          Pause for a minute
        </button>
        <button className="btn btn-quiet" onClick={() => void run({ action: "resume" })}>
          Resume
        </button>
        <button className="btn btn-quiet" onClick={() => void run({ action: "restart" })}>
          Restart match
        </button>
        <span className="mx-1 h-6 w-px bg-line" aria-hidden />
        {[
          ["0", "Dot"],
          ["4", "Four"],
          ["6", "Six"],
          ["W", "Wicket"],
          ["wd", "Wide"],
        ].map(([o, l]) => (
          <button key={o} className="btn btn-quiet !px-3" onClick={() => void run({ action: "ball", outcome: o })}>
            Bowl {l!.toLowerCase()}
          </button>
        ))}
      </div>
    </details>
  );
}
