import { useMemo } from "react";
import { behaviorLabel } from "../lib/behaviors";
import { formatClock, formatLogTime } from "../lib/format";
import { who } from "../lib/seats";
import type { AnalysisEvent, GivenVerdicts, Verdict } from "../types";
import { BehaviorList } from "./BehaviorList";
import { Icon } from "./Icon";
import { VerdictButtons } from "./VerdictButtons";

/** Where an event is in the video, in seconds. Null for old results that did not save it. */
function spanOf(event: AnalysisEvent): { start: number; end: number } | null {
  const middle = event.meta?.video_s; // the server saves the middle of the event
  if (middle === undefined) return null;
  const length = event.ended_at ? (Date.parse(event.ended_at) - Date.parse(event.timestamp)) / 1000 : 0;
  const half = length > 0 ? length / 2 : 0;
  return { start: Math.max(0, middle - half), end: middle + half };
}

/** Everything detected in a video, in order. Clicking a time plays the video from there. */
export function ResultEvents({
  events,
  position,
  onSeek,
  verdicts,
  onVerdict,
}: {
  events: AnalysisEvent[];
  /** Where the video is now; the events happening there are highlighted. */
  position: number | null;
  onSeek?: (seconds: number) => void; // omitted: no video to play
  verdicts: GivenVerdicts;
  onVerdict?: (index: number, verdict: Verdict | null) => void; // omitted: no feedback buttons
}) {
  // `index` is the event's place in the server's list, which feedback refers to.
  const rows = useMemo(
    () =>
      events
        .map((event, index) => ({ event, index, span: spanOf(event) }))
        .sort((a, b) =>
          a.span && b.span ? a.span.start - b.span.start : Date.parse(a.event.timestamp) - Date.parse(b.event.timestamp),
        ),
    [events],
  );

  return (
    <ul className="result-events">
      {rows.map(({ event, index, span }) => {
        const now = span !== null && position !== null && position >= span.start && position <= span.end;
        return (
          <li key={index} className={now ? "is-now" : undefined}>
            {span && onSeek ? (
              <button
                type="button"
                className="result-seek"
                aria-label={`Play from ${formatClock(span.start)}`}
                onClick={() => onSeek(span.start)}
              >
                <Icon name="play" size={12} />
                {formatClock(span.start)}
              </button>
            ) : (
              <span className="result-time">{span ? formatClock(span.start) : formatLogTime(event.timestamp).time}</span>
            )}
            <div className="result-what">
              <strong>{event.meta?.seat ?? `Person #${event.track_id}`}</strong>
              <BehaviorList event={event} />
            </div>
            {onVerdict && (
              <VerdictButtons
                value={verdicts[index]}
                subject={`${behaviorLabel(event.behavior)} by ${who(event)}`}
                onPick={(v) => onVerdict(index, v)}
              />
            )}
          </li>
        );
      })}
    </ul>
  );
}
