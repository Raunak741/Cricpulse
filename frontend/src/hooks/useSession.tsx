"use client";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError } from "@/lib/api";
import type { Session } from "@/types";

const KEY = "cricpulse:session";

interface SessionApi {
  session: Session | null;
  dialogOpen: boolean;
  /** Runs `action` with a session, asking the fan to join first if they have not. */
  withSession: (action: (s: Session) => void | Promise<void>) => void;
  openDialog: () => void;
  closeDialog: () => void;
  signIn: (s: Session) => void;
  signOut: () => void;
}
const Ctx = createContext<SessionApi | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [dialogOpen, setOpen] = useState(false);
  const waiting = useRef<((s: Session) => void | Promise<void>) | null>(null);

  const save = useCallback((s: Session | null) => {
    setSession(s);
    try {
      if (s) localStorage.setItem(KEY, JSON.stringify(s)); else localStorage.removeItem(KEY);
    } catch { /* private mode: the session lasts as long as the tab */ }
  }, []);

  useEffect(() => {
    let s: Session | null = null;
    try { s = JSON.parse(localStorage.getItem(KEY) ?? "null"); } catch { /* ignore */ }
    if (!s) return;
    setSession(s);
    api<{ user: Session["user"] }>("/api/auth/me", { token: s.token })
      .then(({ user }) => save({ ...s, user }))
      .catch((e) => { if (e instanceof ApiError && e.status === 401) save(null); });
  }, [save]);

  const value: SessionApi = {
    session, dialogOpen,
    withSession: (action) => { if (session) void action(session); else { waiting.current = action; setOpen(true); } },
    openDialog: () => { waiting.current = null; setOpen(true); },
    closeDialog: () => { waiting.current = null; setOpen(false); },
    signIn: (s) => { save(s); setOpen(false); const next = waiting.current; waiting.current = null; if (next) void next(s); },
    signOut: () => save(null),
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useSession(): SessionApi {
  const v = useContext(Ctx);
  if (!v) throw new Error("useSession needs SessionProvider");
  return v;
}
