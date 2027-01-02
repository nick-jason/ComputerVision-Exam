import { useRef, useState } from "react";
import type { GivenVerdicts, Verdict } from "../types";

/** ✓/✗ answers given in this session. They show at once, and go back if the server refuses them. */
export function useVerdicts(send: (id: string, verdict: Verdict | "none") => Promise<unknown>) {
  const [given, setGiven] = useState<GivenVerdicts>({});
  const [error, setError] = useState<string | null>(null);
  const saved = useRef<GivenVerdicts>({}); // what the server accepted
  const latest = useRef<Record<string, number>>({}); // newest click per event
  const clicks = useRef(0);
  const queue = useRef<Promise<void>>(Promise.resolve());

  function rate(id: string, verdict: Verdict | null): void {
    const click = ++clicks.current;
    latest.current[id] = click;
    setGiven((g) => ({ ...g, [id]: verdict }));
    // One at a time: the server keeps the answer that arrives last.
    queue.current = queue.current.then(async () => {
      try {
        await send(id, verdict ?? "none");
        saved.current[id] = verdict;
        setError(null);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not save feedback");
        if (latest.current[id] !== click) return; // a newer click decides
        setGiven((g) => {
          const next = { ...g };
          if (id in saved.current) next[id] = saved.current[id];
          else delete next[id];
          return next;
        });
      }
    });
  }

  return { given, error, rate };
}
