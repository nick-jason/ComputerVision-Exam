import { useEffect, useMemo, useState } from "react";
import {
  cancelAnalysis,
  deleteAnalysis,
  fetchAnalysisJob,
  fetchAnalysisJobs,
} from "../api";
import { ConfirmDialog } from "../components/Modal";
import { Icon } from "../components/Icon";
import { ResultsSkeleton } from "../components/Skeleton";
import { StateView } from "../components/StateView";
import { JobDetail, STATUS_LABEL, StatusBadge, active, when } from "../components/JobDetail";
import type { AnalysisJob } from "../types";

// Deep link from the Analysis page: #/results/<job-id> opens that job expanded.
function jobIdFromHash(): string | null {
  const match = window.location.hash.match(/^#\/results\/(.+)$/);
  return match ? decodeURIComponent(match[1]) : null;
}

export default function Results() {
  const [jobs, setJobs] = useState<AnalysisJob[]>([]);
  const [loaded, setLoaded] = useState(false);
  // True when the very first list load failed (nothing to show yet).
  const [loadFailed, setLoadFailed] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("all");
  const [selected, setSelected] = useState<AnalysisJob | null>(null);
  const [scrollToId, setScrollToId] = useState<string | null>(null);
  const [cancelTarget, setCancelTarget] = useState<AnalysisJob | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<null | { kind: "one"; job: AnalysisJob } | { kind: "many" }>(null);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const selectedId = selected?.id;
  const selectedActive = selected ? active(selected) : false;

  useEffect(() => {
    const tick = () => {
      fetchAnalysisJobs()
        .then((j) => {
          setJobs(j);
          setLoaded(true);
          setLoadFailed(false);
        })
        .catch(() => setLoadFailed(true));
      if (selectedId && selectedActive) {
        fetchAnalysisJob(selectedId)
          .then(setSelected)
          .catch(() => undefined);
      }
    };
    tick();
    const timer = window.setInterval(tick, 3000);
    return () => window.clearInterval(timer);
  }, [selectedId, selectedActive, reloadKey]);

  // Open the job named in the hash (#/results/<id>, linked from Analysis > View).
  useEffect(() => {
    const openFromHash = () => {
      const id = jobIdFromHash();
      if (!id) return;
      setSearch("");
      setStatus("all");
      fetchAnalysisJob(id)
        .then((job) => {
          setSelected(job);
          setScrollToId(job.id);
        })
        .catch(() => setError("Could not load this job"));
    };
    openFromHash();
    window.addEventListener("hashchange", openFromHash);
    return () => window.removeEventListener("hashchange", openFromHash);
  }, []);

  useEffect(() => {
    if (scrollToId && selected?.id === scrollToId) {
      document.getElementById(`job-detail-${scrollToId}`)?.scrollIntoView({ block: "start" });
      setScrollToId(null);
    }
  }, [scrollToId, selected]);

  const visible = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return jobs.filter(
      (j) =>
        (status === "all" || j.status === status) &&
        (!needle || j.filename.toLowerCase().includes(needle)),
    );
  }, [jobs, search, status]);

  // Only finished jobs can be deleted; running ones must be cancelled first.
  const deletable = visible.filter((j) => !active(j)).map((j) => j.id);
  const selectedIds = deletable.filter((id) => checked.has(id));
  const allChecked = deletable.length > 0 && selectedIds.length === deletable.length;

  const toggle = (id: string) =>
    setChecked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const toggleAll = () => setChecked(allChecked ? new Set() : new Set(deletable));

  async function doDelete(): Promise<void> {
    const target = deleteTarget;
    setDeleteTarget(null);
    if (!target) return;
    const ids = target.kind === "one" ? [target.job.id] : selectedIds;
    setBusy(true);
    try {
      const results = await Promise.allSettled(ids.map((id) => deleteAnalysis(id)));
      const failed = results.filter((r) => r.status === "rejected").length;
      setError(failed ? `${failed} of ${ids.length} analyses could not be deleted.` : null);
      if (selected && ids.includes(selected.id)) setSelected(null);
      setChecked(new Set());
      setJobs(await fetchAnalysisJobs());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete");
    } finally {
      setBusy(false);
    }
  }

  async function doCancel(job: AnalysisJob): Promise<void> {
    try {
      const updated = await cancelAnalysis(job.id);
      if (selected?.id === job.id) setSelected(updated);
      setJobs(await fetchAnalysisJobs());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not cancel this job");
    }
  }

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const j of jobs) c[j.status] = (c[j.status] ?? 0) + 1;
    return c;
  }, [jobs]);

  async function open(job: AnalysisJob): Promise<void> {
    if (selected?.id === job.id) {
      setSelected(null);
      return;
    }
    try {
      setSelected(await fetchAnalysisJob(job.id));
      setError(null);
    } catch {
      setError("Could not load this job");
    }
  }

  // Nothing to search or filter yet: hide the toolbar and header link, and let
  // the empty state carry the single call to action.
  const hasJobs = jobs.length > 0;

  return (
    <section className="events-panel logs-page">
      <div className="events-head">
        <div>
          <h2>Analysis Results</h2>
          <span className="log-subtitle">
            {hasJobs ? (
              <>
                {jobs.length} {jobs.length === 1 ? "job" : "jobs"} · {counts.done ?? 0} done
                {counts.failed ? ` · ${counts.failed} failed` : ""}
                {counts.cancelled ? ` · ${counts.cancelled} cancelled` : ""}
              </>
            ) : (
              "Annotated videos and detected behaviors from your uploaded recordings"
            )}
          </span>
        </div>
        {hasJobs && (
          <a className="link-btn" href="#/analysis">
            New analysis →
          </a>
        )}
      </div>
      {error && <p className="error">{error}</p>}

      {hasJobs && (
      <div className="log-toolbar">
        <label>
          Search by filename
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="e.g. classroom-a.mp4"
          />
        </label>
        <label>
          Status
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="all">All statuses</option>
            {Object.entries(STATUS_LABEL).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>
      )}

      {loaded && loadFailed && (
        <p className="state-stale" role="status">
          <Icon name="info" size={16} />
          Couldn't refresh the list. Showing the last loaded results.
        </p>
      )}

      {!loaded && loadFailed ? (
        <StateView
          kind="error"
          title="Couldn't load analysis results"
          description="Check that the server is running, then try again."
          action={
            <button
              type="button"
              className="secondary-btn"
              onClick={() => {
                setLoadFailed(false);
                setReloadKey((k) => k + 1);
              }}
            >
              <Icon name="refresh" size={16} />
              Try again
            </button>
          }
        />
      ) : !loaded ? (
        <ResultsSkeleton />
      ) : jobs.length === 0 ? (
        <StateView
          kind="empty"
          bare
          icon="film"
          title="No analysis results yet"
          description="Results appear here after you upload a recording on the Video Analysis page and it finishes processing."
          action={
            <button type="button" className="secondary-btn" onClick={() => (window.location.hash = "#/analysis")}>
              <Icon name="upload" size={16} />
              Analyze a video
            </button>
          }
        />
      ) : visible.length === 0 ? (
        <StateView
          kind="no-results"
          title="No results match your filters"
          description={
            search.trim()
              ? <>Nothing matches “{search.trim()}”{status !== "all" ? ` with status ${STATUS_LABEL[status] ?? status}` : ""}.</>
              : "Try a different status or search term."
          }
          action={
            <button
              type="button"
              className="secondary-btn"
              onClick={() => {
                setSearch("");
                setStatus("all");
              }}
            >
              <Icon name="eraser" size={16} />
              Clear filters
            </button>
          }
        />
      ) : (
        <>
          <div className={selectedIds.length > 0 ? "bulk-bar active" : "bulk-bar"} aria-live="polite">
            <label>
              <input type="checkbox" checked={allChecked} onChange={toggleAll} />
              {selectedIds.length > 0 ? `${selectedIds.length} selected` : "Select all finished"}
            </label>
            {selectedIds.length > 0 && (
              <button
                type="button"
                className="danger-btn"
                disabled={busy}
                onClick={() => setDeleteTarget({ kind: "many" })}
              >
                <Icon name="trash" size={16} />
                {busy ? "Deleting…" : `Delete ${selectedIds.length} selected`}
              </button>
            )}
          </div>
          <ul className="events-list">
            {visible.map((job) => (
              <li
                key={job.id}
                className={`${checked.has(job.id) ? "result-item selected" : "result-item"}${
                  selected?.id === job.id ? " expanded" : ""
                }`}
              >
                {!active(job) && (
                  <input
                    type="checkbox"
                    checked={checked.has(job.id)}
                    onChange={() => toggle(job.id)}
                    aria-label={`Select ${job.filename}`}
                  />
                )}
                <button
                  type="button"
                  className="link-btn result-open"
                  aria-expanded={selected?.id === job.id}
                  aria-controls={`job-detail-${job.id}`}
                  onClick={() => void open(job)}
                >
                  <strong>{job.filename}</strong>{" "}
                  <span className="muted small">
                    {when(job.created_at)} · {job.progress}%
                  </span>{" "}
                  <span className="result-chevron" aria-hidden="true">
                    {selected?.id === job.id ? "▾" : "▸"}
                  </span>
                </button>
                <span className="event-links">
                  <StatusBadge status={job.status} />
                  {active(job) && (
                    <button
                      type="button"
                      className="link-btn tone tone-amber"
                      onClick={() => setCancelTarget(job)}
                    >
                      <Icon name="ban" size={16} />
                      Cancel
                    </button>
                  )}
                  {!active(job) && (
                    <button
                      type="button"
                      className="icon-btn danger"
                      data-tooltip="Delete result"
                      aria-label={`Delete ${job.filename}`}
                      onClick={() => setDeleteTarget({ kind: "one", job })}
                    >
                      <Icon name="trash" size={16} />
                    </button>
                  )}
                </span>
                {selected && selected.id === job.id && (
                  <div id={`job-detail-${job.id}`} className="result-detail">
                    <JobDetail
                      job={selected}
                      onCancel={setCancelTarget}
                      onDelete={(deleted) => setDeleteTarget({ kind: "one", job: deleted })}
                    />
                  </div>
                )}
              </li>
            ))}
          </ul>
        </>
      )}

      {cancelTarget && (
        <ConfirmDialog
          title="Cancel this analysis?"
          message={`Processing of ${cancelTarget.filename} will stop and any partial results will be discarded.`}
          confirmLabel="Cancel analysis"
          onConfirm={() => {
            const job = cancelTarget;
            setCancelTarget(null);
            void doCancel(job);
          }}
          onClose={() => setCancelTarget(null)}
        />
      )}
      {deleteTarget && (
        <ConfirmDialog
          title={deleteTarget.kind === "one" ? "Delete this analysis?" : `Delete ${selectedIds.length} analyses?`}
          message={`${
            deleteTarget.kind === "one" ? deleteTarget.job.filename : `${selectedIds.length} analyses`
          }: results, history events, and the annotated video will be permanently deleted. This cannot be undone.`}
          confirmLabel="Delete permanently"
          onConfirm={() => void doDelete()}
          onClose={() => setDeleteTarget(null)}
        />
      )}
    </section>
  );
}
