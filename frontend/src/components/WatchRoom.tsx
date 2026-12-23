"use client";
import { Copy, LogOut, SendHorizontal, Trash2, Users } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { api, message } from "@/lib/api";
import type { LiveMatch } from "@/hooks/useMatch";
import { useNewest } from "@/hooks/useNewest";
import { useSession } from "@/hooks/useSession";
import { useToast } from "@/hooks/useToast";
import type { Ball, ChatMessage, Room } from "@/types";
import { Leaderboard } from "./PredictionCard";
import { BallBubble, plural, Segmented, Skeleton, surname } from "./ui";

export function WatchRoom({ live }: { live: LiveMatch }) {
  const { session, withSession } = useSession();
  const toast = useToast();
  const id = live.match?.id;
  const token = session?.token;
  const [rooms, setRooms] = useState<Room[]>([]);
  const [where, setWhere] = useState("all");
  const [panel, setPanel] = useState<"chat" | "table">("chat");
  const room = rooms.find((r) => r.code === where && r.matchId === id);
  const { refreshRooms } = live;

  const begin = useNewest();
  const load = useCallback(
    async (t: string | undefined) => {
      const newest = begin();
      if (!t) return setRooms([]);
      try {
        const r = await api<{ rooms: Room[] }>("/api/rooms", { token: t });
        if (newest()) setRooms(r.rooms);
      } catch {
        /* keep what we have */
      }
    },
    [begin],
  );
  useEffect(() => {
    void load(token);
  }, [load, token]);

  // A shared link (?room=CODE) joins once the fan has a name.
  const invited = useRef(false);
  useEffect(() => {
    const code = new URLSearchParams(window.location.search).get("room");
    if (invited.current || !code || !id) return;
    invited.current = true;
    withSession((s) => join(code, s.token));
  });

  // Asking again also drops a list that set out before we were in this room.
  const entered = (r: Room, t: string) => {
    setRooms((x) => [...x.filter((y) => y.code !== r.code), r]);
    setWhere(r.code);
    setPanel("chat");
    refreshRooms();
    void load(t);
  };
  const join = async (code: string, t: string) => {
    try {
      const { room: r } = await api<{ room: Room }>("/api/rooms/join", { token: t, body: { code } });
      entered(r, t);
      toast(`You're in ${r.name}`, "good");
    } catch (e) {
      toast(message(e), "bad");
    }
  };
  const create = async (name: string, t: string) => {
    try {
      entered((await api<{ room: Room }>("/api/rooms", { token: t, body: { name, matchId: id } })).room, t);
    } catch (e) {
      toast(message(e), "bad");
    }
  };
  const leave = async () => {
    if (!room || !token) return;
    await api(`/api/rooms/${room.code}/membership`, { method: "DELETE", token }).catch(() => null);
    setWhere("all");
    setRooms((x) => x.filter((r) => r.code !== room.code));
    refreshRooms();
    void load(token);
  };
  const share = async () => {
    const url = `${window.location.origin}/?match=${id}&room=${room!.code}`;
    try {
      if (navigator.share && matchMedia("(pointer: coarse)").matches)
        await navigator.share({ title: room!.name, text: `Watch with us. Room code ${room!.code}`, url });
      else {
        await navigator.clipboard.writeText(url);
        toast("Invite link copied", "good");
      }
    } catch {
      /* closed the share sheet */
    }
  };
  const here = rooms.filter((r) => r.matchId === id);

  return (
    <section aria-labelledby="room-title" className="panel flex flex-col overflow-clip">
      <div className="flex items-center justify-between gap-3 px-4 pt-3">
        <h2 id="room-title" className="panel-title">
          {room?.name ?? "Fan chat"}
        </h2>
        <span className="flex items-center gap-1.5 text-[13px] text-muted">
          <Users aria-hidden className="size-4" />
          {room ? (
            plural(room.members, "member")
          ) : (
            <>
              <span className="num">{live.viewers}</span> watching
            </>
          )}
        </span>
      </div>
      {here.length > 0 && (
        <div className="scroll flex gap-1.5 overflow-x-auto px-4 pt-2">
          {[{ code: "all", name: "Everyone" }, ...here].map((r) => (
            <button
              key={r.code}
              aria-pressed={where === r.code}
              onClick={() => {
                setWhere(r.code);
                setPanel("chat");
              }}
              className={`min-h-9 shrink-0 rounded-full border px-3 text-[13px] font-semibold ${where === r.code ? "border-ink" : "border-line text-muted hover:text-ink"}`}
            >
              {r.name}
            </button>
          ))}
        </div>
      )}
      {room && (
        <div className="mt-3 flex flex-wrap items-center gap-2 border-y border-line bg-raised/50 px-4 py-2">
          <button onClick={share} className="flex min-h-10 items-center gap-2 text-sm font-semibold">
            <span className="num tracking-[0.12em] text-amber">{room.code}</span>
            <Copy aria-hidden className="size-4 text-muted" />
            <span className="sr-only">Share the invite</span>
          </button>
          <span className="flex-1" />
          <Segmented
            label="Room view"
            value={panel}
            onChange={setPanel}
            options={[
              { id: "chat", label: "Chat" },
              { id: "table", label: "Table" },
            ]}
          />
          <button
            onClick={leave}
            aria-label={`Leave ${room.name}`}
            className="flex size-10 items-center justify-center rounded-lg text-muted hover:text-coral"
          >
            <LogOut className="size-4" />
          </button>
        </div>
      )}
      {room && panel === "table" ? (
        <Leaderboard live={live} room={room.code} />
      ) : (
        <Chat key={`${id} ${room?.code}`} live={live} room={room?.code ?? null} />
      )}
      {!room && (
        <RoomForms
          onCreate={(n) => withSession((s) => create(n, s.token))}
          onJoin={(c) => withSession((s) => join(c, s.token))}
        />
      )}
    </section>
  );
}

function RoomForms({ onCreate, onJoin }: { onCreate: (name: string) => void; onJoin: (code: string) => void }) {
  const [name, setName] = useState(""),
    [code, setCode] = useState("");
  return (
    <details className="border-t border-line px-4 py-1">
      <summary className="flex min-h-11 items-center text-sm font-semibold">
        Watch with friends in a private room
      </summary>
      <div className="grid gap-3 pb-4 pt-1 sm:grid-cols-2">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim()) {
              onCreate(name.trim());
              setName("");
            }
          }}
        >
          <label htmlFor="room-name" className="mb-1 block text-[13px] text-muted">
            New room
          </label>
          <input
            id="room-name"
            className="field"
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={40}
            placeholder="Room name"
          />
          <button className="btn btn-quiet mt-2 w-full" disabled={!name.trim()}>
            Create room
          </button>
        </form>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (code.length === 6) {
              onJoin(code);
              setCode("");
            }
          }}
        >
          <label htmlFor="room-code" className="mb-1 block text-[13px] text-muted">
            Have a code?
          </label>
          <input
            id="room-code"
            className="field num uppercase"
            value={code}
            onChange={(e) => setCode(e.target.value.replace(/[^a-z0-9]/gi, "").toUpperCase())}
            maxLength={6}
            placeholder="6 characters"
            autoComplete="off"
          />
          <button className="btn btn-quiet mt-2 w-full" disabled={code.length !== 6}>
            Join room
          </button>
        </form>
      </div>
    </details>
  );
}

function Chat({ live, room }: { live: LiveMatch; room: string | null }) {
  const { session, withSession } = useSession();
  const [items, setItems] = useState<ChatMessage[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const id = live.match?.id,
    token = session?.token;
  const add = (m: ChatMessage) => setItems((x) => (x?.some((y) => y.id === m.id) ? x : [...(x ?? []), m].slice(-150)));

  const begin = useNewest();
  const removed = useRef(new Set<number>());

  const load = useCallback(async () => {
    if (!id) return;
    const newest = begin();
    setFailed(false);
    try {
      const { messages } = await api<{ messages: ChatMessage[] }>(
        `/api/matches/${id}/chat${room ? `?room=${room}` : ""}`,
        { token },
      );
      // Messages may have come and gone while this list was on its way.
      if (newest())
        setItems((x) =>
          [...messages, ...(x ?? []).filter((m) => !messages.some((y) => y.id === m.id))].filter(
            (m) => !removed.current.has(m.id),
          ),
        );
    } catch {
      if (newest()) setFailed(true);
    }
  }, [id, room, token, begin]);
  useEffect(() => {
    setItems(null);
    setError(null);
    void load();
  }, [load, live.status === "live"]); // eslint-disable-line -- also refetch after a reconnect
  useEffect(() => {
    const m = live.chat.incoming;
    if (m && m.room === room) add(m);
  }, [live.chat.incoming, room]);
  useEffect(() => {
    const gone = live.chat.removed;
    if (gone) removed.current.add(gone);
    if (gone) setItems((x) => x?.filter((m) => m.id !== gone) ?? x);
  }, [live.chat.removed]);
  // Between the messages, the moments they are about. They come from the balls this page has anyway.
  const moments = useMemo(
    () => live.balls.filter((b) => b.isWicket || b.isSix || b.inningsEnd).slice(-8),
    [live.balls],
  );
  const feed = useMemo(
    () =>
      [...(items ?? []).map((m) => ({ at: m.at, m, b: null })), ...moments.map((b) => ({ at: b.at, m: null, b }))].sort(
        (x, y) => x.at - y.at,
      ),
    [items, moments],
  );
  useEffect(() => {
    if (stick.current) list.current?.scrollTo({ top: list.current.scrollHeight });
  }, [feed]);

  const send = (e: FormEvent) => {
    e.preventDefault();
    const body = text.trim();
    if (!body || busy) return;
    withSession(async (s) => {
      setBusy(true);
      setError(null);
      try {
        const r = await api<{ message: ChatMessage }>(`/api/matches/${id}/chat`, {
          token: s.token,
          body: { text: body, room },
        });
        stick.current = true;
        add(r.message);
        setText("");
      } catch (err) {
        setError(message(err));
      } finally {
        setBusy(false);
      }
    });
  };

  return (
    <>
      <div
        ref={list}
        onScroll={(e) => {
          const el = e.currentTarget;
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
        }}
        className={`scroll h-80 px-4 py-3 ${room ? "" : "mt-3 border-t border-line"}`}
        role="log"
        aria-label="Messages"
        tabIndex={0}
      >
        {failed ? (
          <p className="pt-24 text-center text-sm text-muted">
            Chat didn't load.{" "}
            <button className="font-semibold text-ink underline" onClick={() => void load()}>
              Try again
            </button>
          </p>
        ) : !items ? (
          <div className="space-y-3">
            {[40, 60, 50].map((w) => (
              <Skeleton key={w} className="h-9" />
            ))}
          </div>
        ) : (
          <>
            <ul className="space-y-2.5">
              {feed.map(({ m, b }) =>
                b ? (
                  <Moment key={`ball ${b.seq}`} b={b} />
                ) : (
                  <li key={m.id} className="group flex gap-2 text-sm leading-snug">
                    <p className="min-w-0 flex-1 break-words">
                      <b className={m.userId === session?.user.id ? "text-sky" : "text-muted"}>{m.name}</b>{" "}
                      <span className="ml-1">{m.text}</span>
                    </p>
                    {session?.user.role === "admin" && (
                      <button
                        aria-label={`Remove message from ${m.name}`}
                        className="text-muted hover:text-coral"
                        onClick={() =>
                          void api(`/api/matches/${id}/chat/${m.id}`, { method: "DELETE", token }).catch(() => null)
                        }
                      >
                        <Trash2 className="size-4" />
                      </button>
                    )}
                  </li>
                ),
              )}
            </ul>
            {items.length === 0 && (
              <p className={`text-center text-sm text-muted ${moments.length ? "pb-2 pt-6" : "pt-24"}`}>
                {room
                  ? "Just you so far. Share the code above to bring people in."
                  : moments.length
                    ? "Nobody has said a word yet. What did you make of that?"
                    : "Quiet in here. Say something about that last ball."}
              </p>
            )}
          </>
        )}
      </div>
      <form onSubmit={send} className="border-t border-line p-3">
        <div className="flex gap-2">
          <label htmlFor="chat-input" className="sr-only">
            Message
          </label>
          <input
            id="chat-input"
            className="field"
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              setError(null);
            }}
            maxLength={300}
            placeholder={room ? "Message the room" : "Message everyone"}
            autoComplete="off"
            enterKeyHint="send"
          />
          <button className="btn btn-main w-11 shrink-0 !px-0" disabled={busy || !text.trim()} aria-label="Send">
            <SendHorizontal className="size-5" />
          </button>
        </div>
        {error ? (
          <p role="alert" className="mt-2 text-sm text-coral">
            {error}
          </p>
        ) : (
          <p className="mt-2 text-xs text-muted">
            An AI checks every message{room && ", also in here"}.{" "}
            <a href="/privacy#ai" className="underline underline-offset-2 hover:text-ink">
              Keep private things out
            </a>
          </p>
        )}
      </form>
    </>
  );
}

/** Hidden from screen readers, which hear it from the match itself. */
function Moment({ b }: { b: Ball }) {
  const said = b.inningsEnd
    ? `${b.battingTeam} ${b.score.runs}/${b.score.wickets}. ${b.result?.text ?? "Innings over"}`
    : b.isWicket
      ? `${surname(b.wicket!.player)} ${b.wicket!.how}, ${b.wicket!.runs} (${b.wicket!.balls})`
      : `Six by ${surname(b.batter)} off ${surname(b.bowler)}`;
  return (
    <li aria-hidden className="flex items-center gap-2.5 text-[13px] text-muted">
      <BallBubble symbol={b.symbol} small />
      <span className="min-w-0 flex-1 truncate">{said}</span>
      <span className="num text-xs">{b.label}</span>
    </li>
  );
}
