import { useState } from "react";
import { fileUrl } from "../api";
import type { EventRow } from "../types";
import { Icon } from "./Icon";

const SIZE = 48;

/** Square around the head and shoulders: as wide as the person, from the top of their box. */
function cropStyle([x1, y1, x2, y2]: [number, number, number, number], width: number, height: number) {
  const side = Math.min((x2 - x1) * width, (y2 - y1) * height);
  const left = ((x1 + x2) / 2) * width - side / 2;
  const scale = SIZE / side;
  return { width: width * scale, left: -left * scale, top: -y1 * height * scale };
}

/** Who an event is about: their picture when the snapshot says where they are, and their seat or track number. */
export function PersonCell({ row, onView }: { row: EventRow; onView: () => void }) {
  const [natural, setNatural] = useState<{ width: number; height: number } | null>(null);
  const [failed, setFailed] = useState(false);
  const url = fileUrl(row.snapshot_url);
  const box = row.meta?.person_box;
  const seat = row.meta?.seat;

  return (
    <div className="person-cell">
      {url && box && !failed ? (
        <button type="button" className="person-photo" data-tooltip="View snapshot" aria-label="View snapshot of this person" onClick={onView}>
          <img
            src={url}
            alt=""
            style={natural ? cropStyle(box, natural.width, natural.height) : { visibility: "hidden" }}
            onLoad={(e) => setNatural({ width: e.currentTarget.naturalWidth, height: e.currentTarget.naturalHeight })}
            onError={() => setFailed(true)}
          />
        </button>
      ) : (
        <span className="person-photo is-empty" aria-hidden="true">
          <Icon name="user" size={20} />
        </span>
      )}
      <span className="person-text">
        <strong>{seat ?? `Person #${row.track_id}`}</strong>
        <span>{seat ? `Person #${row.track_id}` : "No seat assigned"}</span>
      </span>
    </div>
  );
}
