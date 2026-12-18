import { behaviorLabel } from "../lib/behaviors";
import type { AnalysisEvent } from "../types";

export function Timeline({ events }: { events: AnalysisEvent[]; totalS?: number }) {
  return (
    <div className="log-table-wrap">
      <table className="log-table">
        <thead>
          <tr>
            <th>Time</th>
            <th>Behavior</th>
            <th>Track</th>
            <th>Duration</th>
          </tr>
        </thead>
        <tbody>
          {events.map((e, i) => (
            <tr key={`${e.timestamp}-${e.behavior}-${i}`}>
              <td className="log-time">{e.timestamp.split("T")[1] ?? e.timestamp}</td>
              <td>
                <span className="behavior-badge">{behaviorLabel(e.behavior)}</span>
                {e.suspicious && <span className="flag-badge">Suspicious</span>}
              </td>
              <td>#{e.track_id}</td>
              <td>{e.duration_s.toFixed(1)} s</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
