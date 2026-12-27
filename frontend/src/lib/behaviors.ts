// One line per event of a merged row; a single event shows just its duration.
export function durationLines(e: {
  duration_s: number;
  meta?: { durations?: Record<string, number> };
}): string[] {
  const parts = Object.entries(e.meta?.durations ?? {});
  if (parts.length < 2) return [`${e.duration_s.toFixed(1)}s`];
  return parts.map(([b, s]) => `${behaviorLabel(b)} ${s.toFixed(1)}s`);
}

export function behaviorLabel(behavior: string): string {
  return behavior
    .split("+")
    .map((part) => part.replace(/_/g, " "))
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" + ");
}
