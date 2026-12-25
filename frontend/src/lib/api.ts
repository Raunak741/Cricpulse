const BASE = process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") ?? "";

/** What the page asks for while its program is still loading (app/page.tsx), so that the score is there when it starts. */
export const FIRST = ["/api/matches/demo", "/api/matches/demo/balls?since=0", "/api/matches"].map(
  (path) => BASE + path,
);

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** Fired when the server no longer accepts a sign-in this browser still has. */
export const SIGNED_OUT = "cricpulse:signed-out";

export async function api<T>(
  path: string,
  init: { method?: string; body?: unknown; token?: string | null } = {},
): Promise<T> {
  let res: Response;
  try {
    res = await fetch(BASE + path, {
      method: init.method ?? (init.body === undefined ? "GET" : "POST"),
      headers: {
        ...(init.body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(init.token ? { Authorization: `Bearer ${init.token}` } : {}),
      },
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      signal: AbortSignal.timeout(15_000),
    });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection and try again");
  }
  const data: unknown = await res.json().catch(() => null);
  if (res.status === 401 && init.token) window.dispatchEvent(new CustomEvent(SIGNED_OUT, { detail: init.token }));
  if (!res.ok)
    throw new ApiError(
      res.status,
      (data as { error?: string } | null)?.error ?? "Something went wrong on the server. Try again",
    );
  return data as T;
}

export function socketUrl(matchId: string, since: number): string {
  // `next dev` does not forward WebSockets, so development talks to the API port directly.
  const base = BASE || (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : window.location.origin);
  return `${base.replace(/^http/, "ws")}/ws?matchId=${encodeURIComponent(matchId)}&since=${since}`;
}

export const message = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong. Try again");
