import type { Verdict } from "../types";
import { Icon } from "./Icon";

/** The ✓/✗ pair asking whether one detection was right. Clicking the chosen one again takes it back. */
export function VerdictButtons({
  value,
  subject,
  onPick,
}: {
  value?: Verdict | null;
  subject: string; // for screen readers, e.g. "Phone use by Seat 3"
  onPick: (verdict: Verdict | null) => void;
}) {
  return (
    <span className="verdict-cell">
      {(["correct", "wrong"] as const).map((v) => (
        <button
          key={v}
          type="button"
          className={`verdict-btn ${v}`}
          data-tooltip={value === v ? "Click again to undo" : v === "correct" ? "Detected correctly" : "Wrong detection"}
          aria-pressed={value === v}
          aria-label={`Mark ${subject} as ${v}`}
          onClick={() => onPick(value === v ? null : v)}
        >
          <Icon name={v === "correct" ? "check" : "x"} size={16} />
        </button>
      ))}
    </span>
  );
}
