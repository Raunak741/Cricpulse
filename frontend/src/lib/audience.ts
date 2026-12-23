/**
 * Is somebody really looking at this page? The server has a few quick AI calls a day for whoever is, and a tab that was
 * left open would use them all. So a page in the background is no audience, and neither is one on which nothing has
 * moved for ten minutes. Nothing else changes for them: every ball still arrives.
 */
export const IDLE_MS = 10 * 60_000;
const SIGNS = ["pointerdown", "pointermove", "keydown", "wheel", "touchstart", "scroll"] as const;

export function audience(tell: (looking: boolean) => void, idle = IDLE_MS): () => void {
  let moved = Date.now(),
    said: boolean | null = null;
  const check = () => {
    const looking = document.visibilityState === "visible" && Date.now() - moved < idle;
    if (looking !== said) tell((said = looking));
  };
  const sign = () => {
    moved = Date.now();
    if (!said) check();
  };
  check();
  const timer = setInterval(check, Math.min(idle, 60_000));
  document.addEventListener("visibilitychange", check);
  for (const s of SIGNS) window.addEventListener(s, sign, { passive: true });
  return () => {
    clearInterval(timer);
    document.removeEventListener("visibilitychange", check);
    for (const s of SIGNS) window.removeEventListener(s, sign);
  };
}
