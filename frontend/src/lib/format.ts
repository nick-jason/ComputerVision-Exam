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
