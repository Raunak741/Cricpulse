/** What a fan missed, in a few words. No React and no server: the balls are all here, because the feed never loses one. */
import type { Ball } from "../types/index.ts";
import { overs } from "./scorecard.ts";

export interface Recap {
  title: string;
  lines: string[];
  /** The wickets among the balls missed, newest last. */
  wickets: Ball[];
}

/** Two overs. Less than that is still on the screen. */
export const WORTH_TELLING = 12;

const count = (n: number, one: string, many = `${one}s`) => `${n === 0 ? "no" : n} ${n === 1 ? one : many}`;

/**
 * `before` is the last ball the fan saw, `balls` the match as it stands, and `previous` how the last one ended.
 * A new match may have begun in the meantime. Then the balls of the old one are gone, but not its result.
 * Whoever switches to the other match has missed nothing: `before` is a ball of the one they come from.
 */
export function recap(
  before: Ball,
  balls: Ball[],
  team: (code: string) => string,
  previous?: { round: number; result: { text: string } } | null,
): Recap | null {
  const last = balls.at(-1);
  if (!last || last.matchId !== before.matchId || last.seq - before.seq < WORTH_TELLING) return null;
  const now = `${team(last.battingTeam)} are ${last.score.runs}/${last.score.wickets} after ${overs(last.score.balls)} overs`;
  if (last.round !== before.round) {
    const ended = previous?.round === before.round ? [`${previous.result.text}.`] : [];
    return { title: "A new match has begun", lines: [...ended, `${now}.`], wickets: [] };
  }
  const missed = balls.filter((b) => b.seq > before.seq);
  const sum = (f: (b: Ball) => number) => missed.reduce((n, b) => n + f(b), 0);
  const [sixes, fours] = [sum((b) => +b.isSix), sum((b) => +b.isFour)];
  const wickets = missed.filter((b) => b.isWicket);
  const lines: string[] = [];
  const hits = [sixes && count(sixes, "six", "sixes"), fours && count(fours, "four")].filter(Boolean).join(" and ");
  if (last.innings === before.innings)
    lines.push(
      `${team(last.battingTeam)} went from ${before.score.runs}/${before.score.wickets} to ${last.score.runs}/${last.score.wickets}${hits && `, with ${hits}`}.`,
    );
  else {
    const end = balls.findLast((b) => b.innings === before.innings)!;
    lines.push(
      `${team(end.battingTeam)} finished on ${end.score.runs}/${end.score.wickets}. ${now}, chasing ${last.score.target}.`,
    );
  }
  if (last.result) lines.push(`${last.result.text}.`);
  else {
    const side = last.battingTeam;
    const [then, today] = [before.win[side]!, last.win[side]!];
    if (Math.abs(today - then) >= 5) lines.push(`Their win chance went from ${then}% to ${today}%.`);
  }
  return {
    title: `You missed ${missed.length} balls: ${count(
      sum((b) => b.runs),
      "run",
    )} and ${count(wickets.length, "wicket")}`,
    lines,
    wickets: wickets.slice(-3),
  };
}
