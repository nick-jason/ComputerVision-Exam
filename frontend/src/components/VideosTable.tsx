import type { Dispatch, SetStateAction } from "react";
import { analysisVideoUrl } from "../api";
import { useLogTable, type LogTableColumns } from "../hooks/useLogTable";
import { behaviorLabel } from "../lib/behaviors";
import type { MediaItem } from "../lib/events";
import type { AnalysisJob } from "../types";
import { HeaderFilter } from "./HeaderFilter";
import { Icon } from "./Icon";
import { LogTime, NoMatchesRow, SelectAllBox, SelectBox } from "./LogTableParts";
import { Pagination } from "./Pagination";
import { TimeFilter } from "./TimeFilter";

/** Filter value for videos in which nothing was found. */
const NONE = "none";

const COLUMNS: LogTableColumns<AnalysisJob> = {
  timeOf: (job) => job.created_at ?? "",
  behaviorsOf: (job) => {
    const found = Object.keys(job.summary?.by_behavior ?? {});
    return found.length > 0 ? found : [NONE];
  },
  labelOf: (behavior) => (behavior === NONE ? "None detected" : behaviorLabel(behavior)),
};

/** Finished video analyses: what was found in each, and the annotated replay. */
export function VideosTable({
  videos,
  selectedIds,
  onSelect,
  onDelete,
  onView,
}: {
  videos: AnalysisJob[];
  selectedIds: Set<string>;
  onSelect: Dispatch<SetStateAction<Set<string>>>;
  onDelete: (job: AnalysisJob) => void;
  onView: (item: MediaItem | null) => void;
}) {
  const table = useLogTable(videos, COLUMNS);

  return (
    <>
      <div className="log-table-wrap">
        <table className="log-table videos-table">
          <thead>
            <tr>
              <th className="log-select">
                <SelectAllBox ids={table.visible.map((job) => job.id)} label="Select all videos on this page" selected={selectedIds} onSelect={onSelect} />
              </th>
              <th className="th-filter">
                <TimeFilter label="Uploaded" {...table.timeFilter} />
              </th>
              <th>File</th>
              <th className="th-filter">
                <HeaderFilter label="Behaviors" allLabel="All behaviors" {...table.behaviorFilter} />
              </th>
              <th>Events</th>
              <th>Media</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {table.visible.length === 0 && <NoMatchesRow colSpan={7} noun="videos" onClear={table.clearFilters} />}
            {table.visible.map((job) => {
              const behaviors = Object.entries(job.summary?.by_behavior ?? {}).sort((a, b) => b[1].count - a[1].count);
              return (
                <tr key={job.id} className={selectedIds.has(job.id) ? "is-selected" : undefined}>
                  <td className="log-select">
                    <SelectBox id={job.id} label={`Select ${job.filename}`} selected={selectedIds} onSelect={onSelect} />
                  </td>
                  <td className="log-time">{job.created_at ? <LogTime timestamp={job.created_at} /> : "—"}</td>
                  <td className="video-file" title={job.filename}>{job.filename}</td>
                  <td>
                    {behaviors.length > 0 ? (
                      <div className="video-behaviors">
                        {behaviors.map(([name, b]) => (
                          <span key={name} className="behavior-badge">{behaviorLabel(name)} × {b.count}</span>
                        ))}
                      </div>
                    ) : (
                      <span className="muted">None detected</span>
                    )}
                  </td>
                  <td>{behaviors.reduce((sum, [, b]) => sum + b.count, 0)}</td>
                  <td className="event-links">
                    <button
                      type="button"
                      className="link-btn tone tone-violet"
                      aria-label={`Play ${job.filename}`}
                      // Direct first; the player retries converted if it cannot decode.
                      onClick={() => onView({ kind: "video", url: analysisVideoUrl(job.id).replace("?stream=1", ""), title: `Analyzed video · ${job.filename}` })}
                    >
                      <Icon name="play" size={14} />
                      Play
                    </button>
                  </td>
                  <td>
                    <button
                      type="button"
                      className="icon-btn danger"
                      data-tooltip="Delete video"
                      aria-label={`Delete ${job.filename}`}
                      onClick={() => onDelete(job)}
                    >
                      <Icon name="trash" size={16} />
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {table.pagination.total > 0 && <Pagination label="Analyzed video pages" {...table.pagination} />}
    </>
  );
}
