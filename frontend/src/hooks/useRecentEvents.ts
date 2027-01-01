import { useEffect, useState } from "react";
import { fetchEvents } from "../api";
import type { EventRow, User } from "../types";

/**
 * The owner's latest saved events for the Live page. Polls every 3s because
 * rows land server-side when an event finishes.
 */
export function useRecentEvents(user: User | null) {
  const [events, setEvents] = useState<EventRow[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function load(silent = false): Promise<void> {
    try {
      setEvents(await fetchEvents(30));
      setLoaded(true);
      setError(null);
    } catch (err) {
      if (!silent) setError(err instanceof Error ? err.message : "Could not load events");
    }
  }

  useEffect(() => {
    if (user?.role !== "owner") return;
    void load();
    const timer = window.setInterval(() => void load(true), 3000);
    return () => window.clearInterval(timer);
  }, [user]);

  /** Drop rows deleted on the Event Log page without waiting for the next poll. */
  function remove(ids: Set<string>): void {
    setEvents((prev) => prev.filter((e) => !e.id || !ids.has(e.id)));
  }

  // An error ends the wait too: the message replaces the placeholder.
  return { events, loading: !loaded && !error, error, load, remove };
}
