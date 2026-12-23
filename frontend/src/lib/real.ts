import type { RealMatch } from "../types";

const DAY = 86_400_000;
const midnight = (t: number) => new Date(t).setHours(0, 0, 0, 0);

/** "Yesterday" or "Sat, 19 Dec", in the reader's own time zone. */
export function dayText(at: number, now: number): string {
  const days = Math.round((midnight(at) - midnight(now)) / DAY);
  return days === 0
    ? "Today"
    : days === 1
      ? "Tomorrow"
      : days === -1
        ? "Yesterday"
        : new Date(at).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
}

/** "Today, 7:30 pm" */
export const startText = (at: number, now: number) =>
  `${dayText(at, now)}, ${new Date(at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", hour12: true })}`;

export function ageText(seconds: number): string {
  if (seconds < 90) return "Updated just now";
  if (seconds < 3600) return `Updated ${Math.round(seconds / 60)} min ago`;
  const h = Math.round(seconds / 3600);
  return h < 24 ? `Updated ${h} h ago` : "Updated more than a day ago";
}

/** Its start has passed and the service still calls it upcoming: most likely it is being played and the score is late. */
export const isLate = (m: RealMatch, now: number) => m.state === "upcoming" && m.startsAt <= now;

export const byState = (all: RealMatch[], now: number) => ({
  live: [...all.filter((m) => m.state === "live"), ...all.filter((m) => isLate(m, now))],
  upcoming: all.filter((m) => m.state === "upcoming" && !isLate(m, now)),
  finished: all.filter((m) => m.state === "finished"),
});
