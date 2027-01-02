import { behaviorDurations, behaviorLabel } from "../lib/behaviors";
import type { EventMeta } from "../types";

/** What was detected in one event: a badge with its length per behavior, and the reason if it adds something. */
export function BehaviorList({ event }: { event: { behavior: string; duration_s: number; meta?: EventMeta } }) {
  const reason = event.meta?.reason;
  return (
    <>
      <div className="behavior-list">
        {behaviorDurations(event).map(({ behavior, seconds }) => (
          <span key={behavior} className="behavior-badge">
            {behaviorLabel(behavior)}
            {seconds !== undefined && <span className="behavior-time">{seconds.toFixed(1)}s</span>}
          </span>
        ))}
      </div>
      {reason &&
        // Skip a reason the badges already name.
        !behaviorLabel(event.behavior).toLowerCase().includes(behaviorLabel(reason).toLowerCase()) && (
          <div className="behavior-reason">Reason: {behaviorLabel(reason)}</div>
        )}
    </>
  );
}
