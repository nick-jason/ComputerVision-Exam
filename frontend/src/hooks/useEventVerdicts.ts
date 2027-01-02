import { sendEventFeedback } from "../api";
import { useVerdicts } from "./useVerdicts";

/** The owner's ✓/✗ answers on saved events, shared by the Live page and the Event Log. */
export function useEventVerdicts() {
  return useVerdicts(sendEventFeedback);
}

export type EventVerdicts = ReturnType<typeof useEventVerdicts>;
