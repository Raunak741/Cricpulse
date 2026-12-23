import type { Standing } from "@/types";

/** The rows of a leaderboard: the best few, and the fan's own below them if it is not among those. */
export function board(rows: Standing[], me: Standing | null | undefined, best = 10) {
  const top = rows.slice(0, best);
  return { top, mine: me && !top.some((r) => r.userId === me.userId) ? me : null };
}
