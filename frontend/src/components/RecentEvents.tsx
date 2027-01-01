import { fileUrl } from "../api";
import type { EventVerdicts } from "../hooks/useEventVerdicts";
import { behaviorLabel } from "../lib/behaviors";
import { clipOf, eventKey, isNewEvent, snapshotOf, type MediaItem } from "../lib/events";
import { formatEventTime } from "../lib/format";
import type { EventRow } from "../types";
import { EventVerdict } from "./EventVerdict";
import { Icon } from "./Icon";
import { RecentEventsSkeleton } from "./Skeleton";
import { StateView } from "./StateView";

const MAX_ROWS = 8;

/** The owner's latest saved events, beside the live video. */
export function RecentEvents({
  events,
  loading,
  error,
  verdicts,
  viewingKey,
  onView,
}: {
  events: EventRow[];
  loading: boolean;
  error: string | null;
  verdicts: EventVerdicts;
  /** Row whose snapshot or clip is open, so it stays highlighted. */
  viewingKey?: string;
  onView: (item: MediaItem | null) => void;
}) {
  const now = Date.now();
  const shown = events.slice(0, MAX_ROWS);
  const newCount = shown.filter((row) => isNewEvent(row, now)).length;

  return (
    <section className="events-panel">
      <div className="roster-head">
        <span className="roster-title">
          Recent events{!loading && ` (${shown.length})`}
          {newCount > 0 && <span className="roster-new-count">&nbsp;•&nbsp;{newCount} new</span>}
        </span>
        <a className="link-btn" href="#/logs">
          View all <Icon name="arrowRight" size={16} />
        </a>
      </div>
      {error && <p className="error">{error}</p>}
      {verdicts.error && <p className="error">{verdicts.error}</p>}
      {loading ? (
        <RecentEventsSkeleton />
      ) : events.length === 0 ? (
        <StateView
          kind="empty"
          size="sm"
          icon="bell"
          title="No events yet"
          description="Start analysis and trigger a behavior, for example phone use for a few seconds."
        />
      ) : (
        <ul className="roster-list">
          {shown.map((row, index) => {
            const fresh = isNewEvent(row, now);
            const selected = viewingKey === eventKey(row);
            return (
            <li
              key={`${eventKey(row)}-${index}`}
              className={`roster-item${fresh ? " is-new" : ""}${selected ? " selected" : ""}`}
            >
              <div className="roster-text">
                <div className="roster-name">
                  <span className="roster-name-label">{behaviorLabel(row.behavior)}</span>
                  {fresh && <span className="live-chip">New</span>}
                </div>
                <div className={`roster-status-line${fresh ? " is-new" : ""}`}>
                  <span className={`status-dot${fresh ? " pulse" : ""}`} aria-hidden="true" />
                  <span className="status-text">{row.meta?.seat ?? `Track #${row.track_id}`}</span>
                  <span className="status-sep" aria-hidden="true">—</span>
                  <span className="status-meta">
                    {row.duration_s.toFixed(1)}s ·{" "}
                    <time dateTime={row.timestamp} title={row.timestamp}>
                      {formatEventTime(row.timestamp)}
                    </time>
                  </span>
                </div>
              </div>
              <span className="event-actions">
                <EventVerdict row={row} verdicts={verdicts} />
                {fileUrl(row.snapshot_url) && (
                  <button
                    type="button"
                    className="event-icon-btn tone tone-amber"
                    onClick={() => onView(snapshotOf(row))}
                    title="View snapshot"
                    aria-label="View snapshot"
                  >
                    <Icon name="image" size={16} />
                  </button>
                )}
                {fileUrl(row.clip_url) && (
                  <button
                    type="button"
                    className="event-icon-btn tone tone-violet"
                    onClick={() => onView(clipOf(row))}
                    title="Play clip"
                    aria-label="Play clip"
                  >
                    <Icon name="film" size={16} />
                  </button>
                )}
              </span>
            </li>
            );
          })}
        </ul>
      )}
      <div className="roster-note">
        <Icon name="info" size={15} />
        <span>Snapshots and clips are saved to your owner folder. This list refreshes every 3 seconds.</span>
      </div>
    </section>
  );
}
