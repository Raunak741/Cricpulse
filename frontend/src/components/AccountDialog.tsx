"use client";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { api, message } from "@/lib/api";
import { useSession } from "@/hooks/useSession";
import { useToast } from "@/hooks/useToast";
import type { Session } from "@/types";
import { Modal } from "./ui";

type View = "home" | "password" | "code" | "leave";
const TITLE: Record<View, string> = {
  home: "Your account",
  password: "Change password",
  code: "Recovery code",
  leave: "Delete account",
};

/** Everything a fan can do with an account. A guest's is only as good as this browser's memory, and says so. */
export function AccountDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { session, signIn, signOut, openDialog } = useSession();
  const toast = useToast();
  const [view, setView] = useState<View>("home");
  const [code, setCode] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const show = (v: View) => {
    setView(v);
    setError(null);
    setCode(null);
  };
  useEffect(() => {
    if (!open) show("home");
  }, [open]);
  if (!session) return null;
  const { user, token } = session;

  const call = async <T,>(path: string, body: unknown, then: (r: T) => void) => {
    setBusy(true);
    setError(null);
    try {
      then(await api<T>(`/api/auth/${path}`, { body, token }));
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };
  const fields = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    return Object.fromEntries(new FormData(e.currentTarget));
  };
  const leave = () => {
    signOut();
    onClose();
  };
  const password = (id: string, label: string, name: string, fresh = false) => (
    <>
      <label className="mb-1 mt-3 block text-sm font-medium" htmlFor={id}>
        {label}
      </label>
      <input
        id={id}
        name={name}
        type="password"
        className="field"
        required
        minLength={fresh ? 6 : 1}
        maxLength={128}
        autoComplete={fresh ? "new-password" : "current-password"}
      />
    </>
  );
  const problem = error && (
    <p role="alert" className="mt-3 text-sm text-coral">
      {error}
    </p>
  );
  const buttons = (action: string, danger = false): ReactNode => (
    <>
      {problem}
      <div className="mt-4 grid grid-cols-2 gap-2">
        <button type="button" className="btn btn-quiet" onClick={() => show("home")}>
          Back
        </button>
        <button
          className={`btn ${danger ? "border border-coral text-coral hover:bg-coral/10" : "btn-main"}`}
          disabled={busy}
        >
          {busy ? "One moment" : action}
        </button>
      </div>
    </>
  );

  return (
    <Modal open={open} onClose={onClose} title={TITLE[view]}>
      {view === "home" && (
        <>
          <p className="text-sm text-muted">
            <b className="font-semibold text-ink">{user.name}</b>, {user.guest ? "a guest on this device" : user.email}
          </p>
          <div className="mt-4 grid gap-2">
            {user.guest && (
              <>
                <button
                  className="btn btn-main"
                  onClick={() => {
                    onClose();
                    openDialog("signup");
                  }}
                >
                  Sign up and keep your points
                </button>
                <p className="mb-1 text-[13px] text-muted">
                  A guest's points live in this browser. After logging out, or in a week, nobody can get back to them.
                </p>
              </>
            )}
            {user.role === "fan" && !user.guest && (
              <>
                <button className="btn btn-quiet" onClick={() => show("password")}>
                  Change password
                </button>
                <button className="btn btn-quiet" onClick={() => show("code")}>
                  Make a recovery code
                </button>
                <button
                  className="btn btn-quiet"
                  disabled={busy}
                  onClick={() =>
                    void call<Session>("sign-out-everywhere", {}, (s) => {
                      signIn(s);
                      onClose();
                      toast("Every other device is signed out", "good");
                    })
                  }
                >
                  Sign out on all other devices
                </button>
              </>
            )}
            <button className="btn btn-quiet" onClick={leave}>
              Log out
            </button>
            {user.role === "fan" && (
              <button className="btn text-coral hover:underline" onClick={() => show("leave")}>
                Delete account
              </button>
            )}
          </div>
          {problem}
          <p className="mt-3 text-[13px] text-muted">
            <a className="font-semibold text-ink underline underline-offset-2" href="/privacy">
              What we keep and who sees it
            </a>
          </p>
        </>
      )}
      {view === "password" && (
        <form
          onSubmit={(e) =>
            void call<Session>("password", fields(e), (s) => {
              signIn(s);
              onClose();
              toast("Password changed. Other devices are signed out", "good");
            })
          }
        >
          <p className="text-sm text-muted">This also signs you out on every other device.</p>
          {password("p-now", "Current password", "password")}
          {password("p-new", "New password", "newPassword", true)}
          {buttons("Change it")}
        </form>
      )}
      {view === "code" &&
        (code ? (
          <>
            <p className="text-sm text-muted">
              Write it down. It is shown only now, works once, and replaces any code from before.
            </p>
            <p className="num my-4 select-all rounded-lg border border-line bg-night py-4 text-center text-lg tracking-wider text-amber">
              {code}
            </p>
            <button className="btn btn-main w-full" onClick={() => show("home")}>
              I have it
            </button>
          </>
        ) : (
          <form onSubmit={(e) => void call<{ code: string }>("recovery-code", fields(e), (r) => setCode(r.code))}>
            <p className="text-sm text-muted">
              This app sends no e-mail, so a forgotten password can only be replaced with a code that you make now and
              keep.
            </p>
            {password("c-now", "Your password", "password")}
            {buttons("Show the code")}
          </form>
        ))}
      {view === "leave" && (
        <form
          onSubmit={(e) =>
            void call("delete-account", fields(e), () => {
              leave();
              toast("Your account and everything in it is gone");
            })
          }
        >
          <p className="text-sm text-muted">
            Your points, predictions, messages and rooms are deleted at once, and cannot be brought back. A room with
            other people in it goes on without you.
          </p>
          {!user.guest && password("d-now", "Your password", "password")}
          {buttons("Delete for good", true)}
        </form>
      )}
    </Modal>
  );
}
