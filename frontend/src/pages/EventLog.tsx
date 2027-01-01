import { useEffect, useState } from "react";
import { deleteEvent, fetchAnalysisJobs, fetchEvents } from "../api";
import { EventsTable } from "../components/EventsTable";
import { Icon } from "../components/Icon";
import { ConfirmDialog } from "../components/Modal";
import { EventsTableSkeleton, VideosTableSkeleton } from "../components/Skeleton";
import { StateView } from "../components/StateView";
import { VideosTable } from "../components/VideosTable";
import { behaviorLabel } from "../lib/behaviors";
import type { MediaItem } from "../lib/events";
import { who } from "../lib/seats";
import type { AnalysisJob, EventRow } from "../types";

type LogTab = "events" | "videos";

/** Owner's saved history: live events and analyzed videos, one tab each. */
export default function EventLog({
  active,
  onView,
  onDeleted,
}: {
  active: boolean;
  onView: (item: MediaItem | null) => void;
  /** Lets other lists drop the deleted rows right away. */
  onDeleted: (ids: Set<string>) => void;
}) {
  const [allEvents, setAllEvents] = useState<EventRow[]>([]);
  // Event Log fetch: "loading" until the first answer, "error" only if it never
  // loaded. A failed background refresh keeps "ready" and sets logError.
  const [logStatus, setLogStatus] = useState<"loading" | "ready" | "error">("loading");
  const [logError, setLogError] = useState<string | null>(null);
  const [jobs, setJobs] = useState<AnalysisJob[]>([]);
  // Same meaning as logStatus, for the "Analyzed videos" tab.
  const [jobsStatus, setJobsStatus] = useState<"loading" | "ready" | "error">("loading");
  const [logTab, setLogTab] = useState<LogTab>("events");
  const [deleteTarget, setDeleteTarget] = useState<EventRow | null>(null);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  const [bulkDeleteOpen, setBulkDeleteOpen] = useState(false);
  const [bulkDeleting, setBulkDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  // Load on open, then poll every 3s while the page is visible.
  useEffect(() => {
    if (!active) return;
    void loadAllEvents();
    const timer = window.setInterval(() => void loadAllEvents(), 3000);
    return () => window.clearInterval(timer);
  }, [active]);

  // Drop selections for events that disappeared (deleted elsewhere / polling).
  useEffect(() => {
    setSelectedIds((prev) => {
      if (prev.size === 0) return prev;
      const alive = new Set(allEvents.map((e) => e.id).filter(Boolean) as string[]);
      const next = new Set([...prev].filter((id) => alive.has(id)));
      return next.size === prev.size ? prev : next;
    });
  }, [allEvents]);

  async function loadAllEvents(): Promise<void> {
    fetchAnalysisJobs()
      .then((rows) => {
        setJobs(rows);
        setJobsStatus("ready");
      })
      .catch(() => setJobsStatus((prev) => (prev === "ready" ? "ready" : "error")));
    try {
      setAllEvents(await fetchEvents(500));
      setLogStatus("ready");
      setLogError(null);
    } catch (err) {
      setLogError(err instanceof Error ? err.message : "Could not load events");
      setLogStatus((prev) => (prev === "ready" ? "ready" : "error"));
    }
  }

  function retryLoadLog(): void {
    if (logStatus === "error") setLogStatus("loading");
    if (jobsStatus === "error") setJobsStatus("loading");
    void loadAllEvents();
  }

  async function doDeleteSelected(ids: string[]): Promise<void> {
    setBulkDeleting(true);
    const deleted = new Set<string>();
    let failed = 0;
    // No bulk endpoint: delete a few at a time so a big selection doesn't flood the server.
    for (let i = 0; i < ids.length; i += 5) {
      const batch = ids.slice(i, i + 5);
      const results = await Promise.allSettled(batch.map((id) => deleteEvent(id)));
      results.forEach((r, j) => (r.status === "fulfilled" ? deleted.add(batch[j]) : (failed += 1)));
    }
    onDeleted(deleted);
    setAllEvents((prev) => prev.filter((e) => !e.id || !deleted.has(e.id)));
    setSelectedIds((prev) => new Set([...prev].filter((id) => !deleted.has(id))));
    setDeleteError(failed ? `Could not delete ${failed} of ${ids.length} selected events.` : null);
    setBulkDeleting(false);
  }

  async function doDeleteOne(row: EventRow): Promise<void> {
    if (!row.id) return;
    try {
      await deleteEvent(row.id);
      onDeleted(new Set([row.id]));
      setAllEvents((prev) => prev.filter((e) => e.id !== row.id));
      setDeleteError(null);
    } catch (err) {
      setDeleteError(err instanceof Error ? err.message : "Could not delete this event");
    }
  }

  const analyzedVideos = jobs.filter((job) => job.output_storage_path && job.status === "done");
  const logTabs: { id: LogTab; label: string; icon: "bell" | "film"; count: number | null }[] = [
    { id: "events", label: "Live events", icon: "bell", count: logStatus === "ready" ? allEvents.length : null },
    { id: "videos", label: "Analyzed videos", icon: "film", count: jobsStatus === "ready" ? analyzedVideos.length : null },
  ];

  return (
    <>
      <section
        className="events-panel logs-page"
        style={{ display: active ? "block" : "none" }}
      >
        <div className="logs-head">
          <h2>Event log</h2>
          {logTab === "events" && selectedIds.size > 0 && (
            <div className="events-actions">
              <span className="logs-selected" role="status">{selectedIds.size} selected</span>
              <button type="button" className="secondary-btn tone tone-slate" disabled={bulkDeleting} onClick={() => setSelectedIds(new Set())}>
                Clear
              </button>
              <button type="button" className="danger-btn" disabled={bulkDeleting} onClick={() => setBulkDeleteOpen(true)}>
                <Icon name="trash" size={16} />
                {bulkDeleting ? "Deleting…" : "Delete selected"}
              </button>
            </div>
          )}
        </div>
        <div
          className="logs-tabs"
          role="tablist"
          aria-label="Event log sections"
          onKeyDown={(e) => {
            if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
            const next: LogTab = logTab === "events" ? "videos" : "events";
            setLogTab(next);
            document.getElementById(`logs-tab-${next}`)?.focus();
          }}
        >
          {logTabs.map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              id={`logs-tab-${tab.id}`}
              className="logs-tab"
              aria-selected={logTab === tab.id}
              aria-controls={`logs-panel-${tab.id}`}
              tabIndex={logTab === tab.id ? 0 : -1}
              onClick={() => setLogTab(tab.id)}
            >
              <Icon name={tab.icon} size={16} />
              {tab.label}
              {tab.count !== null && <span className="logs-tab-count">{tab.count}</span>}
            </button>
          ))}
        </div>
        <div role="tabpanel" id="logs-panel-events" aria-labelledby="logs-tab-events" hidden={logTab !== "events"}>
        {/* Delete failures (single / bulk). */}
        {deleteError && <p className="error">{deleteError}</p>}
        {logStatus === "ready" && logError && (
          <p className="state-stale" role="status">
            <Icon name="info" size={16} />
            Couldn't refresh the log. Showing the last loaded events.
            <button type="button" className="link-btn" onClick={retryLoadLog}>
              Try again
            </button>
          </p>
        )}
        {logStatus === "loading" ? (
          <EventsTableSkeleton />
        ) : logStatus === "error" ? (
          <StateView
            kind="error"
            title="Couldn't load the event log"
            description={logError ?? "Check that the server is running, then try again."}
            action={
              <button type="button" className="secondary-btn" onClick={retryLoadLog}>
                <Icon name="refresh" size={16} />
                Try again
              </button>
            }
          />
        ) : allEvents.length === 0 ? (
          <StateView
            kind="empty"
            icon="bell"
            title="No saved events yet"
            description="Events are saved here once a behavior is detected. Start analysis on the Live page and trigger one, for example phone use for a few seconds."
            action={
              <button type="button" className="secondary-btn" onClick={() => (window.location.hash = "#/live")}>
                Go to Live
                <Icon name="arrowRight" size={16} />
              </button>
            }
          />
        ) : (
          <EventsTable
            events={allEvents}
            selectedIds={selectedIds}
            onSelect={setSelectedIds}
            onDelete={setDeleteTarget}
            onView={onView}
          />
        )}
        </div>
        <div role="tabpanel" id="logs-panel-videos" aria-labelledby="logs-tab-videos" hidden={logTab !== "videos"}>
          {jobsStatus === "loading" ? (
            <VideosTableSkeleton />
          ) : jobsStatus === "error" ? (
            <StateView
              kind="error"
              title="Couldn't load the analyzed videos"
              description="Check that the server is running, then try again."
              action={
                <button type="button" className="secondary-btn" onClick={retryLoadLog}>
                  <Icon name="refresh" size={16} />
                  Try again
                </button>
              }
            />
          ) : analyzedVideos.length === 0 ? (
            <StateView
              kind="empty"
              icon="film"
              title="No analyzed videos yet"
              description="Upload a recording on the Video Analysis page. It appears here once processing is done."
              action={
                <button type="button" className="secondary-btn" onClick={() => (window.location.hash = "#/analysis")}>
                  Go to Video Analysis
                  <Icon name="arrowRight" size={16} />
                </button>
              }
            />
          ) : (
            <VideosTable videos={analyzedVideos} onView={onView} />
          )}
        </div>
      </section>
      {deleteTarget && (
        <ConfirmDialog
          title="Delete this event?"
          message={`Permanently delete this ${behaviorLabel(deleteTarget.behavior)} log (${who(deleteTarget)})? Its snapshot/clip files will also be deleted. This cannot be undone.`}
          confirmLabel="Delete event"
          onConfirm={() => {
            const row = deleteTarget;
            setDeleteTarget(null);
            void doDeleteOne(row);
          }}
          onClose={() => setDeleteTarget(null)}
        />
      )}
      {bulkDeleteOpen && (
        <ConfirmDialog
          title={`Delete ${selectedIds.size} selected ${selectedIds.size === 1 ? "event" : "events"}?`}
          message={`Permanently delete the ${selectedIds.size} selected event ${selectedIds.size === 1 ? "log" : "logs"}? Their snapshot/clip files will also be deleted. This cannot be undone.`}
          confirmLabel="Delete selected"
          onConfirm={() => {
            const ids = [...selectedIds];
            setBulkDeleteOpen(false);
            void doDeleteSelected(ids);
          }}
          onClose={() => setBulkDeleteOpen(false)}
        />
      )}
    </>
  );
}
