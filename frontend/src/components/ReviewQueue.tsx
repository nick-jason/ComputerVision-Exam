import { useEffect, useState } from "react";
import { fileUrl } from "../api";
import type { EventVerdicts } from "../hooks/useEventVerdicts";
import { HIGH_SCORE } from "../lib/dashboard";
import { clipOf, snapshotOf, verdictOf, type MediaItem } from "../lib/events";
import { behaviorLabel } from "../lib/behaviors";
import { formatEventTime } from "../lib/format";
import { who } from "../lib/seats";
import type { EventRow, Verdict } from "../types";
import { BehaviorList } from "./BehaviorList";
import { Icon } from "./Icon";
import { StateView } from "./StateView";

const UP_NEXT = 5;

/** High-score events without a ✓/✗ yet: one to judge now, and the ones after it. */
export function ReviewQueue({
  events,
  verdicts,
  onView,
}: {
  /** High-score events of the period, highest first. */
  events: EventRow[];
  verdicts: EventVerdicts;
  onView: (item: MediaItem | null) => void;
}) {
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [last, setLast] = useState<{ id: string; verdict: Verdict } | null>(null);
  const [brokenUrl, setBrokenUrl] = useState<string | null>(null);

  const queue = events.filter((row) => row.id && !verdictOf(row, verdicts.given));
  const current = queue.find((row) => row.id === currentId) ?? queue[0];
  const showing = current?.id ?? null;
  // Stay on this event until it is answered, so a refresh never swaps it under the pointer.
  useEffect(() => setCurrentId(showing), [showing]);

  function answer(id: string, verdict: Verdict): void {
    verdicts.rate(id, verdict);
    setLast({ id, verdict });
  }

  // Gone again if the save failed: the event is then back in the queue.
  const undoable = last && verdicts.given[last.id] === last.verdict ? last : null;
  const footer = (
    <>
      {verdicts.error && (
        <p className="setup-message is-error" role="alert">
          {verdicts.error}
        </p>
      )}
      {undoable && (
        <p className="review-undo" role="status">
          Marked as {undoable.verdict}.
          <button
            type="button"
            className="link-btn"
            onClick={() => {
              verdicts.rate(undoable.id, null);
              setCurrentId(undoable.id);
              setLast(null);
            }}
          >
            Undo
          </button>
        </p>
      )}
    </>
  );

  if (!current?.id) {
    return (
      <>
        <StateView
          kind="empty"
          bare
          icon="check"
          title={events.length > 0 ? "Everything is checked" : "Nothing to review"}
          description={
            events.length > 0
              ? `You checked ${events.length === 1 ? "the only event" : `all ${events.length} events`} that scored ${HIGH_SCORE} or more in this period.`
              : `No event scored ${HIGH_SCORE} or more in this period.`
          }
        />
        {footer}
      </>
    );
  }

  const id = current.id;
  const snapshot = fileUrl(current.snapshot_url);
  const clip = clipOf(current);
  const picture = snapshotOf(current);
  const next = queue.filter((row) => row !== current);

  return (
    <>
      <div className="review">
        <div className="review-now">
          {snapshot && snapshot !== brokenUrl ? (
            <button type="button" className="review-shot" aria-label="View snapshot" onClick={() => onView(picture)}>
              <img src={snapshot} alt={`Snapshot of ${behaviorLabel(current.behavior)}`} onError={() => setBrokenUrl(snapshot)} />
            </button>
          ) : (
            <span className="review-shot is-empty">
              <Icon name="image" size={22} />
              No snapshot available
            </span>
          )}
          <div className="review-about">
            <div className="review-who">
              <strong>{current.meta?.seat ?? `Person #${current.track_id}`}</strong>
              <span>{formatEventTime(current.timestamp)}</span>
            </div>
            <p className="review-score">
              {current.suspicious_score}
              <small>/100</small>
            </p>
          </div>
          <BehaviorList event={current} />
          <div className="review-actions">
            {clip && (
              <button type="button" className="secondary-btn" onClick={() => onView(clip)}>
                <Icon name="play" size={16} />
                Play clip
              </button>
            )}
            <button type="button" className="review-btn is-correct" onClick={() => answer(id, "correct")}>
              <Icon name="check" size={16} />
              Correct
            </button>
            <button type="button" className="review-btn is-wrong" onClick={() => answer(id, "wrong")}>
              <Icon name="x" size={16} />
              Wrong
            </button>
          </div>
        </div>
        <div className="review-next">
          <h4>Up next</h4>
          {next.length === 0 ? (
            <p className="tile-note">This is the last one.</p>
          ) : (
            <ul>
              {next.slice(0, UP_NEXT).map((row) => (
                <li key={row.id}>
                  <button type="button" onClick={() => setCurrentId(row.id ?? null)}>
                    <span className="review-row-score" aria-label={`Score ${row.suspicious_score}`}>
                      {row.suspicious_score}
                    </span>
                    <span className="review-row-text">
                      <strong>{behaviorLabel(row.behavior)}</strong>
                      <span>
                        {who(row)} · {formatEventTime(row.timestamp)}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {next.length > UP_NEXT && <p className="tile-note">+{next.length - UP_NEXT} more</p>}
        </div>
      </div>
      {footer}
    </>
  );
}
