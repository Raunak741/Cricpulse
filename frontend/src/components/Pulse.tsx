"use client";
import { memo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { overs } from "@/lib/scorecard";
import type { Ball } from "@/types";

const W = 1000,
  UP = 58,
  DOWN = 22,
  H = UP + DOWN + 4,
  GAP = 24,
  INNINGS = 126;

/**
 * The match as a heartbeat: one tick per ball, taller for more runs, a drop below the line for a
 * wicket. Drag, hover or use the arrow keys to read any ball.
 */
export const Pulse = memo(function Pulse({ balls, teamName }: { balls: Ball[]; teamName: (code: string) => string }) {
  const [at, setAt] = useState<number | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const first = balls.filter((b) => b.innings === 1),
    second = balls.filter((b) => b.innings === 2);
  const slots = [Math.max(INNINGS, first.length), Math.max(INNINGS, second.length)] as const;
  const step = (W - GAP) / (slots[0] + slots[1]);
  const x = (b: Ball, i: number) => (b.innings === 1 ? i * step : slots[0] * step + GAP + (i - first.length) * step);
  const picked = at === null ? null : (balls[Math.min(at, balls.length - 1)] ?? null);
  const last = balls.at(-1);

  const locate = (e: PointerEvent) => {
    const r = box.current!.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    let best = 0,
      d = Infinity;
    balls.forEach((b, i) => {
      const n = Math.abs(x(b, i) + step / 2 - px);
      if (n < d) {
        d = n;
        best = i;
      }
    });
    setAt(best);
  };
  const onKey = (e: KeyboardEvent) => {
    const cur = at ?? balls.length - 1;
    const to = {
      ArrowLeft: cur - 1,
      ArrowRight: cur + 1,
      PageUp: cur - 6,
      PageDown: cur + 6,
      Home: 0,
      End: balls.length - 1,
    }[e.key];
    if (e.key === "Escape") setAt(null);
    if (to === undefined) return;
    e.preventDefault();
    setAt(Math.max(0, Math.min(balls.length - 1, to)));
  };
  if (!last) return null;
  const left = picked ? ((x(picked, balls.indexOf(picked)) + step / 2) / W) * 100 : 0;

  return (
    <div className="relative">
      <div
        ref={box}
        role="slider"
        tabIndex={0}
        aria-label="Every ball of the match"
        aria-valuemin={1}
        aria-valuemax={balls.length}
        aria-valuenow={(at ?? balls.length - 1) + 1}
        aria-valuetext={`${(picked ?? last).label}, ${(picked ?? last).text}`}
        onKeyDown={onKey}
        onPointerMove={locate}
        onPointerDown={locate}
        onPointerLeave={() => setAt(null)}
        onBlur={() => setAt(null)}
        className="cursor-crosshair touch-pan-y rounded-md"
      >
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="block h-16 w-full lg:h-20" aria-hidden>
          <line
            x1={0}
            x2={slots[0] * step}
            y1={UP + 1}
            y2={UP + 1}
            stroke="var(--color-line)"
            strokeWidth={1}
            vectorEffect="non-scaling-stroke"
          />
          <line
            x1={slots[0] * step + GAP}
            x2={W}
            y1={UP + 1}
            y2={UP + 1}
            stroke="var(--color-line)"
            strokeWidth={1}
            vectorEffect="non-scaling-stroke"
          />
          {balls.map((b, i) => {
            const h = b.isWicket ? DOWN : b.runs === 0 ? 3 : 8 + Math.min(b.runs, 7) * 8;
            const fill = b.isWicket
              ? "var(--color-coral)"
              : b.isSix
                ? "var(--color-violet)"
                : b.isFour
                  ? "var(--color-sage)"
                  : b.runs
                    ? "#5b6b85"
                    : "#3a475d";
            return (
              <rect
                key={b.seq}
                x={x(b, i)}
                width={Math.max(step - 1.2, 1.4)}
                y={b.isWicket ? UP + 3 : UP - h}
                height={h}
                fill={fill}
                opacity={picked && picked !== b ? 0.45 : 1}
                className={b === last ? "tick-new" : undefined}
                style={{ transformOrigin: b.isWicket ? "top" : "bottom" }}
              />
            );
          })}
        </svg>
      </div>
      <div className="mt-1.5 flex justify-between gap-4 text-xs text-muted">
        <span>{first[0] ? teamName(first[0].battingTeam) : ""}</span>
        <span>{second[0] ? teamName(second[0].battingTeam) : "Second innings to come"}</span>
      </div>
      {picked && (
        <div
          className="pointer-events-none absolute bottom-full z-20 mb-2 w-64 max-w-[80vw] rounded-lg border border-line bg-raised p-3 text-sm shadow-lg shadow-black/40"
          style={{ left: `${left}%`, transform: `translateX(${-left}%)` }}
        >
          <p className="num text-xs text-muted">
            {picked.label}
            <span className="ml-3">
              {picked.score.runs}/{picked.score.wickets} ({overs(picked.score.balls)})
            </span>
          </p>
          <p className="mt-1 leading-snug">{picked.text}</p>
        </div>
      )}
    </div>
  );
});
