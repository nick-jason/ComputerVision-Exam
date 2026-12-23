import { useEffect, useState } from "react";
import { cancelAnalysis, fetchAnalysisJobs, uploadAnalysis } from "../api";
import { ConfirmDialog } from "../components/Modal";
import { StatusBadge, active, when } from "../components/JobDetail";
import { Icon } from "../components/Icon";
import { StateView } from "../components/StateView";
import type { AnalysisJob } from "../types";

export default function Analysis() {
  const [jobs, setJobs] = useState<AnalysisJob[]>([]);
  const [uploading, setUploading] = useState(false);
  const [pct, setPct] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [cancelTarget, setCancelTarget] = useState<AnalysisJob | null>(null);
  // Job list fetch: "loading" until the first answer; "error" only if it never loaded.
  const [listStatus, setListStatus] = useState<"loading" | "ready" | "error">("loading");
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    const tick = () => {
      fetchAnalysisJobs()
        .then((j) => {
          setJobs(j);
          setListStatus("ready");
        })
        .catch(() => setListStatus((prev) => (prev === "ready" ? "ready" : "error")));
    };
    tick();
    const timer = window.setInterval(tick, 2000);
    return () => window.clearInterval(timer);
  }, [reloadKey]);

  async function handleUpload(file: File | undefined): Promise<void> {
    if (!file || uploading) return;
    setUploading(true);
    setPct(0);
    setError(null);
    try {
      await uploadAnalysis(file, (p) => setPct(p));
      setJobs(await fetchAnalysisJobs());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  }

  async function doCancel(job: AnalysisJob): Promise<void> {
    try {
      await cancelAnalysis(job.id);
      setJobs(await fetchAnalysisJobs());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not cancel this job");
    }
  }

  return (
    <section className="events-panel logs-page">
      <div className="events-head">
        <div>
          <h2>Video Analysis</h2>
          <span className="log-subtitle">
            Upload a recording — it is processed on the server, the annotated video is saved for replay, and results go to the log
          </span>
        </div>
      </div>
      {error && <p className="error">{error}</p>}
      <div
        className={dragOver ? "dropzone active" : "dropzone"}
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          void handleUpload(e.dataTransfer.files?.[0]);
        }}
      >
        <p>Drag and drop a video (MP4/WebM/MOV, max 500 MB / 10 minutes)</p>
        <label className="upload-btn">
          <Icon name="upload" />
          Choose video
          <input
            className="visually-hidden"
            type="file"
            accept="video/*,.mp4,.webm,.mov,.mkv,.avi"
            disabled={uploading}
            onChange={(e) => {
              void handleUpload(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </label>
        {uploading && (
          <>
            <div
              className="progress"
              role="progressbar"
              aria-label="Upload progress"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={pct}
            >
              <div className="progress-fill" style={{ width: `${pct}%` }} />
            </div>
            <p className="muted small">Uploading… {pct}%</p>
          </>
        )}
      </div>

      <h3 className="jobs-title">Your analysis jobs</h3>
      {listStatus === "loading" ? (
        <StateView kind="loading" title="Loading your analysis jobs…" />
      ) : listStatus === "error" && jobs.length === 0 ? (
        <StateView
          kind="error"
          title="Couldn't load your analysis jobs"
          description="Check that the server is running, then try again."
          action={
            <button
              type="button"
              className="secondary-btn"
              onClick={() => {
                setListStatus("loading");
                setReloadKey((k) => k + 1);
              }}
            >
              <Icon name="refresh" size={16} />
              Try again
            </button>
          }
        />
      ) : jobs.length === 0 ? (
        // The dropzone above is the call to action, so this stays a quiet note.
        <StateView
          kind="empty"
          size="sm"
          bare
          icon="film"
          title="No analysis jobs yet"
          description="Videos you upload above will show up here with their progress and results."
        />
      ) : (
        <ul className="events-list">
          {jobs.map((job) => (
            <li key={job.id} className="analysis-job-item">
              <a className="job-row-link" href={`#/results/${job.id}`}>
                <strong>{job.filename}</strong>{" "}
                <span className="muted small">
                  {when(job.created_at)} · {job.progress}%
                </span>
              </a>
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
              </span>
            </li>
          ))}
        </ul>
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
    </section>
  );
}
