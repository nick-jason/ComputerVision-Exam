/** Each behavior of a row with its own length, e.g. Phone use 3.3 s and Suspicious 14.8 s. */
export function behaviorDurations(e: {
  behavior: string;
  duration_s: number;
  meta?: { durations?: Record<string, number> };
}): { behavior: string; seconds?: number }[] {
  const parts = e.behavior.split("+");
  if (parts.length === 1) return [{ behavior: e.behavior, seconds: e.duration_s }];
  return parts.map((behavior) => ({ behavior, seconds: e.meta?.durations?.[behavior] }));
}

export function behaviorLabel(behavior: string): string {
  return behavior
    .split("+")
    .map((part) => part.replace(/_/g, " "))
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" + ");
}
