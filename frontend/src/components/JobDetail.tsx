import { useRef, useState } from "react";
import type { CSSProperties, FormEvent } from "react";
import { analysisVideoUrl, sendFeedback } from "../api";
import { behaviorLabel } from "../lib/behaviors";
import { formatClock, formatEventTime } from "../lib/format";
import type { AnalysisJob, Verdict } from "../types";
import { Icon } from "./Icon";
import { StatusBadge, active } from "./JobStatus";
import { ResultEvents } from "./ResultEvents";
import { StateView } from "./StateView";

/** One analyzed video: the annotated replay next to what was detected, and the owner's feedback. */
export function JobDetail({
  job,
  onCancel,
  onDelete,
}: {
  job: AnalysisJob;
  onCancel: (job: AnalysisJob) => void;
  onDelete: (job: AnalysisJob) => void;
}) {
  const [given, setGiven] = useState<Record<string, Verdict>>({});
  const [verdictError, setVerdictError] = useState<string | null>(null);
  const [atS, setAtS] = useState("0.0");
  const [note, setNote] = useState("");
  const [sending, setSending] = useState(false);
  const [report, setReport] = useState<{ text: string; error: boolean } | null>(null);
  const [position, setPosition] = useState<number | null>(null);
  const [ratio, setRatio] = useState(16 / 9);
  const [videoFailed, setVideoFailed] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  const events = job.events ?? [];
  const verdicts = { ...job.feedback, ...given };
  const checked = events.filter((_, i) => verdicts[i]).length;
  const canReview = job.status === "done" && job.feedback !== undefined; // only sent to the owner
  const hasVideo = !!job.output_storage_path && !videoFailed;

  async function rate(index: number, verdict: Verdict): Promise<void> {
    try {
      await sendFeedback(job.id, { verdict, index });
      setGiven((g) => ({ ...g, [index]: verdict }));
      setVerdictError(null);
    } catch (err) {
      setVerdictError(err instanceof Error ? err.message : "Could not save feedback");
    }
  }

  async function reportMissed(e: FormEvent): Promise<void> {
    e.preventDefault();
    if (sending) return;
    setSending(true);
    try {
      const { frame } = await sendFeedback(job.id, { verdict: "missed", time_s: Number(atS), note });
      setReport({
        text: frame
          ? `Saved “${note}” with the frame at ${atS} s.`
          : `Saved “${note}”, but without a picture: the original video is not available.`,
        error: false,
      });
      setNote("");
    } catch (err) {
      setReport({ text: err instanceof Error ? err.message : "Could not save the report", error: true });
    } finally {
      setSending(false);
    }
  }

  function seek(seconds: number): void {
    const video = videoRef.current;
    if (!video) return;
    video.currentTime = seconds;
    void video.play().catch(() => undefined); // still shows the right frame
  }

  function follow(video: HTMLVideoElement): void {
    setPosition(video.currentTime);
    setAtS(video.currentTime.toFixed(1));
  }

  return (
    <div className="result-view">
      <div className="result-head">
        <a className="link-btn" href="#/results">
          <Icon name="chevronLeft" size={16} />
          All results
        </a>
        <div className="result-title">
          <div>
            <h2>{job.filename}</h2>
            <span className="log-subtitle">
              {job.created_at && formatEventTime(job.created_at)}
              {job.summary &&
                ` · ${formatClock(job.summary.duration_s)} long · ${job.summary.frames_processed} frames analyzed`}
            </span>
          </div>
          <span className="events-actions">
            <StatusBadge status={job.status} />
            {active(job) ? (
              <button type="button" className="secondary-btn tone tone-amber" onClick={() => onCancel(job)}>
                <Icon name="ban" size={16} />
                Cancel
              </button>
            ) : (
              <button type="button" className="danger-btn" onClick={() => onDelete(job)}>
                <Icon name="trash" size={16} />
                Delete
              </button>
            )}
          </span>
        </div>
      </div>

      {active(job) && (
        <div className="upload-card">
          <div className="upload-card-head">
            <strong>{job.status === "queued" ? "Waiting for its turn" : "Analyzing the video"}</strong>
            <span>{job.progress}%</span>
          </div>
          <div
            className="progress"
            role="progressbar"
            aria-label="Analysis progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={job.progress}
          >
            <div className="progress-fill" style={{ width: `${job.progress}%` }} />
          </div>
          <span className="job-note">The result appears here when it is done. You can leave this page.</span>
        </div>
      )}
      {job.status === "failed" && (
        <StateView kind="error" title="Analysis failed" description={job.error || "The server gave no reason."} />
      )}
      {job.status === "cancelled" && (
        <StateView kind="empty" bare icon="ban" title="This analysis was cancelled" description="No results were kept." />
      )}

      {job.status === "done" && (
        <div className="result-grid">
          <div className="result-main">
            {hasVideo ? (
              <video
                ref={videoRef}
                className="result-video"
                style={{ "--ratio": ratio } as CSSProperties}
                src={analysisVideoUrl(job.id)}
                controls
                playsInline
                preload="metadata"
                onLoadedMetadata={(e) => {
                  const v = e.currentTarget;
                  if (v.videoWidth > 0) setRatio(v.videoWidth / v.videoHeight);
                }}
                onTimeUpdate={(e) => follow(e.currentTarget)}
                onError={() => setVideoFailed(true)}
              />
            ) : (
              <StateView
                kind="empty"
                bare
                icon="film"
                title={videoFailed ? "Couldn't load the annotated video" : "No annotated video"}
                description={
                  videoFailed
                    ? "The detections are still listed here. Reload the page to try the video again."
                    : "The analysis finished, but no video was saved for it."
                }
              />
            )}

            {canReview && (
              <form className="report-card" onSubmit={(e) => void reportMissed(e)}>
                <h3>Did it miss something?</h3>
                <p className="job-note">
                  {hasVideo ? "Stop the video at that moment and describe what you see. " : "Say when it happened and what it was. "}
                  Your report is saved with that frame as training material. It does not change this result.
                </p>
                <div className="report-fields">
                  <label>
                    At second
                    <input type="number" min="0" step="0.1" required value={atS} onChange={(e) => setAtS(e.target.value)} />
                  </label>
                  <label>
                    What happened
                    <input
                      value={note}
                      maxLength={300}
                      required
                      placeholder="e.g. phone on the front desk"
                      onFocus={() => videoRef.current?.pause()} // keeps the time on this moment while typing
                      onChange={(e) => setNote(e.target.value)}
                    />
                  </label>
                  <button type="submit" className="secondary-btn" disabled={sending}>
                    {sending ? "Saving…" : "Report missed"}
                  </button>
                </div>
                {report && (
                  <p className={report.error ? "setup-message is-error" : "setup-message"} role="status">
                    {report.text}
                  </p>
                )}
              </form>
            )}
          </div>

          <div className="result-side">
            <div className="setup-side-head">
              <h3>Detections</h3>
              <span className="logs-tab-count">{events.length}</span>
              {canReview && events.length > 0 && (
                <span className="job-note result-checked">
                  {checked} of {events.length} checked
                </span>
              )}
            </div>
            {job.summary && events.length > 0 && (
              <dl className="result-totals">
                {Object.entries(job.summary.by_behavior).map(([behavior, { count, duration_s }]) => (
                  <div key={behavior}>
                    <dt>{behaviorLabel(behavior)}</dt>
                    <dd>
                      {count}× <span>{duration_s.toFixed(1)}s in total</span>
                    </dd>
                  </div>
                ))}
              </dl>
            )}
            {verdictError && (
              <p className="setup-message is-error" role="alert">
                {verdictError}
              </p>
            )}
            {events.length === 0 ? (
              <StateView
                kind="empty"
                size="sm"
                bare
                icon="check"
                title="No behaviors detected"
                description="The recording was analyzed and nothing was flagged."
              />
            ) : (
              <ResultEvents
                events={events}
                position={position}
                onSeek={hasVideo ? seek : undefined}
                verdicts={verdicts}
                onVerdict={canReview ? (i, v) => void rate(i, v) : undefined}
              />
            )}
          </div>
        </div>
      )}
    </div>
  );
}
