import type { Seat } from "../types";

const KEY = "lcv.seats";

export function loadSeats(): Seat[] {
  try {
    const raw: unknown = JSON.parse(window.localStorage.getItem(KEY) ?? "[]");
    if (!Array.isArray(raw)) return [];
    return (raw as Seat[]).filter(
      (s) => typeof s?.name === "string" && Array.isArray(s.rect) && s.rect.length === 4,
    );
  } catch {
    return [];
  }
}

export function saveSeats(seats: Seat[]): void {
  try {
    window.localStorage.setItem(KEY, JSON.stringify(seats));
  } catch {
    // Non-fatal: the seats still work for this session.
  }
}

const trimmed = (seats: Seat[]): Seat[] => seats.map((s) => ({ ...s, name: s.name.trim() }));

export function seatsMessage(seats: Seat[]): string {
  return JSON.stringify({ type: "seats", seats: trimmed(seats) });
}

export function seatsValid(seats: Seat[]): boolean {
  const names = trimmed(seats).map((s) => s.name);
  return names.every(Boolean) && new Set(names).size === names.length;
}

/** Who an event belongs to: the seat name if seated, else the track number. */
export function who(e: { track_id: number; meta?: { seat?: string } }): string {
  return e.meta?.seat ?? `#${e.track_id}`;
}
