import type { Dispatch, SetStateAction } from "react";
import { fileUrl } from "../api";
import type { EventVerdicts } from "../hooks/useEventVerdicts";
import { useLogTable, type LogTableColumns } from "../hooks/useLogTable";
import { behaviorDurations, behaviorLabel } from "../lib/behaviors";
import { clipOf, snapshotOf, type MediaItem } from "../lib/events";
import { formatEventTime } from "../lib/format";
import type { EventRow } from "../types";
import { ConfidenceMeter } from "./ConfidenceMeter";
import { EventVerdict } from "./EventVerdict";
import { HeaderFilter } from "./HeaderFilter";
import { Icon } from "./Icon";
import { LogTime, NoMatchesRow, SelectAllBox, SelectBox } from "./LogTableParts";
import { Pagination } from "./Pagination";
import { PersonCell } from "./PersonCell";
import { TimeFilter } from "./TimeFilter";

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
                <TimeFilter {...table.timeFilter} />
              </th>
              <th>Person</th>
              <th className="th-filter">
                <HeaderFilter label="Behavior" allLabel="All behaviors" {...table.behaviorFilter} />
              </th>
              <th>Confidence</th>
              <th>Media</th>
              <th>Correct?</th>
              <th aria-label="Delete" />
            </tr>
          </thead>
          <tbody>
            {table.visible.length === 0 && <NoMatchesRow colSpan={8} noun="events" onClear={table.clearFilters} />}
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
                <td className="log-time">
                  <LogTime timestamp={row.timestamp} />
                </td>
                <td>
                  <PersonCell row={row} onView={() => onView(snapshotOf(row))} />
                </td>
                <td className="log-wrap">
                  <div className="behavior-list">
                    {behaviorDurations(row).map(({ behavior, seconds }) => (
                      <span key={behavior} className="behavior-badge">
                        {behaviorLabel(behavior)}
                        {seconds !== undefined && <span className="behavior-time">{seconds.toFixed(1)}s</span>}
                      </span>
                    ))}
                  </div>
                  {row.meta?.reason &&
                    // Skip a reason the badges already name.
                    !behaviorLabel(row.behavior).toLowerCase().includes(behaviorLabel(row.meta.reason).toLowerCase()) && (
                      <div className="behavior-reason">Reason: {behaviorLabel(row.meta.reason)}</div>
                    )}
                </td>
                <td>
                  <ConfidenceMeter value={row.confidence} />
                  {!!row.suspicious_score && <div className="muted small">Score {row.suspicious_score}</div>}
                </td>
                <td className="event-links">
                  {fileUrl(row.snapshot_url) && (
                    <button
                      type="button"
                      className="thumb-btn"
                      data-tooltip="View snapshot"
                      aria-label="View snapshot"
                      onClick={() => onView(snapshotOf(row))}
                    >
                      <img src={fileUrl(row.snapshot_url)} alt="snapshot" />
                    </button>
                  )}
                  {fileUrl(row.clip_url) && (
                    <button
                      type="button"
                      className="icon-btn"
                      data-tooltip="Play clip"
                      aria-label="Play clip"
                      onClick={() => onView(clipOf(row))}
                    >
                      <Icon name="film" size={16} />
                    </button>
                  )}
                  {!fileUrl(row.snapshot_url) && !fileUrl(row.clip_url) && <span className="muted">—</span>}
                </td>
                <td>
                  <EventVerdict row={row} verdicts={verdicts} />
                </td>
                <td>
                  {row.id && (
                    <button
                      type="button"
                      className="icon-btn danger"
                      data-tooltip="Delete event"
                      aria-label="Delete event"
                      onClick={() => onDelete(row)}
                    >
                      <Icon name="trash" size={16} />
                    </button>
                  )}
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
