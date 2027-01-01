import type { Verdict } from "../types";

/** The ✓/✗ pair asking whether one detection was right. */
export function VerdictButtons({
  value,
  subject,
  onPick,
}: {
  value?: Verdict;
  subject: string; // for screen readers, e.g. "Phone use by Seat 3"
  onPick: (verdict: Verdict) => void;
}) {
  return (
    <span className="verdict-cell">
      {(["correct", "wrong"] as const).map((v) => (
        <button
          key={v}
          type="button"
          className={`verdict-btn ${v}`}
          title={v === "correct" ? "Detected correctly" : "Wrong detection"}
          aria-pressed={value === v}
          aria-label={`Mark ${subject} as ${v}`}
          onClick={() => onPick(v)}
        >
          {v === "correct" ? "✓" : "✗"}
        </button>
      ))}
    </span>
  );
}
