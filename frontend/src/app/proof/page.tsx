import type { Metadata } from "next";
import { Proof } from "@/components/Proof";

export const metadata: Metadata = {
  title: "Put it to the test: CricPulse",
  description: "Cut the connection, send in fifty fans, try to cheat, and read what the AI was not allowed to say.",
};

export default function Page() {
  return (
    <main className="mx-auto max-w-3xl space-y-4 px-4 pb-20 pt-8 sm:px-5">
      <a href="/" className="text-sm font-semibold underline underline-offset-2">
        Back to the match
      </a>
      <h1 className="pt-3 text-3xl font-extrabold tracking-tight">Put it to the test</h1>
      <p className="pb-3 text-lg leading-relaxed text-muted">
        This site makes a few promises that nobody can see from the outside. Here you can check them yourself. Every
        button talks to the server that runs the live match right now, and nothing on this page is prepared.
      </p>
      <Proof />
    </main>
  );
}
