import type { EventRow } from "../types";

export type DashboardRange = "today" | "7d" | "30d";

export const RANGES: { value: DashboardRange; label: string; previous: string }[] = [
  { value: "today", label: "Today", previous: "yesterday" },
  { value: "7d", label: "7 days", previous: "the previous 7 days" },
  { value: "30d", label: "30 days", previous: "the previous 30 days" },
];

/** Most rows /api/events returns in one call. */
export const EVENT_LIMIT = 500;
/** Same default as the server's suspicious_threshold. */
export const HIGH_SCORE = 50;

const DAYS: Record<DashboardRange, number> = { today: 1, "7d": 7, "30d": 30 };
const time = (row: EventRow): number => new Date(row.timestamp).getTime();

/** Local midnight `days` days before `now`. */
function dayStart(now: number, days: number): number {
  const d = new Date(now);
  d.setHours(0, 0, 0, 0);
  d.setDate(d.getDate() - days);
  return d.getTime();
}

export const rangeStart = (range: DashboardRange, now: number): number => dayStart(now, DAYS[range] - 1);

export interface Bucket {
  /** Axis label. */
  label: string;
  /** Full name for the tooltip and the table view. */
  name: string;
  count: number;
}

/** Events per hour (today) or per day, with empty buckets kept. */
export function bucketEvents(events: EventRow[], range: DashboardRange, now: number): Bucket[] {
  const starts =
    range === "today"
      ? Array.from({ length: 24 }, (_, h) => new Date(now).setHours(h, 0, 0, 0))
      : Array.from({ length: DAYS[range] }, (_, i) => dayStart(now, DAYS[range] - 1 - i));
  const counts = starts.map(() => 0);
  for (const row of events) {
    const t = time(row);
    let i = starts.length - 1;
    while (i >= 0 && t < starts[i]) i -= 1;
    if (i >= 0) counts[i] += 1;
  }
  return starts.map((start, i) => {
    const d = new Date(start);
    const hour = `${String(d.getHours()).padStart(2, "0")}:00`;
    return {
      label:
        range === "today"
          ? hour
          : range === "7d"
            ? d.toLocaleDateString(undefined, { weekday: "short" })
            : d.toLocaleDateString(undefined, { day: "numeric", month: "short" }),
      name: range === "today" ? hour : d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" }),
      count: counts[i],
    };
  });
}

/** Events per behavior, most common first. A merged event counts once for each of its behaviors. */
export function countBehaviors(events: EventRow[]): { behavior: string; count: number }[] {
  const counts = new Map<string, number>();
  for (const row of events) for (const b of new Set(row.behavior.split("+"))) counts.set(b, (counts.get(b) ?? 0) + 1);
  return [...counts].map(([behavior, count]) => ({ behavior, count })).sort((a, b) => b.count - a.count || a.behavior.localeCompare(b.behavior));
}

export function summarize(all: EventRow[], range: DashboardRange, now: number) {
  const start = rangeStart(range, now);
  const previousStart = dayStart(now, 2 * DAYS[range] - 1);
  const events = all.filter((row) => time(row) >= start).sort((a, b) => time(b) - time(a));
  // At the row limit, older events exist that we did not get.
  const oldest = all.length >= EVENT_LIMIT ? Math.min(...all.map(time)) : -Infinity;
  const scored = events.filter((row) => row.suspicious_score != null);
  return {
    events,
    /** The range reaches further back than the rows we have. */
    truncated: oldest > start,
    /** Events in the equally long period before, or null when we can't know. */
    previous: oldest > previousStart ? null : all.filter((row) => time(row) >= previousStart && time(row) < start).length,
    scored: scored.length,
    high: scored.filter((row) => (row.suspicious_score ?? 0) >= HIGH_SCORE).length,
    top: scored.reduce<EventRow | null>((best, row) => ((row.suspicious_score ?? 0) > (best?.suspicious_score ?? 0) ? row : best), null),
  };
}
