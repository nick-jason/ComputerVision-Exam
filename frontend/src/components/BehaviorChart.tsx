import type { CSSProperties } from "react";
import { behaviorLabel } from "../lib/behaviors";
import { axisTicks } from "../lib/dashboard";
import { percent } from "../lib/format";

/** One bar per behavior, longest first. The longest takes the accent (ties share it). Bars and axis are in percent of all events. */
export function BehaviorChart({ rows, events }: { rows: { behavior: string; count: number }[]; events: number }) {
  const max = Math.max(...rows.map((r) => r.count));
  const ticks = axisTicks((max / events) * 100);
  const top = ticks[ticks.length - 1];
  return (
    <div className="hbar-chart" style={{ "--hbar-steps": ticks.length - 1, "--hbar-rows": rows.length } as CSSProperties}>
      <ul>
        {rows.map(({ behavior, count }) => (
          <li key={behavior} data-tooltip={`${behaviorLabel(behavior)}: ${count} of ${events} ${events === 1 ? "event" : "events"}`}>
            <span className="hbar-name">{behaviorLabel(behavior)}</span>
            <span className="hbar-track">
              <span className={count === max ? "hbar is-peak" : "hbar"} style={{ width: `${(count / events / top) * 10000}%` }} />
              <strong>{percent(count, events)}</strong>
            </span>
          </li>
        ))}
      </ul>
      <div className="hbar-axis" aria-hidden="true">
        {ticks.map((tick) => (
          <span key={tick} style={{ left: `${(tick / top) * 100}%` }}>
            {tick}%
          </span>
        ))}
      </div>
    </div>
  );
}
