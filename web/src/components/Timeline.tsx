import { behaviorLabel } from "../lib/behaviors";
import type { AnalysisEvent } from "../types";

export function Timeline({ events }: { events: AnalysisEvent[]; totalS?: number }) {
  return (
    <div className="log-table-wrap">
      <table className="log-table">
        <thead>
          <tr>
            <th>Waktu</th>
            <th>Perilaku</th>
            <th>Track</th>
            <th>Durasi</th>
          </tr>
        </thead>
        <tbody>
          {events.map((e, i) => (
            <tr key={`${e.timestamp}-${e.behavior}-${i}`}>
              <td className="log-time">{e.timestamp.split("T")[1] ?? e.timestamp}</td>
              <td>
                <span className="behavior-badge">{behaviorLabel(e.behavior)}</span>
              </td>
              <td>#{e.track_id}</td>
              <td>{e.duration_s.toFixed(1)} dtk</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
