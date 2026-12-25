"use client";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api, SIGNED_OUT } from "@/lib/api";
import type { Session } from "@/types";
import { useToast } from "./useToast";

const KEY = "cricpulse:session";

export type JoinMode = "guest" | "signup" | "login" | "recover";

interface SessionApi {
  session: Session | null;
  /** How the fan is asked to join, or null while nobody is asked. */
  dialog: JoinMode | null;
  /** Runs `action` with a session, asking the fan to join first if they have not. */
  withSession: (action: (s: Session) => void | Promise<void>) => void;
  openDialog: (mode?: JoinMode) => void;
  closeDialog: () => void;
  signIn: (s: Session) => void;
  signOut: () => void;
}
const Ctx = createContext<SessionApi | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [dialog, setDialog] = useState<JoinMode | null>(null);
  const waiting = useRef<((s: Session) => void | Promise<void>) | null>(null);
  const current = useRef(session);
  current.current = session;

  const save = useCallback((s: Session | null) => {
    setSession(s);
    try {
      if (s) localStorage.setItem(KEY, JSON.stringify(s));
      else localStorage.removeItem(KEY);
    } catch {
      /* private mode: the session lasts as long as the tab */
    }
  }, []);

  useEffect(() => {
    let s: Session | null = null;
    try {
      s = JSON.parse(localStorage.getItem(KEY) ?? "null") as Session | null;
    } catch {
      /* ignore */
    }
    if (!s) return;
    setSession(s);
    api<{ user: Session["user"] }>("/api/auth/me", { token: s.token })
      .then(({ user }) => {
        if (current.current?.token === s.token) save({ ...s, user });
      }) // unless the fan has logged out by now
      .catch(() => null); // a refused sign-in is handled below, no network is fine
  }, [save]);

  // A sign-in can end while the page is open (a week is up, or the account is gone). Say so and ask again.
  const toast = useToast();
  useEffect(() => {
    const ended = (e: Event) => {
      if (!current.current || (e as CustomEvent<string>).detail !== current.current.token) return;
      current.current = null; // several requests may fail at once: say it once
      save(null);
      toast("Your sign-in has ended. Join again to keep playing", "bad");
    };
    window.addEventListener(SIGNED_OUT, ended);
    return () => window.removeEventListener(SIGNED_OUT, ended);
  }, [save, toast]);

  const value: SessionApi = {
    session,
    dialog,
    withSession: (action) => {
      if (session) void action(session);
      else {
        waiting.current = action;
        setDialog("guest");
      }
    },
    openDialog: (mode = "guest") => {
      waiting.current = null;
      setDialog(mode);
    },
    closeDialog: () => {
      waiting.current = null;
      setDialog(null);
    },
    signIn: (s) => {
      save(s);
      setDialog(null);
      const next = waiting.current;
      waiting.current = null;
      if (next) void next(s);
    },
    signOut: () => save(null),
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useSession(): SessionApi {
  const v = useContext(Ctx);
  if (!v) throw new Error("useSession needs SessionProvider");
  return v;
}
