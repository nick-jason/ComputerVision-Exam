/** Confidence as a small bar + percentage: green ≥80%, amber ≥50%, red below. */
export function ConfidenceMeter({ value }: { value: number }) {
  const pct = Math.round(Math.max(0, Math.min(1, value)) * 100);
  const level = pct >= 80 ? "high" : pct >= 50 ? "mid" : "low";
  return (
    <span className={`conf conf-${level}`} title={`Confidence ${value.toFixed(2)}`}>
      <span className="conf-track" aria-hidden="true">
        <span className="conf-fill" style={{ width: `${pct}%` }} />
      </span>
      <span className="conf-value">{pct}%</span>
    </span>
  );
}
