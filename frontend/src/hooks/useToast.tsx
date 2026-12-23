"use client";
import { createContext, useCallback, useContext, useState, type ReactNode } from "react";

type Tone = "good" | "bad" | "plain";
const Ctx = createContext<(text: string, tone?: Tone) => void>(() => {});
export const useToast = () => useContext(Ctx);
let id = 0;

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<{ id: number; text: string; tone: Tone }[]>([]);
  const push = useCallback((text: string, tone: Tone = "plain") => {
    const n = ++id;
    setItems((x) => [...x.slice(-2), { id: n, text, tone }]);
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== n)), 5000);
  }, []);
  return (
    <Ctx.Provider value={push}>
      {children}
      <div
        role="status"
        aria-live="polite"
        className="pointer-events-none fixed inset-x-4 bottom-24 z-50 flex flex-col items-center gap-2 lg:bottom-6"
      >
        {items.map((t) => (
          <p
            key={t.id}
            className="toast max-w-md rounded-lg border border-line bg-raised px-4 py-3 text-sm shadow-lg shadow-black/40"
          >
            <span
              aria-hidden
              className={`mr-2.5 inline-block size-2 rounded-full ${t.tone === "good" ? "bg-sage" : t.tone === "bad" ? "bg-coral" : "bg-sky"}`}
            />
            {t.text}
          </p>
        ))}
      </div>
    </Ctx.Provider>
  );
}
