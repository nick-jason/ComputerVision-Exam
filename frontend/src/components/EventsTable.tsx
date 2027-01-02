import type { Dispatch, SetStateAction } from "react";
import { fileUrl } from "../api";
import type { EventVerdicts } from "../hooks/useEventVerdicts";
import { useLogTable, type LogTableColumns } from "../hooks/useLogTable";
import { behaviorLabel } from "../lib/behaviors";
import { HIGH_SCORE } from "../lib/dashboard";
import { clipOf, snapshotOf, type MediaItem } from "../lib/events";
import { formatEventTime } from "../lib/format";
import { who } from "../lib/seats";
import type { EventRow } from "../types";
import { BehaviorList } from "./BehaviorList";
import { ConfidenceMeter } from "./ConfidenceMeter";
import { EventVerdict } from "./EventVerdict";
import { HeaderFilter } from "./HeaderFilter";
import { Icon } from "./Icon";
import { InfoTip } from "./InfoTip";
import { LogTime, NoMatchesRow, RowAction, SelectAllBox, SelectBox } from "./LogTableParts";
import { Pagination } from "./Pagination";
import { PersonCell } from "./PersonCell";
import { TimeFilter } from "./TimeFilter";

// What the backend stores: the person detector's confidence (evaluate_behaviors in app.py), or score / 100
// for a "suspicious" event; and the highest suspicious score seen during the event.
const CONFIDENCE_HELP = `Confidence (%): how sure the AI is that it sees a person there, not that the behavior is right. For events that are only "Suspicious", it is the score at the end of the event.

Score (0–100): the highest suspicious score during the event. It rises while signs such as phone use or sleeping continue, and fades when they stop. A person is flagged as suspicious at ${HIGH_SCORE}.`;

const COLUMNS: LogTableColumns<EventRow> = {
  timeOf: (row) => row.timestamp,
  behaviorsOf: (row) => [row.behavior],
};

/** Saved live events with time/behavior filters, row selection and paging. */
export function EventsTable({
  events,
  selectedIds,
  onSelect,
  onDelete,
  verdicts,
  onView,
}: {
  events: EventRow[];
  selectedIds: Set<string>;
  onSelect: Dispatch<SetStateAction<Set<string>>>;
  onDelete: (row: EventRow) => void;
  verdicts: EventVerdicts;
  onView: (item: MediaItem | null) => void;
}) {
  const table = useLogTable(events, COLUMNS);
  const pageIds = table.visible.flatMap((row) => (row.id ? [row.id] : []));

  return (
    <>
      <div className="log-table-wrap">
        <table className="log-table events-table">
          <thead>
            <tr>
              <th className="log-select">
                <SelectAllBox ids={pageIds} label="Select all events on this page" selected={selectedIds} onSelect={onSelect} />
              </th>
              <th className="th-filter">
                <HeaderFilter label="Behavior" allLabel="All behaviors" {...table.behaviorFilter} />
              </th>
              <th>Person</th>
              <th className="th-filter">
                <TimeFilter label="Detected" {...table.timeFilter} />
              </th>
              <th>
                <span className="th-info">
                  Confidence
                  <InfoTip label="About confidence and score" text={CONFIDENCE_HELP} />
                </span>
              </th>
              <th>Review</th>
              <th className="log-actions">Actions</th>
            </tr>
          </thead>
          <tbody>
            {table.visible.length === 0 && <NoMatchesRow colSpan={7} noun="events" onClear={table.clearFilters} />}
            {table.visible.map((row, index) => (
              <tr
                key={`${row.timestamp}-${row.behavior}-${index}`}
                className={row.id && selectedIds.has(row.id) ? "is-selected" : undefined}
              >
                <td className="log-select">
                  <SelectBox
                    id={row.id}
                    label={`Select ${behaviorLabel(row.behavior)} event at ${formatEventTime(row.timestamp)}`}
                    selected={selectedIds}
                    onSelect={onSelect}
                  />
                </td>
                <td>
                  <div className="event-what">
                    {fileUrl(row.snapshot_url) ? (
                      <button
                        type="button"
                        className="thumb-btn"
                        data-tooltip="View snapshot"
                        aria-label={`View snapshot of ${behaviorLabel(row.behavior)} by ${who(row)}`}
                        onClick={() => onView(snapshotOf(row))}
                      >
                        <img src={fileUrl(row.snapshot_url)} alt="" />
                      </button>
                    ) : (
                      <span className="thumb-empty" title="No snapshot saved">
                        <Icon name="image" size={18} />
                      </span>
                    )}
                    <div className="event-what-text">
                      <BehaviorList event={row} />
                    </div>
                  </div>
                </td>
                <td>
                  <PersonCell row={row} />
                </td>
                <td className="log-time">
                  <LogTime timestamp={row.timestamp} />
                </td>
                <td>
                  <ConfidenceMeter value={row.confidence} />
                  {!!row.suspicious_score && <div className="muted small">Score {row.suspicious_score}</div>}
                </td>
                <td className="log-review">
                  <EventVerdict row={row} verdicts={verdicts} labelled />
                </td>
                <td className="log-actions">
                  <div className="row-actions">
                    {fileUrl(row.clip_url) && (
                      <RowAction icon="play" tooltip="Play clip" label={`Play clip of ${behaviorLabel(row.behavior)} by ${who(row)}`} onClick={() => onView(clipOf(row))} />
                    )}
                    {row.id && (
                      <RowAction icon="trash" danger tooltip="Delete event" label={`Delete ${behaviorLabel(row.behavior)} event by ${who(row)}`} onClick={() => onDelete(row)} />
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {table.pagination.total > 0 && <Pagination label="Event log pages" {...table.pagination} />}
    </>
  );
}
