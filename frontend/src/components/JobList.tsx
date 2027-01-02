import type { Dispatch, SetStateAction } from "react";
import { StatusBadge, active } from "./JobStatus";
import { Icon, type IconName } from "./Icon";
import { LogTime, RowAction, SelectAllBox, SelectBox } from "./LogTableParts";
import { behaviorLabel } from "../lib/behaviors";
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
  if (job.status !== "done" || !job.summary) return <span className="muted">—</span>;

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
  /** Adds select boxes and a delete button to each row. */
  manage?: {
    selected: Set<string>;
    onSelect: Dispatch<SetStateAction<Set<string>>>;
    onDelete: (job: AnalysisJob) => void;
  };
}) {
  return (
    <div className="log-table-wrap jobs-wrap">
      <table className="log-table jobs-table">
        <thead>
          <tr>
            {manage && (
              <th className="log-select">
                <SelectAllBox
                  ids={jobs.filter((job) => !active(job)).map((job) => job.id)}
                  label="Select all finished results on this page"
                  selected={manage.selected}
                  onSelect={manage.onSelect}
                />
              </th>
            )}
            <th className="job-video">Video</th>
            <th className="job-uploaded">Uploaded</th>
            <th className="job-result">Result</th>
            <th className="job-status">Status</th>
            <th className="log-actions">Actions</th>
          </tr>
        </thead>
        <tbody>
          {jobs.map((job) => (
            <tr key={job.id} className={manage?.selected.has(job.id) ? "is-selected" : undefined}>
              {manage && (
                <td className="log-select">
                  <SelectBox
                    id={active(job) ? undefined : job.id}
                    label={`Select ${job.filename}`}
                    selected={manage.selected}
                    onSelect={manage.onSelect}
                  />
                </td>
              )}
              <td className="job-video">
                <div className="job-file">
                  <span className={`job-icon is-${job.status}`} aria-hidden="true">
                    <Icon name={jobIcon(job)} size={20} />
                  </span>
                  <a className="job-row-link" href={`#/results/${job.id}`} title={job.filename}>
                    <span className="job-name">{job.filename}</span>
                  </a>
                </div>
              </td>
              <td className="job-uploaded log-time">{job.created_at ? <LogTime timestamp={job.created_at} /> : "—"}</td>
              <td className="job-result">
                <Outcome job={job} />
              </td>
              <td className="job-status">
                <StatusBadge status={job.status} />
              </td>
              <td className="log-actions">
                <div className="row-actions">
                  {active(job) ? (
                    <RowAction icon="ban" danger tooltip="Cancel analysis" label={`Cancel analysis of ${job.filename}`} onClick={() => onCancel(job)} />
                  ) : (
                    <>
                      <RowAction icon="eye" tooltip="View result" label={`View result of ${job.filename}`} onClick={() => (window.location.hash = `#/results/${job.id}`)} />
                      {manage && (
                        <RowAction icon="trash" danger tooltip="Delete result" label={`Delete ${job.filename}`} onClick={() => manage.onDelete(job)} />
                      )}
                    </>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
