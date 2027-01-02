import type { EventVerdicts } from "../hooks/useEventVerdicts";
import { behaviorLabel } from "../lib/behaviors";
import { verdictOf } from "../lib/events";
import { who } from "../lib/seats";
import type { EventRow } from "../types";
import { VerdictButtons } from "./VerdictButtons";

/** ✓/✗ for one saved event. Rows without an id cannot be rated. */
export function EventVerdict({ row, verdicts, labelled }: { row: EventRow; verdicts: EventVerdicts; labelled?: boolean }) {
  const { id } = row;
  if (!id) return null;
  return (
    <VerdictButtons
      value={verdictOf(row, verdicts.given)}
      subject={`${behaviorLabel(row.behavior)} by ${who(row)}`}
      labelled={labelled}
      onPick={(verdict) => verdicts.rate(id, verdict)}
    />
  );
}
