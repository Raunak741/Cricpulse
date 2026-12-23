import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "Privacy: CricPulse",
  description: "What CricPulse keeps, where your words go, and how to delete everything.",
};

const Part = ({ title, id, children }: { title: string; id?: string; children: ReactNode }) => (
  <section id={id} className="mt-9 scroll-mt-6 space-y-3">
    <h2 className="text-xl font-bold tracking-tight">{title}</h2>
    {children}
  </section>
);
const List = ({ children }: { children: ReactNode }) => (
  <ul className="list-disc space-y-2 pl-5 marker:text-muted">{children}</ul>
);
const Out = ({ href, children }: { href: string; children: ReactNode }) => (
  <a href={href} rel="noreferrer" className="font-semibold underline underline-offset-2">
    {children}
  </a>
);

export default function Privacy() {
  return (
    <main className="mx-auto max-w-2xl px-5 pb-20 pt-8 leading-relaxed text-ink/90">
      <a href="/" className="text-sm font-semibold underline underline-offset-2">
        Back to the match
      </a>
      <h1 className="mt-6 text-3xl font-extrabold tracking-tight">What we keep and who sees it</h1>
      <p className="mt-3 text-lg text-muted">
        CricPulse is a demo project. It shows no advertising, sets no cookies and follows nobody around. This page is
        about the little it does keep.
      </p>

      <Part title="Do not write anything private in chat or a question" id="ai">
        <p>
          An AI outside this app reads them. Every chat message, also in a private room, is checked for abuse before
          others see it, and a question to “Ask the match” is read to find the facts that answer it.
        </p>
        <List>
          <li>
            They go to <b>Google</b> (Gemini). If Google cannot be reached, they go to <b>Groq</b>, and if that fails
            too, to <b>OpenRouter</b>.
          </li>
          <li>Only the words are sent. Not your name, your e-mail address or where you are.</li>
          <li>
            This app uses free plans. On Google's, what is sent{" "}
            <Out href="https://ai.google.dev/gemini-api/terms">
              may be used to improve its products, and people may read it
            </Out>
            . <Out href="https://console.groq.com/docs/your-data">Groq</Out> says that it keeps nothing except to look
            into errors and abuse. With{" "}
            <Out href="https://openrouter.ai/docs/guides/privacy/provider-logging">OpenRouter</Out> it depends on the
            model it picks.
          </li>
          <li>
            If you ask by voice, your browser turns your speech into text. Chrome does that on Google's servers. This
            app never gets the sound.
          </li>
        </List>
      </Part>

      <Part title="What is kept, and for how long">
        <List>
          <li>
            <b>Your name, predictions and points,</b> until you delete your account. A guest's go eight days after
            joining, when the sign-in has run out.
          </li>
          <li>
            <b>Your e-mail address,</b> if you signed up, to log you in. Nothing is ever sent to it.
          </li>
          <li>
            <b>Your password,</b> only in a form that cannot be turned back into it (Argon2id).
          </li>
          <li>
            <b>Chat messages:</b> 6 hours in the public chat, 7 days in a private room. Then they are deleted.
          </li>
          <li>
            <b>The address for wicket alerts,</b> if you turned them on, until that match ends.
          </li>
          <li>
            <b>Your network address,</b> for at most an hour and only in memory, to stop people from guessing passwords
            or flooding the site.
          </li>
          <li>
            <b>In your own browser:</b> your sign-in, and the last match, so that the app opens without a network.
            Logging out removes the first.
          </li>
        </List>
        <p>
          The server and the database are at <Out href="https://render.com/privacy">Render</Out> in Singapore, behind
          Cloudflare. Like every host, they see your network address when you visit. Real scores are fetched by the
          server, with nothing about you.
        </p>
      </Part>

      <Part title="How to delete it">
        <p>
          Press your name at the top of the match page, then <b>Delete account</b>. Your account, points, predictions,
          messages and rooms are gone at once, also from the screens of others. Copies that an AI provider has kept are
          not in our hands.
        </p>
      </Part>

      <Part title="Who to ask">
        <p>
          Open an issue in the <Out href="https://github.com/Raunak741/Cricpulse/issues">project's repository</Out>. It
          is public, so leave out anything personal. The code that does all of the above is there as well.
        </p>
      </Part>
    </main>
  );
}
