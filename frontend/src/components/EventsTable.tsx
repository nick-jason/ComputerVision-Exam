import { useMemo, useState } from "react";
import type { Dispatch, SetStateAction } from "react";
import { fileUrl } from "../api";
import { behaviorLabel, durationLines } from "../lib/behaviors";
import { clipOf, snapshotOf, type MediaItem } from "../lib/events";
import { formatEventTime, formatLogTime } from "../lib/format";
import { who } from "../lib/seats";
import { TIME_FILTER_ALL, inTimeRange, timeBounds, type TimeFilterValue, type TimeSort } from "../lib/timeFilter";
import type { EventRow } from "../types";
import { ConfidenceMeter } from "./ConfidenceMeter";
import { HeaderFilter } from "./HeaderFilter";
import { Icon } from "./Icon";
import { Pagination } from "./Pagination";
import { StateView } from "./StateView";
import { TimeFilter } from "./TimeFilter";

const PAGE_SIZE = 25;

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
  const [behaviorFilter, setBehaviorFilter] = useState("all");
  const [timeFilter, setTimeFilter] = useState<TimeFilterValue>(TIME_FILTER_ALL);
  const [timeSort, setTimeSort] = useState<TimeSort>("newest");
  const [page, setPage] = useState(1);

  const behaviorOptions = useMemo(
    () => Array.from(new Set(events.map((e) => e.behavior))).sort(),
    [events],
  );
  const behaviorCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const e of events) counts[e.behavior] = (counts[e.behavior] ?? 0) + 1;
    return counts;
  }, [events]);
  const behaviorFiltered = useMemo(
    () => (behaviorFilter === "all" ? events : events.filter((row) => row.behavior === behaviorFilter)),
    [events, behaviorFilter],
  );
  // The log refreshes every few seconds, so relative ranges ("last hour") stay current.
  const filteredEvents = useMemo(() => {
    const bounds = timeBounds(timeFilter, Date.now());
    const rows = behaviorFiltered.filter((row) => inTimeRange(row.timestamp, bounds));
    const ms = (ts: string) => new Date(ts).getTime() || 0;
    return rows.sort((a, b) => (timeSort === "newest" ? ms(b.timestamp) - ms(a.timestamp) : ms(a.timestamp) - ms(b.timestamp)));
  }, [behaviorFiltered, timeFilter, timeSort]);
  const pageCount = Math.max(1, Math.ceil(filteredEvents.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount); // deletes can shrink the list under us
  const visibleEvents = filteredEvents.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE);
  const pageSelectableIds = visibleEvents.map((e) => e.id).filter(Boolean) as string[];
  const pageSelectedCount = pageSelectableIds.filter((id) => selectedIds.has(id)).length;
  const filtersActive = behaviorFilter !== "all" || timeFilter.preset !== "all";

  function clearFilters(): void {
    setBehaviorFilter("all");
    setTimeFilter(TIME_FILTER_ALL);
    setPage(1);
  }

  return (
    <>
      <div className="log-table-wrap">
        <table className="log-table events-table">
          <thead>
            <tr>
              <th className="log-select">
                <input
                  type="checkbox"
                  aria-label="Select all events on this page"
                  checked={pageSelectableIds.length > 0 && pageSelectedCount === pageSelectableIds.length}
                  ref={(el) => {
                    if (el) el.indeterminate = pageSelectedCount > 0 && pageSelectedCount < pageSelectableIds.length;
                  }}
                  disabled={pageSelectableIds.length === 0}
                  onChange={(e) => {
                    const on = e.target.checked;
                    onSelect((prev) => {
                      const next = new Set(prev);
                      pageSelectableIds.forEach((id) => (on ? next.add(id) : next.delete(id)));
                      return next;
                    });
                  }}
                />
              </th>
              <th className="th-filter">
                <TimeFilter
                  value={timeFilter}
                  onChange={(v) => {
                    setTimeFilter(v);
                    setPage(1);
                  }}
                  sort={timeSort}
                  onSortChange={(v) => {
                    setTimeSort(v);
                    setPage(1);
                  }}
                  timestamps={behaviorFiltered.map((e) => e.timestamp)}
                />
              </th>
              <th className="th-filter">
                <HeaderFilter
                  label="Behavior"
                  allLabel="All behaviors"
                  allCount={events.length}
                  value={behaviorFilter}
                  options={behaviorOptions.map((b) => ({ value: b, label: behaviorLabel(b), count: behaviorCounts[b] ?? 0 }))}
                  onChange={(v) => {
                    setBehaviorFilter(v);
                    setPage(1);
                  }}
                />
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
            {filteredEvents.length === 0 && (
              <tr>
                <td colSpan={9} className="log-empty">
                  <StateView
                    kind="no-results"
                    size="sm"
                    title="No events match these filters"
                    description="Try a different behavior or time range."
                    action={
                      filtersActive && (
                        <button type="button" className="secondary-btn" onClick={clearFilters}>
                          <Icon name="eraser" size={16} />
                          Clear filters
                        </button>
                      )
                    }
                  />
                </td>
              </tr>
            )}
            {visibleEvents.map((row, index) => (
              <tr
                key={`${row.timestamp}-${row.behavior}-${index}`}
                className={row.id && selectedIds.has(row.id) ? "is-selected" : undefined}
              >
                <td className="log-select">
                  <input
                    type="checkbox"
                    aria-label={`Select ${behaviorLabel(row.behavior)} event at ${formatEventTime(row.timestamp)}`}
                    disabled={!row.id}
                    checked={!!row.id && selectedIds.has(row.id)}
                    onChange={(e) => {
                      const id = row.id;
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
                </td>
                <td className="log-time">
                  <time dateTime={row.timestamp} title={row.timestamp}>
                    <span className="log-time-clock">{formatLogTime(row.timestamp).time}</span>
                    <span className="log-time-date">{formatLogTime(row.timestamp).date}</span>
                  </time>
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
      {filteredEvents.length > 0 && (
        <Pagination label="Event log pages" page={currentPage} pageSize={PAGE_SIZE} total={filteredEvents.length} onPage={setPage} />
      )}
    </>
  );
}
