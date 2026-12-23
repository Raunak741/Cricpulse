/**
 * The scorecard, folded from the balls in the browser. Same rules as backend/app/cricket/engine.py;
 * tests/scorecard.test.ts replays whole matches from the server and compares every figure.
 *
 * Doing it here means a new ball costs no request, and the full scorecard works offline.
 */
import type { Ball } from "../types/index.ts";

export interface BattingRow {
  id: string;
  name: string;
  runs: number;
  balls: number;
  fours: number;
  sixes: number;
  out: string | null;
}
export interface BowlingRow {
  id: string;
  name: string;
  balls: number;
  maidens: number;
  runs: number;
  wickets: number;
  dots: number;
  wides: number;
  noballs: number;
}
export interface OverRow {
  over: number;
  runs: number;
  wickets: number;
  balls: string[];
  conceded: number;
}
export interface Innings {
  innings: number;
  battingTeam: string;
  bowlingTeam: string;
  runs: number;
  wickets: number;
  balls: number;
  target: number | null;
  extras: { wide: number; noball: number; bye: number; legbye: number; total: number };
  batting: BattingRow[];
  bowling: BowlingRow[];
  overs: OverRow[];
  fallOfWickets: { wicket: number; runs: number; over: string; playerId: string; player: string }[];
  partnership: { runs: number; balls: number };
  strikerId: string | null;
  nonStrikerId: string | null;
  bowlerId: string;
}

export const overs = (balls: number) => `${Math.floor(balls / 6)}.${balls % 6}`;
export const rate = (runs: number, balls: number) => (balls ? (runs * 6) / balls : 0);
export const strikeRate = (runs: number, balls: number) => (balls ? (runs * 100) / balls : 0);

export function buildInnings(balls: Ball[], names: Record<string, string> = {}): Innings[] {
  const all: Innings[] = [];
  for (const b of balls) {
    let inn = all.at(-1);
    if (!inn || inn.innings !== b.innings) {
      inn = {
        innings: b.innings,
        battingTeam: b.battingTeam,
        bowlingTeam: b.bowlingTeam,
        runs: 0,
        wickets: 0,
        balls: 0,
        target: b.score.target,
        extras: { wide: 0, noball: 0, bye: 0, legbye: 0, total: 0 },
        batting: [],
        bowling: [],
        overs: [],
        fallOfWickets: [],
        partnership: { runs: 0, balls: 0 },
        strikerId: null,
        nonStrikerId: null,
        bowlerId: b.bowlerId,
      };
      all.push(inn);
    }
    const batter = batting(inn, b.batterId, b.batter);
    batting(inn, b.nonStrikerId, b.nonStriker);
    let bowler = inn.bowling.find((x) => x.id === b.bowlerId);
    if (!bowler)
      inn.bowling.push(
        (bowler = {
          id: b.bowlerId,
          name: b.bowler,
          balls: 0,
          maidens: 0,
          runs: 0,
          wickets: 0,
          dots: 0,
          wides: 0,
          noballs: 0,
        }),
      );
    let over = inn.overs.at(-1);
    if (!over || over.over !== b.over)
      inn.overs.push((over = { over: b.over, runs: 0, wickets: 0, balls: [], conceded: 0 }));

    const conceded = b.extraType === "bye" || b.extraType === "legbye" ? 0 : b.runs;
    inn.runs += b.runs;
    inn.partnership.runs += b.runs;
    over.runs += b.runs;
    over.conceded += conceded;
    over.balls.push(b.symbol);
    bowler.runs += conceded;
    if (b.extraType) {
      inn.extras[b.extraType] += b.extras;
      inn.extras.total += b.extras;
    }
    if (b.extraType === "wide") bowler.wides += b.extras;
    else {
      batter.balls++;
      batter.runs += b.batRuns;
      inn.partnership.balls++;
    }
    if (b.extraType === "noball") bowler.noballs++;
    if (b.isFour) batter.fours++;
    if (b.isSix) batter.sixes++;
    if (b.isLegal) {
      inn.balls++;
      bowler.balls++;
      if (!conceded) bowler.dots++;
      if (inn.balls % 6 === 0 && over.conceded === 0) bowler.maidens++;
    }
    if (b.isWicket && b.wicket) {
      inn.wickets++;
      over.wickets++;
      if (b.wicket.kind !== "run out") bowler.wickets++;
      batting(inn, b.wicket.playerId, b.wicket.player).out = b.wicket.how;
      inn.fallOfWickets.push({
        wicket: inn.wickets,
        runs: inn.runs,
        over: b.label,
        playerId: b.wicket.playerId,
        player: b.wicket.player,
      });
      if (!b.inningsEnd) inn.partnership = { runs: 0, balls: 0 };
    }
    // The next batter appears as soon as they walk in, before facing a ball.
    for (const id of [b.next.strikerId, b.next.nonStrikerId]) if (id) batting(inn, id, names[id] ?? id);
    inn.strikerId = b.next.strikerId;
    inn.nonStrikerId = b.next.nonStrikerId;
    inn.bowlerId = b.bowlerId;
  }
  return all;
}

function batting(inn: Innings, id: string, name: string): BattingRow {
  let row = inn.batting.find((x) => x.id === id);
  if (!row) inn.batting.push((row = { id, name, runs: 0, balls: 0, fours: 0, sixes: 0, out: null }));
  return row;
}

export const bucketOf = (runs: number) => (runs <= 5 ? "0-5" : runs <= 10 ? "6-10" : "11+");

/** Points for an over prediction: 10 for the right range, 3 for the one beside it. */
export function pointsFor(picked: string, actual: string): number {
  const order = ["0-5", "6-10", "11+"];
  return [10, 3, 0][Math.abs(order.indexOf(picked) - order.indexOf(actual))] ?? 0;
}

/** The over that fans may predict now, worked out from the last ball. */
export function openOver(
  last: Ball | undefined,
): { round: number; innings: number; over: number; ballsUntilLock: number } | null {
  if (!last) return null;
  const { round, innings, over } = last;
  if (last.matchEnd) return { round: round + 1, innings: 1, over: 1, ballsUntilLock: 1 };
  if (last.inningsEnd) return { round, innings: 2, over: 1, ballsUntilLock: 1 };
  const left = last.overEnd ? 1 : 7 - (last.isLegal ? last.ball : last.ball - 1);
  if (over < 20) return { round, innings, over: over + 1, ballsUntilLock: left };
  return innings === 1
    ? { round, innings: 2, over: 1, ballsUntilLock: left }
    : { round: round + 1, innings: 1, over: 1, ballsUntilLock: left };
}
