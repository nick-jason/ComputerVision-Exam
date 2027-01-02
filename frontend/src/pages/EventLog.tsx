import { useEffect, useState, type ReactNode } from "react";
import { deleteAnalysis, deleteEvent, fetchAnalysisJobs, fetchEvents } from "../api";
import { EventsTable } from "../components/EventsTable";
import { Icon } from "../components/Icon";
import { ConfirmDialog } from "../components/Modal";
import { EventsTableSkeleton, VideosTableSkeleton } from "../components/Skeleton";
import { StateView } from "../components/StateView";
import { VideosTable } from "../components/VideosTable";
import type { EventVerdicts } from "../hooks/useEventVerdicts";
import { useRowDeletion } from "../hooks/useRowDeletion";
import { behaviorLabel } from "../lib/behaviors";
import type { MediaItem } from "../lib/events";
import type { AnalysisJob, EventRow } from "../types";

type LogTab = "events" | "videos";

interface ConfirmRequest {
  title: string;
  message: ReactNode;
  run: () => void;
}

/** Owner's saved history: live events and analyzed videos, one tab each. */
export default function EventLog({
  active,
  verdicts,
  onView,
  onDeleted,
}: {
  active: boolean;
  verdicts: EventVerdicts;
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
  const analyzedVideos = jobs.filter((job) => job.output_storage_path && job.status === "done");
  const eventRows = useRowDeletion({
    ids: allEvents.flatMap((e) => (e.id ? [e.id] : [])),
    noun: "events",
    deleteRow: deleteEvent,
    onDeleted: (ids) => {
      onDeleted(ids);
      setAllEvents((prev) => prev.filter((e) => !e.id || !ids.has(e.id)));
    },
  });
  const videoRows = useRowDeletion({
    ids: analyzedVideos.map((job) => job.id),
    noun: "videos",
    deleteRow: deleteAnalysis,
    onDeleted: (ids) => setJobs((prev) => prev.filter((job) => !ids.has(job.id))),
  });
  const current = logTab === "events" ? eventRows : videoRows;
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null);

  // Load on open, then poll every 3s while the page is visible.
  useEffect(() => {
    if (!active) return;
    void loadAllEvents();
    const timer = window.setInterval(() => void loadAllEvents(), 3000);
    return () => window.clearInterval(timer);
  }, [active]);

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

  function confirmDeleteEvent(row: EventRow): void {
    const { id } = row;
    if (!id) return;
    setConfirm({
      title: "Delete event?",
      message: (
        <>
          Are you sure you want to delete <strong>{behaviorLabel(row.behavior)}</strong> by{" "}
          <strong>{row.meta?.seat ?? `Person #${row.track_id}`}</strong>? Its snapshot and clip will also be deleted. This
          action cannot be undone.
        </>
      ),
      run: () => void eventRows.remove([id]),
    });
  }

  function confirmDeleteVideo(job: AnalysisJob): void {
    setConfirm({
      title: "Delete video?",
      message: (
        <>
          Are you sure you want to delete <strong>{job.filename}</strong>? Its results and events will also be deleted, here and
          in Analysis Results. This action cannot be undone.
        </>
      ),
      run: () => void videoRows.remove([job.id]),
    });
  }

  function confirmDeleteSelected(): void {
    const { remove } = current;
    const ids = [...current.selected];
    const n = ids.length;
    const noun = `${logTab === "events" ? "event" : "video"}${n === 1 ? "" : "s"}`;
    setConfirm({
      title: `Delete ${n} ${noun}?`,
      message: (
        <>
          Are you sure you want to delete <strong>{n} selected {noun}</strong>?{" "}
          {logTab === "events"
            ? "Their snapshots and clips will also be deleted."
            : "Their results and events will also be deleted, here and in Analysis Results."}{" "}
          This action cannot be undone.
        </>
      ),
      run: () => void remove(ids),
    });
  }

  const logTabs: { id: LogTab; label: string; icon: "bell" | "film" }[] = [
    { id: "events", label: "Live events", icon: "bell" },
    { id: "videos", label: "Analyzed videos", icon: "film" },
  ];

  return (
    <>
      <section
        className="events-panel logs-page"
        style={{ display: active ? "block" : "none" }}
      >
        <div className="logs-head">
          <h2>Event log</h2>
          {current.selected.size > 0 && (
            <div className="events-actions">
              <span className="logs-selected" role="status">{current.selected.size} selected</span>
              <button type="button" className="secondary-btn tone tone-slate" disabled={current.deleting} onClick={() => current.setSelected(new Set())}>
                Clear
              </button>
              <button type="button" className="danger-btn" disabled={current.deleting} onClick={confirmDeleteSelected}>
                <Icon name="trash" size={16} />
                {current.deleting ? "Deleting…" : "Delete selected"}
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
            </button>
          ))}
        </div>
        <div role="tabpanel" id="logs-panel-events" aria-labelledby="logs-tab-events" hidden={logTab !== "events"}>
        {/* Delete failures (single / bulk). */}
        {eventRows.error && <p className="error">{eventRows.error}</p>}
        {verdicts.error && <p className="error">{verdicts.error}</p>}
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
            selectedIds={eventRows.selected}
            onSelect={eventRows.setSelected}
            onDelete={confirmDeleteEvent}
            verdicts={verdicts}
            onView={onView}
          />
        )}
        </div>
        <div role="tabpanel" id="logs-panel-videos" aria-labelledby="logs-tab-videos" hidden={logTab !== "videos"}>
          {videoRows.error && <p className="error">{videoRows.error}</p>}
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
            <VideosTable
              videos={analyzedVideos}
              selectedIds={videoRows.selected}
              onSelect={videoRows.setSelected}
              onDelete={confirmDeleteVideo}
              onView={onView}
            />
          )}
        </div>
      </section>
      {confirm && (
        <ConfirmDialog
          title={confirm.title}
          message={confirm.message}
          confirmLabel="Yes, delete"
          onConfirm={() => {
            setConfirm(null);
            confirm.run();
          }}
          onClose={() => setConfirm(null)}
        />
      )}
    </>
  );
}
