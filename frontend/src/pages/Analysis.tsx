import { useEffect, useState } from "react";
import { cancelAnalysis, fetchAnalysisJobs, uploadAnalysis } from "../api";
import { AnalysisSetup } from "../components/AnalysisSetup";
import { Icon } from "../components/Icon";
import { JobList } from "../components/JobList";
import { ConfirmDialog } from "../components/Modal";
import { JobListSkeleton } from "../components/Skeleton";
import { StateView } from "../components/StateView";
import { Dropzone, isSupportedVideo } from "../components/VideoInput";
import { active } from "../components/JobStatus";
import type { AnalysisJob, Seat } from "../types";

const RECENT_JOBS = 8;

/** Upload a recording for analysis, and follow the latest uploads. */
export default function Analysis() {
  const [jobs, setJobs] = useState<AnalysisJob[]>([]);
  const [uploading, setUploading] = useState(false);
  const [pct, setPct] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [cancelTarget, setCancelTarget] = useState<AnalysisJob | null>(null);
  // Job list fetch: "loading" until the first answer; "error" only if it never loaded.
  const [listStatus, setListStatus] = useState<"loading" | "ready" | "error">("loading");
  const [reloadKey, setReloadKey] = useState(0);
  // Kept until the upload succeeds, so a failed one can be retried with the same seats.
  const [picked, setPicked] = useState<{ file: File; url: string } | null>(null);

  useEffect(() => {
    if (!picked) return;
    return () => URL.revokeObjectURL(picked.url);
  }, [picked]);

  function pick(file: File): void {
    if (uploading) return;
    if (!isSupportedVideo(file)) {
      setError(`${file.name} is not a supported video. Use MP4, WebM, MOV, MKV or AVI.`);
      return;
    }
    setError(null);
    setPicked({ file, url: URL.createObjectURL(file) });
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

  async function handleUpload(file: File, seats: Seat[]): Promise<void> {
    if (uploading) return;
    setUploading(true);
    setPct(0);
    setError(null);
    try {
      const job = await uploadAnalysis(file, setPct, seats);
      setPicked(null);
      setJobs((prev) => [job, ...prev.filter((j) => j.id !== job.id)]);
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

  // Newest first, but a job that is still running is never cut off.
  const shown = jobs.filter((job, i) => i < RECENT_JOBS || active(job));

  return (
    <section
      className="events-panel logs-page"
      // A file dropped beside the dropzone would otherwise open in the browser and leave the app.
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => e.preventDefault()}
    >
      <div className="events-head">
        <div>
          <h2>Video Analysis</h2>
          <span className="log-subtitle">
            Upload a recording to find behaviors in it and get an annotated replay
          </span>
        </div>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {!picked && <Dropzone onPick={pick} />}
      {picked && uploading && (
        <div className="upload-card">
          <div className="upload-card-head">
            <strong>{picked.file.name}</strong>
            <span>{pct}%</span>
          </div>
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
          <span className="job-note">
            {pct < 100 ? "Uploading. Keep this tab open until it finishes." : "Uploaded. The server is checking the video…"}
          </span>
        </div>
      )}
      {picked && (
        <div hidden={uploading}>
          <AnalysisSetup
            key={picked.url}
            file={picked.file}
            url={picked.url}
            onPick={pick}
            onCancel={() => {
              setPicked(null);
              setError(null);
            }}
            onStart={(seats) => void handleUpload(picked.file, seats)}
          />
        </div>
      )}

      <div className="jobs-head">
        <h3>Recent uploads</h3>
        {jobs.length > 0 && (
          <a className="link-btn" href="#/results">
            {jobs.length > shown.length ? `View all ${jobs.length} results` : "View results"}
            <Icon name="arrowRight" size={16} />
          </a>
        )}
      </div>
      {listStatus === "loading" ? (
        <JobListSkeleton />
      ) : listStatus === "error" && jobs.length === 0 ? (
        <StateView
          kind="error"
          title="Couldn't load your uploads"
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
          title="No uploads yet"
          description="Videos you upload show up here with their progress and results."
        />
      ) : (
        <JobList jobs={shown} onCancel={setCancelTarget} />
      )}

      {cancelTarget && (
        <ConfirmDialog
          title="Stop analysis?"
          message={<>Are you sure you want to stop processing <strong>{cancelTarget.filename}</strong>? Any partial results will be discarded.</>}
          confirmLabel="Yes, stop"
          cancelLabel="Keep processing"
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
