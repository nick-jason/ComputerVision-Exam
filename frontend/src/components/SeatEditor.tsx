import { Fragment, useState } from "react";
import type { PointerEvent } from "react";
import { corners, seatsValid } from "../lib/seats";
import type { Seat } from "../types";
import { RowAction } from "./LogTableParts";

const MAX_SEATS = 40;
type Rect = Seat["rect"];

const clamp01 = (v: number) => Math.round(Math.max(0, Math.min(1, v)) * 10000) / 10000;

const at = ([x, y]: [number, number]) => ({ left: `${x * 100}%`, top: `${y * 100}%` });
const polygon = (points: [number, number][]) => points.map((p) => p.join(",")).join(" ");

function bounds(points: [number, number][]): Rect {
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

const bigEnough = ([x1, y1, x2, y2]: Rect) => x2 - x1 >= 0.02 && y2 - y1 >= 0.02;

/** Drag on top of a video (in a positioned parent) to add seat boxes or move their corners. */
export function SeatOverlay({ seats, onChange }: { seats: Seat[]; onChange: (seats: Seat[]) => void }) {
  const [drag, setDrag] = useState<{ x: number; y: number; rect: Rect } | null>(null);
  // Kept local until release, so a drag does not resend the seats on every move.
  const [moved, setMoved] = useState<{ seat: number; corner: number; quad: [number, number][] } | null>(null);
  const shapes = seats.map((s, i) => (moved?.seat === i ? moved.quad : corners(s)));

  function position(e: PointerEvent<HTMLDivElement>): [number, number] {
    const box = e.currentTarget.getBoundingClientRect();
    return [clamp01((e.clientX - box.left) / box.width), clamp01((e.clientY - box.top) / box.height)];
  }

  function down(e: PointerEvent<HTMLDivElement>): void {
    e.currentTarget.setPointerCapture(e.pointerId);
    const [x, y] = position(e);
    const { seat, corner } = (e.target as HTMLElement).dataset;
    if (seat !== undefined) {
      setMoved({ seat: Number(seat), corner: Number(corner), quad: corners(seats[Number(seat)]) });
    } else {
      setDrag({ x, y, rect: [x, y, x, y] });
    }
  }

  function move(e: PointerEvent<HTMLDivElement>): void {
    const [x, y] = position(e);
    if (moved) setMoved({ ...moved, quad: moved.quad.map((p, i) => (i === moved.corner ? [x, y] : p)) });
    if (drag) setDrag({ ...drag, rect: bounds([[drag.x, drag.y], [x, y]]) });
  }

  function cancel(): void {
    setDrag(null);
    setMoved(null);
  }

  // Uses the release point itself: on a busy computer the last move may not be rendered yet.
  function up(e: PointerEvent<HTMLDivElement>): void {
    const [x, y] = position(e);
    cancel();
    if (moved) {
      const quad = moved.quad.map((p, i): [number, number] => (i === moved.corner ? [x, y] : p));
      const rect = bounds(quad);
      if (bigEnough(rect)) onChange(seats.map((s, i) => (i === moved.seat ? { ...s, rect, quad } : s)));
      return;
    }
    if (!drag) return;
    const rect = bounds([[drag.x, drag.y], [x, y]]);
    if (!bigEnough(rect) || seats.length >= MAX_SEATS) return;
    let n = 1;
    while (seats.some((s) => s.name === `Seat ${n}`)) n += 1;
    onChange([...seats, { name: `Seat ${n}`, rect }]);
  }

  return (
    <div className="seat-overlay" onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={cancel}>
      <svg viewBox="0 0 1 1" preserveAspectRatio="none">
        {shapes.map((points, i) => (
          <polygon key={i} points={polygon(points)} />
        ))}
        {drag && <polygon className="draft" points={polygon(corners({ name: "", rect: drag.rect }))} />}
      </svg>
      {shapes.map((points, i) => (
        <Fragment key={i}>
          <span className="seat-label" style={at(points[3])}>
            {seats[i].name}
          </span>
          {points.map((p, c) => (
            <div key={c} className="seat-handle" style={at(p)} data-seat={i} data-corner={c} />
          ))}
        </Fragment>
      ))}
    </div>
  );
}

/** Editable seat names, one row per box. */
export function SeatList({ seats, onChange }: { seats: Seat[]; onChange: (seats: Seat[]) => void }) {
  return (
    <>
      {seats.length === 0 ? (
        <p className="seat-empty">No seats yet. Drag on the video to draw the first one.</p>
      ) : (
        <ul className="seat-list">
          {seats.map((s, i) => (
            <li key={i}>
              <span className="seat-number" aria-hidden="true">{i + 1}</span>
              <input
                value={s.name}
                maxLength={40}
                aria-label={`Name of seat ${i + 1}`}
                aria-invalid={!s.name.trim() || seats.some((o, j) => j !== i && o.name.trim() === s.name.trim())}
                onChange={(e) => onChange(seats.map((o, j) => (j === i ? { ...o, name: e.target.value } : o)))}
              />
              <RowAction icon="trash" danger tooltip="Delete seat" label={`Delete ${s.name || `seat ${i + 1}`}`} onClick={() => onChange(seats.filter((_, j) => j !== i))} />
            </li>
          ))}
        </ul>
      )}
      {!seatsValid(seats) && <p className="error">Seat names are required and must be unique.</p>}
    </>
  );
}

export function SeatPanel({
  seats,
  onChange,
  onDone,
}: {
  seats: Seat[];
  onChange: (seats: Seat[]) => void;
  onDone: () => void;
}) {
  const valid = seatsValid(seats);
  return (
    <section className="seat-panel">
      <div className="events-head">
        <h3>
          Seats <span className="logs-tab-count">{seats.length}</span>
        </h3>
        <span className="events-actions">
          <button type="button" className="secondary-btn tone tone-amber" disabled={seats.length === 0} onClick={() => onChange([])}>
            Delete all
          </button>
          <button type="button" className="tone tone-green" disabled={!valid} onClick={onDone}>
            Done
          </button>
        </span>
      </div>
      <p className="muted small">
        Draw one box per seat, then name it (a student name is fine). Drag a corner dot to fit a tilted seat. Anyone who stays in a box for 1.5 s gets
        that seat's name.
      </p>
      <SeatList seats={seats} onChange={onChange} />
    </section>
  );
}
