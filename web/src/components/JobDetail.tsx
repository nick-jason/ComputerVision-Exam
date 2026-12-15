import { Timeline } from "./Timeline";
import { analysisVideoUrl } from "../api";
import { behaviorLabel } from "../lib/behaviors";
import type { AnalysisJob } from "../types";

export const STATUS_ID: Record<string, string> = {
  queued: "Antri",
  processing: "Diproses",
  done: "Selesai",
  failed: "Gagal",
  cancelled: "Dibatalkan",
};

export function active(job: AnalysisJob): boolean {
  return job.status === "queued" || job.status === "processing";
}

export function when(iso?: string | null): string {
  return iso ? iso.replace("T", " ").replace(/\+.*$/, "").replace("Z", "") : "";
}

export function StatusBadge({ status }: { status: string }) {
  return <span className={`status-badge status-${status}`}>{STATUS_ID[status] ?? status}</span>;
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
  return (
    <div className="job-detail">
      <div className="events-head">
        <div>
          <h3>{job.filename}</h3>
          <span className="log-subtitle">
            {when(job.created_at)}
            {job.summary
              ? ` · ${job.summary.frames_processed} frame · ${job.summary.duration_s.toFixed(1)} dtk dianalisis`
              : ` · progres ${job.progress}%`}
          </span>
        </div>
        <span className="events-actions">
          <StatusBadge status={job.status} />
          {active(job) && onCancel && (
            <button type="button" className="danger-btn" onClick={() => onCancel(job)}>
              Batalkan
            </button>
          )}
          {!active(job) && onDelete && (
            <button type="button" className="danger-btn" onClick={() => onDelete(job)}>
              Hapus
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
        <video className="job-video" src={analysisVideoUrl(job.id)} controls preload="metadata" />
      )}
      {job.status === "done" && !job.output_storage_path && (
        <p className="muted small">Video output beranotasi tidak tersedia untuk pekerjaan ini.</p>
      )}
      {job.error && <p className="error">{job.error}</p>}
      {job.summary && (
        <div className="summary-chips">
          {Object.entries(job.summary.by_behavior).map(([behavior, agg]) => (
            <span key={behavior} className="behavior-badge">
              {behaviorLabel(behavior)} × {agg.count} · {agg.duration_s.toFixed(1)} dtk
            </span>
          ))}
          {Object.keys(job.summary.by_behavior).length === 0 && (
            <span className="muted">Tidak ada perilaku terdeteksi dalam rekaman ini.</span>
          )}
        </div>
      )}
      {job.events && job.events.length > 0 && job.summary && (
        <Timeline events={job.events} totalS={job.summary.duration_s} />
      )}
    </div>
  );
}
