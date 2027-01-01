import { useEffect, useState } from "react";
import { fetchAnalysisJobs, fetchEvents } from "../api";
import { EVENT_LIMIT } from "../lib/dashboard";
import type { AnalysisJob, EventRow } from "../types";

const POLL_MS = 10_000;

/** Events and analysis jobs for the dashboard, refreshed while it is open. */
export function useDashboardData(active: boolean) {
  const [data, setData] = useState<{ events: EventRow[]; jobs: AnalysisJob[] } | null>(null);
  const [failed, setFailed] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    const load = () =>
      Promise.all([fetchEvents(EVENT_LIMIT), fetchAnalysisJobs()])
        .then(([events, jobs]) => {
          if (cancelled) return;
          setData({ events, jobs });
          setFailed(false);
        })
        .catch(() => {
          if (!cancelled) setFailed(true);
        });
    void load();
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [active, reloadKey]);

  return {
    data,
    failed,
    retry: () => {
      setFailed(false);
      setReloadKey((k) => k + 1);
    },
  };
}
