import { useState } from "react";
import type { FormEvent } from "react";
import { Icon } from "./Icon";
import { Timeline } from "./Timeline";
import { analysisVideoUrl, sendFeedback } from "../api";
import { behaviorLabel } from "../lib/behaviors";
import type { AnalysisJob, Verdict } from "../types";
import { StateView } from "./StateView";

export const STATUS_LABEL: Record<string, string> = {
  queued: "Queued",
  processing: "Processing",
  done: "Done",
  failed: "Failed",
  cancelled: "Cancelled",
};

export function active(job: AnalysisJob): boolean {
  return job.status === "queued" || job.status === "processing";
}

export function when(iso?: string | null): string {
  return iso ? iso.replace("T", " ").replace(/\+.*$/, "").replace("Z", "") : "";
}

export function StatusBadge({ status }: { status: string }) {
  return <span className={`status-badge status-${status}`}>{STATUS_LABEL[status] ?? status}</span>;
}

export function JobDetail({
  job,
  onCancel,
  onDelete,
}: {
  job: AnalysisJob;
  onCancel?: (job: AnalysisJob) => void;
  onDelete?: (job: AnalysisJob) => void;
}) {
  const [given, setGiven] = useState<Record<string, Verdict>>({});
  const [atS, setAtS] = useState("");
  const [note, setNote] = useState("");
  const [message, setMessage] = useState("");
  const canReview = job.status === "done" && job.feedback !== undefined;

  async function send(body: Parameters<typeof sendFeedback>[1]): Promise<boolean> {
    try {
      const { frame } = await sendFeedback(job.id, body);
      setMessage(frame ? "Feedback saved." : "Saved without a frame: the source video is not available.");
      return true;
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Could not save feedback");
      return false;
    }
  }

  async function rate(index: number, verdict: Verdict): Promise<void> {
    if (await send({ verdict, index })) setGiven((g) => ({ ...g, [index]: verdict }));
  }

  async function reportMissed(e: FormEvent): Promise<void> {
    e.preventDefault();
    if (await send({ verdict: "missed", time_s: Number(atS), note })) setNote("");
  }

  return (
    <div className="job-detail">
      <div className="events-head">
        <div>
          <h3>{job.filename}</h3>
          <span className="log-subtitle">
            {when(job.created_at)}
            {job.summary
              ? ` · ${job.summary.frames_processed} frame · ${job.summary.duration_s.toFixed(1)} s analyzed`
              : ` · progress ${job.progress}%`}
          </span>
        </div>
        <span className="events-actions">
          <StatusBadge status={job.status} />
          {active(job) && onCancel && (
            <button type="button" className="secondary-btn tone tone-amber" onClick={() => onCancel(job)}>
              <Icon name="ban" size={16} />
              Cancel
            </button>
          )}
          {!active(job) && onDelete && (
            <button type="button" className="danger-btn" onClick={() => onDelete(job)}>
              <Icon name="trash" size={16} />
              Delete
            </button>
          )}
        </span>
      </div>
      {active(job) && (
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
      )}
      {job.status === "done" && job.output_storage_path && (
        <video
          className="job-video"
          src={analysisVideoUrl(job.id)}
          controls
          preload="metadata"
          onPause={(e) => setAtS(e.currentTarget.currentTime.toFixed(1))}
        />
      )}
      {job.status === "done" && !job.output_storage_path && (
        <StateView
          kind="empty"
          size="sm"
          icon="film"
          title="No annotated video"
          description="This job finished, but no annotated output video was saved for it."
        />
      )}
      {job.error && <StateView kind="error" size="sm" title="Analysis failed" description={job.error} />}
      {job.summary && (
        <div className="summary-chips">
          {Object.entries(job.summary.by_behavior).map(([behavior, agg]) => (
            <span key={behavior} className="behavior-badge">
              {behaviorLabel(behavior)} × {agg.count} · {agg.duration_s.toFixed(1)}s
            </span>
          ))}
          {Object.keys(job.summary.by_behavior).length === 0 && (
            <StateView
              kind="empty"
              size="sm"
              icon="check"
              title="No behaviors detected"
              description="The recording was analyzed and nothing was flagged."
            />
          )}
        </div>
      )}
      {job.events && job.events.length > 0 && job.summary && (
        <Timeline
          events={job.events}
          totalS={job.summary.duration_s}
          verdicts={{ ...job.feedback, ...given }}
          onVerdict={canReview ? (i, v) => void rate(i, v) : undefined}
        />
      )}
      {canReview && (
        <form className="missed-form" onSubmit={(e) => void reportMissed(e)}>
          <label>
            At second
            <input type="number" min="0" step="0.1" required value={atS} onChange={(e) => setAtS(e.target.value)} />
          </label>
          <label>
            Missed something? (pause the video there)
            <input
              value={note}
              maxLength={300}
              required
              placeholder="e.g. phone on the front desk"
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
          <button type="submit" className="secondary-btn">
            Report missed
          </button>
        </form>
      )}
      <p className="muted small" role="status">{message}</p>
    </div>
  );
}
