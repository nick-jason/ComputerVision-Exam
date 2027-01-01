import { behaviorLabel, durationLines } from "../lib/behaviors";
import { who } from "../lib/seats";
import type { AnalysisEvent, Verdict } from "../types";
import { VerdictButtons } from "./VerdictButtons";

export function Timeline({
  events,
  verdicts,
  onVerdict,
}: {
  events: AnalysisEvent[];
  totalS?: number;
  verdicts?: Record<string, Verdict>;
  onVerdict?: (index: number, verdict: Verdict) => void; // omitted: no feedback column
}) {
  return (
    <div className="log-table-wrap">
      <table className="log-table">
        <thead>
          <tr>
            <th>Time</th>
            <th>Behavior</th>
            <th>Person</th>
            <th>Duration</th>
            {onVerdict && <th>Correct?</th>}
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
              {onVerdict && (
                <td>
                  <VerdictButtons
                    value={verdicts?.[i]}
                    subject={`${behaviorLabel(e.behavior)} by ${who(e)}`}
                    onPick={(v) => onVerdict(i, v)}
                  />
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
