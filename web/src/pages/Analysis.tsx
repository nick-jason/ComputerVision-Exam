import { useEffect, useState } from "react";
import { cancelAnalysis, fetchAnalysisJobs, uploadAnalysis } from "../api";
import { ConfirmDialog } from "../components/Modal";
import { StatusBadge, active, when } from "../components/JobDetail";
import { Icon } from "../components/Icon";
import { SeatOverlay, SeatPanel } from "../components/SeatEditor";
import { loadSeats } from "../lib/seats";
import type { AnalysisJob, Seat } from "../types";

export default function Analysis() {
  const [jobs, setJobs] = useState<AnalysisJob[]>([]);
  const [uploading, setUploading] = useState(false);
  const [pct, setPct] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [cancelTarget, setCancelTarget] = useState<AnalysisJob | null>(null);

  // The chosen file waits here so seats can be drawn on it before uploading.
  const [picked, setPicked] = useState<{ file: File; url: string } | null>(null);
  const [seats, setSeats] = useState<Seat[]>([]);
  const [noPreview, setNoPreview] = useState(false);

  useEffect(() => {
    if (!picked) return;
    return () => URL.revokeObjectURL(picked.url);
  }, [picked]);

  function pick(file: File | undefined): void {
    if (!file || uploading) return;
    setError(null);
    setSeats([]);
    setNoPreview(false);
    setPicked({ file, url: URL.createObjectURL(file) });
  }

  useEffect(() => {
    const tick = () => {
      fetchAnalysisJobs()
        .then(setJobs)
        .catch(() => undefined);
    };
    tick();
    const timer = window.setInterval(tick, 2000);
    return () => window.clearInterval(timer);
  }, []);

  async function handleUpload(file: File): Promise<void> {
    if (uploading) return;
    setPicked(null);
    setUploading(true);
    setPct(0);
    setError(null);
    try {
      await uploadAnalysis(file, (p) => setPct(p), seats);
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
          pick(e.dataTransfer.files?.[0]);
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
              pick(e.target.files?.[0]);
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

      {picked && (
        <>
          <h3 className="jobs-title">{picked.file.name}</h3>
          {noPreview ? (
            <p className="muted">
              This browser cannot preview the file, so seats cannot be drawn here. "Use seats from Live" still works.
            </p>
          ) : (
            <div className="seat-preview">
              <video src={`${picked.url}#t=0.1`} muted playsInline preload="auto" onError={() => setNoPreview(true)} />
              <SeatOverlay seats={seats} onChange={setSeats} />
            </div>
          )}
          <p className="events-actions">
            <button type="button" className="secondary-btn tone tone-violet" onClick={() => setSeats(loadSeats())}>
              Use seats from Live
            </button>
            <button type="button" className="secondary-btn tone tone-amber" onClick={() => setPicked(null)}>
              Cancel
            </button>
          </p>
          <SeatPanel seats={seats} onChange={setSeats} onDone={() => void handleUpload(picked.file)} doneLabel="Analyze video" />
        </>
      )}

      <h3 className="jobs-title">Your analysis jobs</h3>
      {jobs.length === 0 ? (
        <p className="muted">No analysis jobs yet. Upload a video above to analyze it.</p>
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
