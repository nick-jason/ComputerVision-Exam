import type { EventRow } from "../types";

/** Who an event is about: their seat, or their track number when no seat is set. */
export function PersonCell({ row }: { row: EventRow }) {
  const seat = row.meta?.seat;

  return (
    <div className="person-text">
      <strong>{seat ?? `Person #${row.track_id}`}</strong>
      <span>{seat ? `Person #${row.track_id}` : "No seat assigned"}</span>
    </div>
  );
}
