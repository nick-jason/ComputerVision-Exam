import { analysisVideoUrl } from "../api";
import { behaviorLabel } from "../lib/behaviors";
import type { MediaItem } from "../lib/events";
import { formatLogTime } from "../lib/format";
import type { AnalysisJob } from "../types";
import { Icon } from "./Icon";

/** Finished video analyses: what was found in each, and the annotated replay. */
export function VideosTable({ videos, onView }: { videos: AnalysisJob[]; onView: (item: MediaItem | null) => void }) {
  return (
    <div className="log-table-wrap">
      <table className="log-table videos-table">
        <thead>
          <tr>
            <th>Uploaded</th>
            <th>File</th>
            <th>Behaviors</th>
            <th>Events</th>
            <th>Media</th>
          </tr>
        </thead>
        <tbody>
          {videos.map((job) => {
            const behaviors = Object.entries(job.summary?.by_behavior ?? {}).sort((a, b) => b[1].count - a[1].count);
            const uploaded = job.created_at ? formatLogTime(job.created_at) : null;
            return (
              <tr key={job.id}>
                <td className="log-time">
                  {uploaded ? (
                    <time dateTime={job.created_at} title={job.created_at}>
                      <span className="log-time-clock">{uploaded.time}</span>
                      <span className="log-time-date">{uploaded.date}</span>
                    </time>
                  ) : (
                    "—"
                  )}
                </td>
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
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
