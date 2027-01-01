import type { FrameResult } from "../types";

/** Highest suspicious score in the current frame, plus one row per person. */
export function SuspiciousPanel({ frame }: { frame: FrameResult }) {
  const suspiciousLimit = frame.suspicious_threshold ?? 50;
  const suspiciousPeople = (frame.people ?? [])
    .filter((p) => p.track_id !== null)
    .map((p) => ({
      trackId: p.track_id as number,
      name: p.seat ?? `Track #${p.track_id}`,
      score: Math.max(0, Math.min(100, frame.suspicious_scores?.[String(p.track_id)] ?? 0)),
    }));
  const topSuspicious = suspiciousPeople.reduce(
    (top, p) => (p.score > top.score ? p : top),
    { trackId: null as number | null, name: "", score: 0 },
  );
  const suspiciousTone = topSuspicious.score >= suspiciousLimit ? "high" : topSuspicious.score > 0 ? "mid" : "low";

  return (
    <section className="suspicious-panel">
      <div className="suspicious-head">
        <span className="suspicious-label">Suspicious score</span>
        <span className={`suspicious-value ${suspiciousTone}`}>
          {topSuspicious.score}<small>/100</small>
        </span>
      </div>
      <div
        className="suspicious-bar"
        role="progressbar"
        aria-label="Highest suspicious score"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={topSuspicious.score}
      >
        <span className={`suspicious-fill ${suspiciousTone}`} style={{ width: `${topSuspicious.score}%` }} />
      </div>
      {topSuspicious.trackId !== null && (
        <span className="suspicious-caption">
          {topSuspicious.score >= suspiciousLimit ? "Above alert threshold" : "Below alert threshold"}
          {" · "}{topSuspicious.name}
        </span>
      )}
      {suspiciousPeople.length > 1 && (
        <ul className="suspicious-tracks">
          {suspiciousPeople.map((p) => (
            <li key={p.trackId}>
              <span>{p.name}</span>
              <span className={p.score >= suspiciousLimit ? "high" : undefined}>{p.score}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
