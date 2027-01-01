import type { Dispatch, SetStateAction } from "react";
import { fileUrl } from "../api";
import { useLogTable, type LogTableColumns } from "../hooks/useLogTable";
import { behaviorLabel, durationLines } from "../lib/behaviors";
import { clipOf, snapshotOf, type MediaItem } from "../lib/events";
import { formatEventTime } from "../lib/format";
import { who } from "../lib/seats";
import type { EventRow } from "../types";
import { ConfidenceMeter } from "./ConfidenceMeter";
import { HeaderFilter } from "./HeaderFilter";
import { Icon } from "./Icon";
import { LogTime, NoMatchesRow, SelectAllBox, SelectBox } from "./LogTableParts";
import { Pagination } from "./Pagination";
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
  onView,
}: {
  events: EventRow[];
  selectedIds: Set<string>;
  onSelect: Dispatch<SetStateAction<Set<string>>>;
  onDelete: (row: EventRow) => void;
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
              <th className="th-filter">
                <HeaderFilter label="Behavior" allLabel="All behaviors" {...table.behaviorFilter} />
              </th>
              <th>Track</th>
              <th>Duration</th>
              <th>Confidence</th>
              <th>Suspicious</th>
              <th>Media</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {table.visible.length === 0 && <NoMatchesRow colSpan={9} noun="events" onClear={table.clearFilters} />}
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
                  <span className="behavior-badge" title={behaviorLabel(row.behavior)}>{behaviorLabel(row.behavior)}</span>
                  {row.meta?.reason && <div className="muted small">{behaviorLabel(row.meta.reason)}</div>}
                </td>
                <td>{who(row)}</td>
                <td>
                  {durationLines(row).map((line) => (
                    <div key={line}>{line}</div>
                  ))}
                </td>
                <td>
                  <ConfidenceMeter value={row.confidence} />
                </td>
                <td>{row.suspicious_score ?? "—"}</td>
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
                      className="link-btn tone tone-violet"
                      data-tooltip="Play clip"
                      onClick={() => onView(clipOf(row))}
                    >
                      <Icon name="film" size={16} />
                      Clip
                    </button>
                  )}
                  {!fileUrl(row.snapshot_url) && !fileUrl(row.clip_url) && <span className="muted">—</span>}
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
