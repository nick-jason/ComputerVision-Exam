import type { Dispatch, SetStateAction } from "react";
import { formatLogTime } from "../lib/format";
import { Icon, type IconName } from "./Icon";
import { StateView } from "./StateView";

interface Selection {
  selected: Set<string>;
  onSelect: Dispatch<SetStateAction<Set<string>>>;
}

/** Header checkbox: selects every row on the current page. */
export function SelectAllBox({ ids, label, selected, onSelect }: Selection & { ids: string[]; label: string }) {
  const count = ids.filter((id) => selected.has(id)).length;
  return (
    <input
      type="checkbox"
      aria-label={label}
      checked={ids.length > 0 && count === ids.length}
      ref={(el) => {
        if (el) el.indeterminate = count > 0 && count < ids.length;
      }}
      disabled={ids.length === 0}
      onChange={(e) => {
        const on = e.target.checked;
        onSelect((prev) => {
          const next = new Set(prev);
          ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
          return next;
        });
      }}
    />
  );
}

/** Row checkbox. Rows without an id can't be deleted, so they can't be selected. */
export function SelectBox({ id, label, selected, onSelect }: Selection & { id?: string; label: string }) {
  return (
    <input
      type="checkbox"
      aria-label={label}
      disabled={!id}
      checked={!!id && selected.has(id)}
      onChange={(e) => {
        if (!id) return;
        const on = e.target.checked;
        onSelect((prev) => {
          const next = new Set(prev);
          if (on) next.add(id);
          else next.delete(id);
          return next;
        });
      }}
    />
  );
}

export function LogTime({ timestamp }: { timestamp: string }) {
  const { time, date } = formatLogTime(timestamp);
  return (
    <time dateTime={timestamp} title={timestamp}>
      <span className="log-time-clock">{time}</span>
      <span className="log-time-date">{date}</span>
    </time>
  );
}

/** Icon button in a row's Actions column. Delete is solid dark and turns red on hover. */
export function RowAction({ icon, tooltip, label, danger, onClick }: { icon: IconName; tooltip: string; label: string; danger?: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      className={`event-icon-btn tone ${danger ? "row-delete" : "tone-violet"}`}
      data-tooltip={tooltip}
      aria-label={label}
      onClick={onClick}
    >
      <Icon name={icon} size={16} />
    </button>
  );
}

/** Shown in the table body when the filters hide every row. */
export function NoMatchesRow({ colSpan, noun, onClear }: { colSpan: number; noun: string; onClear: () => void }) {
  return (
    <tr>
      <td colSpan={colSpan} className="log-empty">
        <StateView
          kind="no-results"
          size="sm"
          title={`No ${noun} match these filters`}
          description="Try a different behavior or time range."
          action={
            <button type="button" className="secondary-btn" onClick={onClear}>
              <Icon name="eraser" size={16} />
              Clear filters
            </button>
          }
        />
      </td>
    </tr>
  );
}
