"use client";
import { X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { LiveMatch } from "@/hooks/useMatch";
import { recap, type Recap } from "@/lib/recap";
import type { Ball } from "@/types";
import { BallBubble, surname } from "./ui";

const STAYS_MS = 60_000;

/** For a fan who comes back to the tab, or whose network does: what happened in the meantime. */
export function WhileAway({ live }: { live: LiveMatch }) {
  const { last, balls, match, status } = live;
  const [visible, setVisible] = useState(true);
  const [told, setTold] = useState<Recap | null>(null);
  const seen = useRef<Ball | undefined>(undefined);
  const here = visible && (status === "live" || status === "polling");

  useEffect(() => {
    const look = () => setVisible(document.visibilityState === "visible");
    look();
    document.addEventListener("visibilitychange", look);
    return () => document.removeEventListener("visibilitychange", look);
  }, []);

  // As long as the fan is here, every ball is seen. The first one after an absence is far ahead of the last one before it.
  useEffect(() => {
    if (!here || !last) return;
    const before = seen.current;
    seen.current = last;
    const missed = before && recap(before, balls, (code) => match?.teams[code]?.name ?? code, match?.previous);
    if (missed) setTold(missed);
  }, [here, last, balls, match]);

  useEffect(() => {
    if (!told || !visible) return;
    const t = setTimeout(() => setTold(null), STAYS_MS);
    return () => clearTimeout(t);
  }, [told, visible]);

  if (!told) return null;
  return (
    <section
      aria-label="While you were away"
      role="status"
      className="toast flex items-start gap-4 rounded-[14px] border border-sky/40 bg-sky/10 px-4 py-3"
    >
      <div className="min-w-0 flex-1">
        <h2 className="font-semibold">{told.title}</h2>
        {told.lines.map((l) => (
          <p key={l} className="text-sm text-ink/85">
            {l}
          </p>
        ))}
        {told.wickets.length > 0 && (
          <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1.5 text-[13px] text-muted">
            {told.wickets.map((b) => (
              <li key={b.seq} className="flex items-center gap-2">
                <BallBubble symbol="W" small />
                {surname(b.wicket!.player)} {b.wicket!.how}, {b.wicket!.runs} ({b.wicket!.balls})
              </li>
            ))}
          </ul>
        )}
      </div>
      <button
        onClick={() => setTold(null)}
        aria-label="Close"
        className="-mr-2 -mt-1 flex size-11 shrink-0 items-center justify-center text-muted hover:text-ink"
      >
        <X className="size-5" />
      </button>
    </section>
  );
}
