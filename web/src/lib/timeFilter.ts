export type TimePreset = "all" | "15m" | "1h" | "today" | "yesterday" | "7d" | "custom";
export type TimeSort = "newest" | "oldest";

export interface TimeFilterValue {
  preset: TimePreset;
  /** Custom range bounds as <input type="datetime-local"> values ("" = open end). */
  from: string;
  to: string;
}

export const TIME_FILTER_ALL: TimeFilterValue = { preset: "all", from: "", to: "" };

export const TIME_PRESETS: { value: Exclude<TimePreset, "custom">; label: string }[] = [
  { value: "all", label: "All time" },
  { value: "15m", label: "Last 15 minutes" },
  { value: "1h", label: "Last hour" },
  { value: "today", label: "Today" },
  { value: "yesterday", label: "Yesterday" },
  { value: "7d", label: "Last 7 days" },
];

const startOfDay = (ms: number): number => {
  const d = new Date(ms);
  d.setHours(0, 0, 0, 0);
  return d.getTime();
};

/** Inclusive [from, to] in epoch ms for a filter, or null when it lets everything through. */
export function timeBounds(v: TimeFilterValue, now: number): [number, number] | null {
  switch (v.preset) {
    case "all":
      return null;
    case "15m":
      return [now - 15 * 60_000, Infinity];
    case "1h":
      return [now - 60 * 60_000, Infinity];
    case "today":
      return [startOfDay(now), Infinity];
    case "yesterday": {
      const today = startOfDay(now);
      const d = new Date(today);
      d.setDate(d.getDate() - 1);
      return [d.getTime(), today - 1];
    }
    case "7d": {
      const d = new Date(startOfDay(now));
      d.setDate(d.getDate() - 6); // today + the 6 days before it
      return [d.getTime(), Infinity];
    }
    case "custom": {
      const from = v.from ? new Date(v.from).getTime() : -Infinity;
      // datetime-local has minute precision: include the whole "to" minute.
      const to = v.to ? new Date(v.to).getTime() + 59_999 : Infinity;
      return [Number.isNaN(from) ? -Infinity : from, Number.isNaN(to) ? Infinity : to];
    }
  }
}

export function inTimeRange(ts: string, bounds: [number, number] | null): boolean {
  if (!bounds) return true;
  const t = new Date(ts).getTime();
  return !Number.isNaN(t) && t >= bounds[0] && t <= bounds[1];
}

const fmtShort = (local: string): string =>
  new Date(local).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });

/** Short text for the column header when a time filter is on. */
export function timeFilterLabel(v: TimeFilterValue): string {
  if (v.preset !== "custom") return TIME_PRESETS.find((p) => p.value === v.preset)?.label ?? "Time";
  if (v.from && v.to) return `${fmtShort(v.from)} – ${fmtShort(v.to)}`;
  if (v.from) return `From ${fmtShort(v.from)}`;
  if (v.to) return `Until ${fmtShort(v.to)}`;
  return "Time";
}

const dayMonth = (d: Date): string => d.toLocaleDateString(undefined, { day: "numeric", month: "short" });

/**
 * Compact header text that fits the narrow Time column: dates only,
 * merged when they share a month ("11–15 Dec"). Exact times go in the tooltip.
 */
export function timeFilterShortLabel(v: TimeFilterValue): string {
  if (v.preset !== "custom") return timeFilterLabel(v);
  const a = v.from ? new Date(v.from) : null;
  const b = v.to ? new Date(v.to) : null;
  if (a && b) {
    if (a.toDateString() === b.toDateString()) return dayMonth(a);
    if (a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth()) {
      return `${a.getDate()}–${b.getDate()} ${a.toLocaleDateString(undefined, { month: "short" })}`;
    }
    return `${dayMonth(a)} – ${dayMonth(b)}`;
  }
  if (a) return `From ${dayMonth(a)}`;
  if (b) return `Until ${dayMonth(b)}`;
  return "Time";
}
