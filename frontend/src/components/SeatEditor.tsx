import { useState } from "react";
import type { PointerEvent } from "react";
import { seatsValid } from "../lib/seats";
import type { Seat } from "../types";

const MAX_SEATS = 40;
type Rect = Seat["rect"];

const clamp01 = (v: number) => Math.round(Math.max(0, Math.min(1, v)) * 10000) / 10000;

function boxStyle([x1, y1, x2, y2]: Rect) {
  return {
    left: `${x1 * 100}%`,
    top: `${y1 * 100}%`,
    width: `${(x2 - x1) * 100}%`,
    height: `${(y2 - y1) * 100}%`,
  };
}

/** Drag on top of a video (in a positioned parent) to add seat boxes. */
export function SeatOverlay({ seats, onChange }: { seats: Seat[]; onChange: (seats: Seat[]) => void }) {
  const [drag, setDrag] = useState<{ x: number; y: number; rect: Rect } | null>(null);

  function position(e: PointerEvent<HTMLDivElement>): [number, number] {
    const box = e.currentTarget.getBoundingClientRect();
    return [clamp01((e.clientX - box.left) / box.width), clamp01((e.clientY - box.top) / box.height)];
  }

  function down(e: PointerEvent<HTMLDivElement>): void {
    e.currentTarget.setPointerCapture(e.pointerId);
    const [x, y] = position(e);
    setDrag({ x, y, rect: [x, y, x, y] });
  }

  function move(e: PointerEvent<HTMLDivElement>): void {
    if (!drag) return;
    const [x, y] = position(e);
    setDrag({ ...drag, rect: [Math.min(drag.x, x), Math.min(drag.y, y), Math.max(drag.x, x), Math.max(drag.y, y)] });
  }

  function up(): void {
    if (!drag) return;
    const [x1, y1, x2, y2] = drag.rect;
    setDrag(null);
    if (x2 - x1 < 0.02 || y2 - y1 < 0.02 || seats.length >= MAX_SEATS) return;
    let n = 1;
    while (seats.some((s) => s.name === `Seat ${n}`)) n += 1;
    onChange([...seats, { name: `Seat ${n}`, rect: drag.rect }]);
  }

  return (
    <div className="seat-overlay" onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={() => setDrag(null)}>
      {seats.map((s, i) => (
        <div key={i} className="seat-box" style={boxStyle(s.rect)}>
          <span>{s.name}</span>
        </div>
      ))}
      {drag && <div className="seat-box draft" style={boxStyle(drag.rect)} />}
    </div>
  );
}

export function SeatPanel({
  seats,
  onChange,
  onDone,
  doneLabel = "Done",
}: {
  seats: Seat[];
  onChange: (seats: Seat[]) => void;
  onDone: () => void;
  doneLabel?: string;
}) {
  const valid = seatsValid(seats);
  return (
    <section className="seat-panel">
      <div className="events-head">
        <h3>Edit seats</h3>
        <span className="events-actions">
          <button type="button" className="secondary-btn tone tone-amber" disabled={seats.length === 0} onClick={() => onChange([])}>
            Delete all
          </button>
          <button type="button" className="tone tone-green" disabled={!valid} onClick={onDone}>
            {doneLabel}
          </button>
        </span>
      </div>
      <p className="muted small">
        Drag on the video to draw one box per seat, then name it (a student name is fine). A person who sits in a box for
        ≥ 1.5 s is labeled with that seat.
      </p>
      {seats.length === 0 ? (
        <p className="muted">No seats yet.</p>
      ) : (
        <ul className="seat-list">
          {seats.map((s, i) => (
            <li key={i}>
              <input
                value={s.name}
                maxLength={40}
                aria-label={`Name of seat ${i + 1}`}
                aria-invalid={!s.name.trim() || seats.some((o, j) => j !== i && o.name.trim() === s.name.trim())}
                onChange={(e) => onChange(seats.map((o, j) => (j === i ? { ...o, name: e.target.value } : o)))}
              />
              <button type="button" className="link-btn delete-btn" onClick={() => onChange(seats.filter((_, j) => j !== i))}>
                Delete
              </button>
            </li>
          ))}
        </ul>
      )}
      {!valid && <p className="error">Seat names are required and must be unique.</p>}
    </section>
  );
}
