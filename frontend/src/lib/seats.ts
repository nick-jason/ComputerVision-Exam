import type { Seat } from "../types";

const KEY = "lcv.seats";

export function loadSeats(): Seat[] {
  try {
    const raw: unknown = JSON.parse(window.localStorage.getItem(KEY) ?? "[]");
    if (!Array.isArray(raw)) return [];
    return (raw as Seat[]).filter(
      (s) =>
        typeof s?.name === "string" &&
        Array.isArray(s.rect) &&
        s.rect.length === 4 &&
        (s.quad === undefined || (Array.isArray(s.quad) && s.quad.length === 4 && s.quad.every(Array.isArray))),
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

export function corners({ rect: [x1, y1, x2, y2], quad }: Seat): [number, number][] {
  return quad ?? [[x1, y1], [x2, y1], [x2, y2], [x1, y2]];
}

const trimmed =(seats: Seat[]): Seat[] => seats.map((s) => ({ ...s, name: s.name.trim() }));

export function seatsMessage(seats: Seat[]): string {
  return JSON.stringify({ type: "seats", seats: trimmed(seats) });
}

export function seatsValid(seats: Seat[]): boolean {
  const names = trimmed(seats).map((s) => s.name);
  return names.every(Boolean) && new Set(names).size === names.length;
}

const AUTO_NAME = /^Seat \d+$/;

/**
 * Number seats 1..n from the front row to the back, left to right in a row.
 * Rows are grouped by each box's bottom edge. Only "Seat N" names change;
 * a typed name (e.g. a student) stays, and its place still counts.
 */
export function numberSeats(seats: Seat[], front: "bottom" | "top"): Seat[] {
  const depth = (s: Seat) => (front === "bottom" ? 1 - s.rect[3] : s.rect[3]); // 0 = front
  const height = (s: Seat) => s.rect[3] - s.rect[1];
  const rows: Seat[][] = [];
  for (const seat of [...seats].sort((a, b) => depth(a) - depth(b))) {
    const row = rows[rows.length - 1];
    if (row) {
      const mean = row.reduce((sum, s) => sum + depth(s), 0) / row.length;
      const typical = row.map(height).sort((a, b) => a - b)[Math.floor(row.length / 2)];
      if (depth(seat) - mean <= typical / 2) {
        row.push(seat);
        continue;
      }
    }
    rows.push([seat]);
  }
  const ordered = rows.flatMap((row) => row.sort((a, b) => a.rect[0] - b.rect[0]));
  return ordered.map((s, i) => (AUTO_NAME.test(s.name.trim()) ? { ...s, name: `Seat ${i + 1}` } : s));
}

/** Who an event belongs to: the seat name if seated, else the track number. */
export function who(e: { track_id: number; meta?: { seat?: string } }): string {
  return e.meta?.seat ?? `#${e.track_id}`;
}
