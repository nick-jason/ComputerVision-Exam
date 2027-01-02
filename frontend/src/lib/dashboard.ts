import type { AnalysisJob, EventRow, GivenVerdicts } from "../types";
import { verdictOf } from "./events";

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

/** Detections per behavior over all the videos, most common first. */
export function countVideoBehaviors(jobs: AnalysisJob[]): { behavior: string; count: number }[] {
  const counts = new Map<string, number>();
  for (const job of jobs)
    for (const [behavior, { count }] of Object.entries(job.summary?.by_behavior ?? {})) counts.set(behavior, (counts.get(behavior) ?? 0) + count);
  return [...counts].map(([behavior, count]) => ({ behavior, count })).sort((a, b) => b.count - a.count || a.behavior.localeCompare(b.behavior));
}

/** Whole-number axis ticks from 0 to at least `max`, at most six of them. */
export function axisTicks(max: number): number[] {
  let step = 1;
  for (let unit = 1; Math.ceil(max / step) > 5; unit *= 10) step = [1, 2, 5, 10].map((n) => n * unit).find((n) => max / n <= 5) ?? step;
  return Array.from({ length: Math.max(1, Math.ceil(max / step)) + 1 }, (_, i) => i * step);
}

export function summarize(all: EventRow[], range: DashboardRange, now: number) {
  const start = rangeStart(range, now);
  const previousStart = dayStart(now, 2 * DAYS[range] - 1);
  const events = all.filter((row) => time(row) >= start).sort((a, b) => time(b) - time(a));
  // At the row limit, older events exist that we did not get.
  const oldest = all.length >= EVENT_LIMIT ? Math.min(...all.map(time)) : -Infinity;
  return {
    events,
    /** The range reaches further back than the rows we have. */
    truncated: oldest > start,
    /** Events in the equally long period before, or null when we can't know. */
    previous: oldest > previousStart ? null : all.filter((row) => time(row) >= previousStart && time(row) < start).length,
    /** Events worth a look, highest score first, then newest. */
    high: events
      .filter((row) => (row.suspicious_score ?? 0) >= HIGH_SCORE)
      .sort((a, b) => (b.suspicious_score ?? 0) - (a.suspicious_score ?? 0)),
  };
}

export interface SeatCount {
  seat: string;
  count: number;
  /** Highest suspicious score there, or null when none was scored. */
  top: number | null;
}

/** Events per seat, most first. Only seats: track numbers start over in every session. */
export function countSeats(events: EventRow[]): SeatCount[] {
  const seats = new Map<string, SeatCount>();
  for (const { meta, suspicious_score: score } of events) {
    if (!meta?.seat) continue;
    const entry = seats.get(meta.seat) ?? { seat: meta.seat, count: 0, top: null };
    entry.count += 1;
    if (score != null) entry.top = Math.max(entry.top ?? 0, score);
    seats.set(meta.seat, entry);
  }
  return [...seats.values()].sort(
    (a, b) => b.count - a.count || (b.top ?? 0) - (a.top ?? 0) || a.seat.localeCompare(b.seat, undefined, { numeric: true }),
  );
}

/** How often the checked detections were right, and the behavior with the most wrong ones. */
export function accuracyOf(events: EventRow[], given: GivenVerdicts) {
  const checked = events.filter((row) => verdictOf(row, given));
  const wrong = checked.filter((row) => verdictOf(row, given) === "wrong");
  const worst = countBehaviors(wrong)[0];
  return {
    checked: checked.length,
    correct: checked.length - wrong.length,
    worst: worst && {
      behavior: worst.behavior,
      wrong: worst.count,
      checked: countBehaviors(checked).find((b) => b.behavior === worst.behavior)!.count,
    },
  };
}
