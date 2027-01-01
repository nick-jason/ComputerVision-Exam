import { useEffect, useRef, useState } from "react";
import { cancelAnalysis, detectSeats, fetchAnalysisJobs, uploadAnalysis } from "../api";
import { ConfirmDialog } from "../components/Modal";
import { StatusBadge, active, when } from "../components/JobDetail";
import { Icon } from "../components/Icon";
import { JobListSkeleton } from "../components/Skeleton";
import { StateView } from "../components/StateView";
import { SeatOverlay, SeatPanel } from "../components/SeatEditor";
import { loadSeats, numberSeats } from "../lib/seats";
import type { AnalysisJob, Seat } from "../types";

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

  // The chosen file waits here so seats can be drawn on it before uploading.
  const [picked, setPicked] = useState<{ file: File; url: string } | null>(null);
  const [seats, setSeats] = useState<Seat[]>([]);
  const [noPreview, setNoPreview] = useState(false);
  const [front, setFront] = useState<"bottom" | "top">("bottom");
  const [duration, setDuration] = useState(0);
  const [frameAt, setFrameAt] = useState(0.1);
  const [detecting, setDetecting] = useState(false);
  const [detected, setDetected] = useState(false);
  const [detectMsg, setDetectMsg] = useState<string | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const pickedRef = useRef(picked);
  pickedRef.current = picked;

  useEffect(() => {
    if (!picked) return;
    return () => URL.revokeObjectURL(picked.url);
  }, [picked]);

  function pick(file: File | undefined): void {
    if (!file || uploading) return;
    setError(null);
    setSeats([]);
    setNoPreview(false);
    setDetected(false);
    setDetectMsg(null);
    setDuration(0);
    setFrameAt(0.1);
    setPicked({ file, url: URL.createObjectURL(file) });
  }

  // Adding or deleting a box renumbers front to back; typing a name does not.
  function changeSeats(next: Seat[]): void {
    setSeats(next.length !== seats.length ? numberSeats(next, front) : next);
  }

  function changeFront(next: "bottom" | "top"): void {
    setFront(next);
    setSeats(numberSeats(seats, next));
  }

  async function handleDetect(): Promise<void> {
    const video = videoRef.current;
    const current = pickedRef.current;
    if (!video || !current || video.videoWidth === 0 || detecting) return;
    const scale = Math.min(1, 1920 / video.videoWidth);
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(video.videoWidth * scale);
    canvas.height = Math.round(video.videoHeight * scale);
    canvas.getContext("2d")?.drawImage(video, 0, 0, canvas.width, canvas.height);
    const image = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
    if (!image) {
      setDetectMsg("Could not read this frame. Try another one.");
      return;
    }
    setDetecting(true);
    setDetectMsg(null);
    try {
      const rects = await detectSeats(image);
      if (pickedRef.current !== current) return; // another video was picked meanwhile
      setSeats(numberSeats(rects.map((rect) => ({ name: "Seat 1", rect })), front));
      setDetected(true);
      if (rects.length === 0) setDetectMsg("No seats found in this frame. Try another frame, or draw them by hand.");
    } catch (err) {
      setDetectMsg(err instanceof Error ? err.message : "Seat detection failed");
    } finally {
      setDetecting(false);
    }
  }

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
            <>
              <div className="seat-preview">
                <video
                  ref={videoRef}
                  src={`${picked.url}#t=0.1`}
                  muted
                  playsInline
                  preload="auto"
                  onLoadedMetadata={(e) => setDuration(Number.isFinite(e.currentTarget.duration) ? e.currentTarget.duration : 0)}
                  onError={() => setNoPreview(true)}
                />
                <SeatOverlay seats={seats} onChange={changeSeats} />
              </div>
              {duration > 0 && (
                <label className="frame-picker">
                  Frame
                  <input
                    type="range"
                    min={0}
                    max={duration}
                    step={0.1}
                    value={frameAt}
                    onChange={(e) => {
                      const t = Number(e.target.value);
                      setFrameAt(t);
                      if (videoRef.current) videoRef.current.currentTime = t;
                    }}
                  />
                  <span className="muted small">{frameAt.toFixed(1)} s</span>
                </label>
              )}
            </>
          )}
          {detectMsg && <p className="error">{detectMsg}</p>}
          {detected && seats.length > 0 && (
            <p className="banner">
              Found {seats.length} {seats.length === 1 ? "seat" : "seats"}. Are they correct? Draw a box on the frame to
              add a missing seat, delete wrong ones in the list below, or rename them.
            </p>
          )}
          <p className="events-actions">
            {!noPreview && (
              <button type="button" className="tone tone-green" disabled={detecting} onClick={() => void handleDetect()}>
                {detecting ? "Detecting…" : seats.length > 0 ? "Detect again (replaces boxes)" : "Detect seats"}
              </button>
            )}
            <label className="frame-picker">
              Front row is at the
              <select value={front} onChange={(e) => changeFront(e.target.value as "bottom" | "top")}>
                <option value="bottom">bottom of the picture</option>
                <option value="top">top of the picture</option>
              </select>
            </label>
            <button type="button" className="secondary-btn tone tone-violet" onClick={() => setSeats(loadSeats())}>
              Use seats from Live
            </button>
            <button type="button" className="secondary-btn tone tone-amber" onClick={() => setPicked(null)}>
              Cancel
            </button>
          </p>
          <SeatPanel
            seats={seats}
            onChange={changeSeats}
            onDone={() => void handleUpload(picked.file)}
            doneLabel={detected && seats.length > 0 ? "Seats are correct, analyze video" : "Analyze video"}
          />
        </>
      )}

      <h3 className="jobs-title">Your analysis jobs</h3>
      {listStatus === "loading" ? (
        <JobListSkeleton />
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
