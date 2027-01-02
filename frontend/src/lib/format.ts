/** "2026-12-17T11:08:15+00:00" → "17 Dec, 11:08:15" in the viewer's local time. */
export function formatEventTime(ts: string): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts.replace("T", " ");
  const date = d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
  const time = d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
  return `${date}, ${time}`;
}

/** Compact form for narrow lists: today's events show only the time. */
export function formatRecentTime(ts: string, now: number): string {
  const d = new Date(ts);
  const isToday = d.toDateString() === new Date(now).toDateString();
  return isToday ? formatLogTime(ts).time : formatEventTime(ts);
}

/** Event-log time cell: local date + time, no microseconds or UTC offset. */
export function formatLogTime(ts: string): { date: string; time: string } {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return { date: "", time: ts.replace("T", " ") };
  return {
    date: d.toLocaleDateString(undefined, { day: "2-digit", month: "short", year: "numeric" }),
    time: d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }),
  };
}

/** 48234496 → "46 MB" */
export function formatFileSize(bytes: number): string {
  const mb = bytes / (1024 * 1024);
  if (mb < 1) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${mb < 10 ? mb.toFixed(1) : Math.round(mb)} MB`;
}

/** 840 → "840 ms", 16541 → "16.5 s" */
export function formatDuration(ms: number | undefined): string {
  if (ms === undefined) return "–";
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
}

/** 95.4 → "1:35" */
export function formatClock(seconds: number): string {
  const total = Math.floor(seconds);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

/** Share of a whole in whole percent, never 0 or 100 unless it is exactly that. */
export function percent(part: number, whole: number): string {
  const value = (part / whole) * 100;
  if (value > 0 && value < 1) return "<1%";
  if (value < 100 && value > 99) return ">99%";
  return `${Math.round(value)}%`;
}
