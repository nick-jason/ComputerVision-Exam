import { behaviorLabel, durationLines } from "../lib/behaviors";
import { who } from "../lib/seats";
import type { AnalysisEvent } from "../types";

export function Timeline({ events }: { events: AnalysisEvent[]; totalS?: number }) {
  return (
    <div className="log-table-wrap">
      <table className="log-table">
        <thead>
          <tr>
            <th>Time</th>
            <th>Behavior</th>
            <th>Person</th>
            <th>Duration</th>
          </tr>
        </thead>
        <tbody>
          {events.map((e, i) => (
            <tr key={`${e.timestamp}-${e.behavior}-${i}`}>
              <td className="log-time">{e.timestamp.split("T")[1] ?? e.timestamp}</td>
              <td>
                <span className="behavior-badge">{behaviorLabel(e.behavior)}</span>
              </td>
              <td>{who(e)}</td>
              <td>
                {durationLines(e).map((line) => (
                  <div key={line}>{line}</div>
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
