import type { Dispatch, SetStateAction } from "react";
import { StatusBadge, active } from "./JobStatus";
import { Icon, type IconName } from "./Icon";
import { SelectBox } from "./LogTableParts";
import { behaviorLabel } from "../lib/behaviors";
import { formatEventTime } from "../lib/format";
import type { AnalysisJob } from "../types";

const SHOWN_BEHAVIORS = 3;

function jobIcon(job: AnalysisJob): IconName {
  if (job.status === "failed") return "info";
  if (job.status === "cancelled") return "ban";
  return "film";
}

/** What happened in a job: its progress, its error, or the behaviors that were found. */
function Outcome({ job }: { job: AnalysisJob }) {
  if (job.status === "processing") {
    return (
      <span className="job-progress">
        <span
          className="progress"
          role="progressbar"
          aria-label={`Analysis progress of ${job.filename}`}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={job.progress}
        >
          <span className="progress-fill" style={{ width: `${job.progress}%` }} />
        </span>
        {job.progress}%
      </span>
    );
  }
  if (job.status === "queued") return <span className="job-note">Waiting for its turn</span>;
  if (job.status === "failed") return <span className="job-note is-error">{job.error || "Analysis failed"}</span>;
  if (job.status !== "done" || !job.summary) return null;

  const found = Object.entries(job.summary.by_behavior).sort((a, b) => b[1].count - a[1].count);
  if (found.length === 0) return <span className="job-note">No behaviors detected</span>;
  return (
    <span className="job-found">
      {found.slice(0, SHOWN_BEHAVIORS).map(([behavior, { count }]) => (
        <span key={behavior} className="behavior-badge">
          {behaviorLabel(behavior)} × {count}
        </span>
      ))}
      {found.length > SHOWN_BEHAVIORS && <span className="job-note">+{found.length - SHOWN_BEHAVIORS} more</span>}
    </span>
  );
}

/** Uploaded videos with their progress. Each row opens its result. */
export function JobList({
  jobs,
  onCancel,
  manage,
}: {
  jobs: AnalysisJob[];
  onCancel: (job: AnalysisJob) => void;
  /** Adds a select box and a delete button to each row. */
  manage?: {
    selected: Set<string>;
    onSelect: Dispatch<SetStateAction<Set<string>>>;
    onDelete: (job: AnalysisJob) => void;
  };
}) {
  return (
    <ul className={manage ? "job-list is-manage" : "job-list"}>
      {jobs.map((job) => (
        <li
          key={job.id}
          className={`job-row analysis-job-item${manage?.selected.has(job.id) ? " is-selected" : ""}`}
        >
          {manage && (
            <span className="job-select">
              <SelectBox
                id={active(job) ? undefined : job.id}
                label={`Select ${job.filename}`}
                selected={manage.selected}
                onSelect={manage.onSelect}
              />
            </span>
          )}
          <span className={`job-icon is-${job.status}`} aria-hidden="true">
            <Icon name={jobIcon(job)} size={20} />
          </span>
          <span className="job-main">
            <a className="job-row-link" href={`#/results/${job.id}`}>
              {job.filename}
            </a>
            {job.created_at && <span className="job-note">{formatEventTime(job.created_at)}</span>}
          </span>
          <Outcome job={job} />
          <span className="event-links">
            <StatusBadge status={job.status} />
            {active(job) ? (
              <button type="button" className="link-btn tone tone-amber" onClick={() => onCancel(job)}>
                <Icon name="ban" size={16} />
                Cancel
              </button>
            ) : (
              <>
                {manage && (
                  <button
                    type="button"
                    className="icon-btn danger"
                    data-tooltip="Delete result"
                    aria-label={`Delete ${job.filename}`}
                    onClick={() => manage.onDelete(job)}
                  >
                    <Icon name="trash" size={16} />
                  </button>
                )}
                <span className="job-chevron" aria-hidden="true">
                  <Icon name="chevronRight" size={18} />
                </span>
              </>
            )}
          </span>
        </li>
      ))}
    </ul>
  );
}
