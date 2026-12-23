"use client";
import { ArrowUp, Mic, Sparkles, Volume2, VolumeX } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, message } from "@/lib/api";
import { useSession } from "@/hooks/useSession";
import type { Answer } from "@/types";

const CHIPS = [
  "Who is the top scorer?",
  "Why did win probability shift recently?",
  "What is the par score / required rate equation?",
  "Analyze the current batter vs bowler matchup",
];
interface Turn {
  id: number;
  q: string;
  a?: Answer;
  error?: string;
}

interface Recognition {
  lang: string;
  interimResults: boolean;
  onresult: (e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void;
  onend: () => void;
  onerror: (e: { error: string }) => void;
  start: () => void;
  stop: () => void;
}

export function AskMatchAI({ matchId }: { matchId: string }) {
  const { session } = useSession();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [listening, setListening] = useState(false);
  const [canListen, setCanListen] = useState(false);
  const [aloud, setAloud] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const mic = useRef<Recognition | null>(null);
  const list = useRef<HTMLDivElement>(null);
  const next = useRef(1);

  useEffect(() => {
    setCanListen("SpeechRecognition" in window || "webkitSpeechRecognition" in window);
    return () => {
      mic.current?.stop();
      window.speechSynthesis?.cancel();
    };
  }, []);
  useEffect(() => {
    setTurns([]);
  }, [matchId]);
  useEffect(() => {
    list.current?.scrollTo({ top: list.current.scrollHeight });
  }, [turns]);

  const speak = (text: string) => {
    if (!window.speechSynthesis) return;
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text.replace(/(\d+)\/(\d+)/g, "$1 for $2"));
    u.lang = "en-IN";
    window.speechSynthesis.speak(u);
  };

  const ask = async (question: string, spoken = false) => {
    const text = question.trim();
    if (!text || busy) return;
    const id = next.current++;
    setTurns((t) => [...t.slice(-19), { id, q: text }]);
    setQ("");
    setBusy(true);
    setNote(null);
    try {
      const a = await api<Answer>(`/api/matches/${matchId}/ask`, { body: { question: text }, token: session?.token });
      setTurns((t) => t.map((x) => (x.id === id ? { ...x, a } : x)));
      if (spoken || aloud) speak(a.answer);
    } catch (e) {
      setTurns((t) => t.map((x) => (x.id === id ? { ...x, error: message(e) } : x)));
    } finally {
      setBusy(false);
    }
  };

  const listen = () => {
    if (listening) return mic.current?.stop();
    const w = window as unknown as Record<string, new () => Recognition>;
    const r = new (w.SpeechRecognition ?? w.webkitSpeechRecognition)!();
    mic.current = r;
    r.lang = "en-IN";
    r.interimResults = false;
    let heard = "",
      failed = false;
    r.onresult = (e) => {
      heard = e.results[0]?.[0]?.transcript?.trim() ?? "";
      if (heard) void ask(heard, true);
    };
    r.onerror = (e) => {
      failed = true;
      setNote(
        e.error === "not-allowed" || e.error === "service-not-allowed"
          ? "Allow the microphone in your browser to ask by voice"
          : e.error === "network"
            ? "Voice needs a connection. Type your question instead"
            : "Didn't catch that. Try again",
      );
    };
    r.onend = () => {
      setListening(false);
      if (!heard && !failed && mic.current === r) setNote("Didn't catch that. Try again");
    };
    setNote(null);
    setListening(true);
    try {
      r.start();
    } catch {
      setListening(false);
    }
  };

  return (
    <section aria-labelledby="ask-title" className="panel flex flex-col p-4 lg:p-5">
      <div className="flex items-center justify-between gap-3">
        <h2 id="ask-title" className="panel-title flex items-center gap-2">
          <Sparkles aria-hidden className="size-4 text-indigo" />
          Ask the match
        </h2>
        <button
          onClick={() => {
            setAloud((v) => !v);
            window.speechSynthesis?.cancel();
          }}
          aria-pressed={aloud}
          className="flex size-11 items-center justify-center rounded-lg text-muted hover:text-ink"
          aria-label="Read answers aloud"
        >
          {aloud ? <Volume2 className="size-5 text-indigo" /> : <VolumeX className="size-5" />}
        </button>
      </div>
      <p className="text-sm text-muted">
        Answers come only from this match's ball data. If it isn't there, you'll be told.
      </p>
      {turns.length > 0 && (
        <div ref={list} aria-live="polite" className="scroll mt-3 max-h-80 space-y-4 pr-1">
          {turns.map((t) => (
            <div key={t.id}>
              <p className="ml-auto w-fit max-w-[88%] rounded-xl rounded-br-sm bg-raised px-3 py-2 text-sm">{t.q}</p>
              {t.error ? (
                <p role="alert" className="mt-2 text-sm text-coral">
                  {t.error}
                </p>
              ) : !t.a ? (
                <p className="mt-2 text-sm text-muted">Checking the scorecard</p>
              ) : (
                <div className="mt-2 border-l-2 border-indigo pl-3">
                  <p className={`leading-relaxed ${t.a.answered ? "" : "text-muted"}`}>{t.a.answer}</p>
                  {t.a.answered && t.a.asOf.over && (
                    <p className="num mt-1 text-xs text-muted">as of {t.a.asOf.over} overs</p>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        {CHIPS.map((c) => (
          <button
            key={c}
            disabled={busy}
            onClick={() => void ask(c)}
            className="min-h-10 rounded-full border border-line px-3.5 text-left text-[13px] font-medium leading-tight hover:border-indigo disabled:opacity-60"
          >
            {c}
          </button>
        ))}
      </div>
      <form
        className="mt-3 flex gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          void ask(q);
        }}
      >
        <label className="sr-only" htmlFor="ask-input">
          Your question
        </label>
        <input
          id="ask-input"
          className="field"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          maxLength={300}
          placeholder={listening ? "Listening" : "Ask your own"}
          autoComplete="off"
          enterKeyHint="send"
        />
        {canListen && (
          <button
            type="button"
            onClick={listen}
            aria-pressed={listening}
            aria-label={listening ? "Stop listening" : "Ask by voice"}
            className={`btn btn-quiet w-11 shrink-0 !px-0 ${listening ? "!border-coral text-coral" : ""}`}
          >
            <Mic className="size-5" />
          </button>
        )}
        <button className="btn btn-main w-11 shrink-0 !px-0" disabled={busy || !q.trim()} aria-label="Ask">
          <ArrowUp className="size-5" />
        </button>
      </form>
      {note && (
        <p role="alert" className="mt-2 text-sm text-coral">
          {note}
        </p>
      )}
    </section>
  );
}
