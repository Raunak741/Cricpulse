"use client";
import { X } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, message } from "@/lib/api";
import { useSession } from "@/hooks/useSession";
import type { Session } from "@/types";
import { Segmented } from "./ui";

type Mode = "guest" | "signup" | "login";

export function AuthDialog() {
  const { dialogOpen, closeDialog, signIn } = useSession();
  const ref = useRef<HTMLDialogElement>(null);
  const [mode, setMode] = useState<Mode>("guest");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { const d = ref.current; if (dialogOpen && !d?.open) d?.showModal(); if (!dialogOpen && d?.open) d.close(); }, [dialogOpen]);

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.currentTarget));
    setBusy(true); setError(null);
    try { signIn(await api<Session>(`/api/auth/${mode}`, { body })); } catch (err) { setError(message(err)); } finally { setBusy(false); }
  };
  const label = "mb-1 mt-3 block text-sm font-medium";
  const action = { guest: "Start playing", signup: "Create account", login: "Log in" }[mode];
  return (
    <dialog ref={ref} onClose={closeDialog} onClick={(e) => { if (e.target === ref.current) closeDialog(); }} aria-labelledby="auth-title" className="w-[min(26rem,calc(100vw-2rem))] rounded-2xl border border-line bg-card p-0">
      <div className="p-5">
        <div className="flex items-start justify-between gap-3">
          <h2 id="auth-title" className="text-xl font-bold tracking-tight">Join the match</h2>
          <button onClick={closeDialog} aria-label="Close" className="-mr-2 -mt-2 flex size-11 items-center justify-center text-muted hover:text-ink"><X className="size-5" /></button>
        </div>
        <p className="mb-4 text-sm text-muted">You need a name to predict and chat. Watching is always open.</p>
        <Segmented label="How to join" value={mode} onChange={(m) => { setMode(m); setError(null); }} options={[{ id: "guest", label: "Just a name" }, { id: "signup", label: "Sign up" }, { id: "login", label: "Log in" }]} />
        <form onSubmit={submit} key={mode}>
          {mode !== "login" && <><label className={label} htmlFor="a-name">Display name</label><input id="a-name" name="name" className="field" required maxLength={40} autoComplete="nickname" autoFocus /></>}
          {mode !== "guest" && <><label className={label} htmlFor="a-email">Email</label><input id="a-email" name="email" type="email" className="field" required autoComplete="email" autoFocus={mode === "login"} />
            <label className={label} htmlFor="a-pass">Password</label><input id="a-pass" name="password" type="password" className="field" required minLength={mode === "signup" ? 6 : 1} maxLength={128} autoComplete={mode === "signup" ? "new-password" : "current-password"} /></>}
          {mode === "guest" && <p className="mt-2 text-[13px] text-muted">Your points stay on this device. Sign up to keep them anywhere.</p>}
          {error && <p role="alert" className="mt-3 text-sm text-coral">{error}</p>}
          <button className="btn btn-main mt-4 w-full" disabled={busy}>{busy ? "One moment" : action}</button>
        </form>
      </div>
    </dialog>
  );
}
