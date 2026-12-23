"use client";
import { X } from "lucide-react";
import { useEffect, useId, useRef, type KeyboardEvent, type ReactNode } from "react";

/** One delivery. Colour is backed up by the letter or number inside it. */
export function BallBubble({
  symbol,
  fresh = false,
  small = false,
}: {
  symbol: string;
  fresh?: boolean;
  small?: boolean;
}) {
  const tone =
    symbol === "W"
      ? "bg-coral text-night font-bold"
      : symbol.startsWith("6")
        ? "bg-violet text-night font-bold"
        : (symbol.startsWith("4") && !/b$/.test(symbol)) || symbol === "4nb"
          ? "bg-sage text-night font-bold"
          : symbol === "0"
            ? "bg-raised text-muted"
            : /[a-z]/.test(symbol)
              ? "border border-dashed border-muted/60 text-muted"
              : "bg-raised text-ink";
  const label = symbol === "0" ? "dot ball" : symbol === "W" ? "wicket" : symbol;
  return (
    <span
      role="img"
      aria-label={label}
      className={`num inline-flex shrink-0 items-center justify-center rounded-full ${small ? "h-6 min-w-6 px-1 text-[11px]" : "h-9 min-w-9 px-1.5 text-sm"} ${tone} ${fresh ? "arrive" : ""}`}
    >
      {symbol === "0" ? "•" : symbol}
    </span>
  );
}

export function Tabs<T extends string>({
  label,
  tabs,
  value,
  onChange,
  children,
}: {
  label: string;
  tabs: { id: T; label: string }[];
  value: T;
  onChange: (id: T) => void;
  children: ReactNode;
}) {
  const base = useId();
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const move = (e: KeyboardEvent) => {
    const i = tabs.findIndex((t) => t.id === value);
    const to =
      e.key === "ArrowRight"
        ? i + 1
        : e.key === "ArrowLeft"
          ? i - 1
          : e.key === "Home"
            ? 0
            : e.key === "End"
              ? tabs.length - 1
              : null;
    if (to === null) return;
    e.preventDefault();
    const next = tabs[(to + tabs.length) % tabs.length]!;
    onChange(next.id);
    refs.current[next.id]?.focus();
  };
  return (
    <>
      <div role="tablist" aria-label={label} onKeyDown={move} className="flex gap-1 border-b border-line px-3 pt-2">
        {tabs.map((t) => (
          <button
            key={t.id}
            ref={(el) => {
              refs.current[t.id] = el;
            }}
            role="tab"
            id={`${base}-${t.id}`}
            aria-selected={t.id === value}
            aria-controls={`${base}-panel`}
            tabIndex={t.id === value ? 0 : -1}
            onClick={() => onChange(t.id)}
            className={`-mb-px min-h-11 border-b-2 px-3 text-sm font-semibold ${t.id === value ? "border-ink text-ink" : "border-transparent text-muted hover:text-ink"}`}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`${base}-panel`} aria-labelledby={`${base}-${value}`}>
        {children}
      </div>
    </>
  );
}

export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { id: T; label: string }[];
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex rounded-lg bg-night p-0.5">
      {options.map((o) => (
        <button
          key={o.id}
          aria-pressed={o.id === value}
          onClick={() => onChange(o.id)}
          className={`min-h-9 rounded-md px-3 text-[13px] font-semibold ${o.id === value ? "bg-raised text-ink" : "text-muted hover:text-ink"}`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Modal({
  open,
  onClose,
  title,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null),
    id = useId();
  useEffect(() => {
    const d = ref.current;
    if (open && !d?.open) d?.showModal();
    if (!open && d?.open) d.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(e) => {
        if (e.target === ref.current) onClose();
      }}
      aria-labelledby={id}
      className="w-[min(26rem,calc(100vw-2rem))] rounded-2xl border border-line bg-card p-0"
    >
      <div className="p-5">
        <div className="flex items-start justify-between gap-3">
          <h2 id={id} className="mb-1 text-xl font-bold tracking-tight">
            {title}
          </h2>
          <button
            onClick={onClose}
            aria-label="Close"
            className="-mr-2 -mt-2 flex size-11 items-center justify-center text-muted hover:text-ink"
          >
            <X className="size-5" />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}

export const Skeleton = ({ className = "" }: { className?: string }) => (
  <div aria-hidden className={`animate-pulse rounded-md bg-raised ${className}`} />
);

export const surname = (name: string) => name.split(" ").at(-1) ?? name;
export const plural = (n: number, word: string, many = `${word}s`) => `${n} ${n === 1 ? word : many}`;
