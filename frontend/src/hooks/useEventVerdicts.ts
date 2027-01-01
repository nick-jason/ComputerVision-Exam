import { useState } from "react";
import { sendEventFeedback } from "../api";
import type { Verdict } from "../types";

/** The owner's ✓/✗ answers on saved events, shared by the Live page and the Event Log. */
export function useEventVerdicts() {
  const [given, setGiven] = useState<Record<string, Verdict>>({}); // shown before the next reload
  const [error, setError] = useState<string | null>(null);

  async function rate(id: string, verdict: Verdict): Promise<void> {
    try {
      await sendEventFeedback(id, verdict);
      setGiven((g) => ({ ...g, [id]: verdict }));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save feedback");
    }
  }

  return { given, error, rate };
}

export type EventVerdicts = ReturnType<typeof useEventVerdicts>;
