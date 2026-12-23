"use client";
import { useEffect, useState, type FormEvent } from "react";
import { api, message } from "@/lib/api";
import { useSession, type JoinMode } from "@/hooks/useSession";
import type { Session } from "@/types";
import { Modal, Segmented } from "./ui";

const ACTION: Record<JoinMode, string> = {
  guest: "Start playing",
  signup: "Create account",
  login: "Log in",
  recover: "Set the new password",
};

export function AuthDialog() {
  const { session, dialog, closeDialog, signIn } = useSession();
  const [mode, setMode] = useState<JoinMode>("guest");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const show = (m: JoinMode) => {
    setMode(m);
    setError(null);
  };
  useEffect(() => {
    if (dialog) show(dialog);
  }, [dialog]);

  const guest = session?.user.guest ? session : null; // signs up to keep the points
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.currentTarget));
    setBusy(true);
    setError(null);
    try {
      signIn(await api<Session>(`/api/auth/${mode}`, { body, token: mode === "signup" ? guest?.token : null }));
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(false);
    }
  };
  const label = "mb-1 mt-3 block text-sm font-medium",
    link = "font-semibold text-ink underline underline-offset-2";
  const newPassword = mode === "signup" || mode === "recover";
  return (
    <Modal
      open={dialog !== null}
      onClose={closeDialog}
      title={guest ? "Keep your points" : mode === "recover" ? "Forgot your password?" : "Join the match"}
    >
      <p className="mb-4 text-sm text-muted">
        {guest
          ? "Your points, predictions and rooms move to the new account, and you can log in on any device."
          : mode === "recover"
            ? "This app sends no e-mail. A recovery code that you made under your name gets you back in, once."
            : "You need a name to predict and chat. Watching is always open."}
      </p>
      {!guest && mode !== "recover" && (
        <Segmented
          label="How to join"
          value={mode}
          onChange={show}
          options={[
            { id: "guest", label: "Just a name" },
            { id: "signup", label: "Sign up" },
            { id: "login", label: "Log in" },
          ]}
        />
      )}
      <form onSubmit={submit} key={mode}>
        {(mode === "guest" || mode === "signup") && (
          <>
            <label className={label} htmlFor="a-name">
              Display name
            </label>
            <input
              id="a-name"
              name="name"
              className="field"
              required
              maxLength={40}
              autoComplete="nickname"
              autoFocus
              defaultValue={guest?.user.name}
            />
          </>
        )}
        {mode !== "guest" && (
          <>
            <label className={label} htmlFor="a-email">
              Email
            </label>
            <input
              id="a-email"
              name="email"
              type="email"
              className="field"
              required
              autoComplete="email"
              autoFocus={mode !== "signup"}
            />
          </>
        )}
        {mode === "recover" && (
          <>
            <label className={label} htmlFor="a-code">
              Recovery code
            </label>
            <input
              id="a-code"
              name="code"
              className="field num uppercase"
              required
              maxLength={40}
              autoComplete="off"
              placeholder="XXXX-XXXX-XXXX-XXXX"
            />
          </>
        )}
        {mode !== "guest" && (
          <>
            <label className={label} htmlFor="a-pass">
              {mode === "recover" ? "New password" : "Password"}
            </label>
            <input
              id="a-pass"
              name={mode === "recover" ? "newPassword" : "password"}
              type="password"
              className="field"
              required
              minLength={newPassword ? 6 : 1}
              maxLength={128}
              autoComplete={newPassword ? "new-password" : "current-password"}
            />
          </>
        )}
        {mode === "guest" && (
          <p className="mt-2 text-[13px] text-muted">
            Your points stay on this device. You can sign up later and keep them.
          </p>
        )}
        {mode === "login" && (
          <p className="mt-2 text-[13px] text-muted">
            Forgot it?{" "}
            <button type="button" className={link} onClick={() => show("recover")}>
              Use a recovery code
            </button>
          </p>
        )}
        {error && (
          <p role="alert" className="mt-3 text-sm text-coral">
            {error}
          </p>
        )}
        <button className="btn btn-main mt-4 w-full" disabled={busy}>
          {busy ? "One moment" : ACTION[mode]}
        </button>
        {mode === "recover" && (
          <button type="button" className="btn btn-quiet mt-2 w-full" onClick={() => show("login")}>
            Back to log in
          </button>
        )}
      </form>
      <p className="mt-4 text-[13px] text-muted">
        Chat and questions are read by an AI.{" "}
        <a className={link} href="/privacy">
          What we keep and who sees it
        </a>
      </p>
    </Modal>
  );
}
