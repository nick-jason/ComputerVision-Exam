import { useState } from "react";
import type { ReactNode } from "react";
import { fileUrl } from "../api";
import { BarChart } from "../components/BarChart";
import { Icon, type IconName } from "../components/Icon";
import { active as isRunning } from "../components/JobStatus";
import { DashboardSkeleton } from "../components/Skeleton";
import { StateView } from "../components/StateView";
import { useDashboardData } from "../hooks/useDashboardData";
import { behaviorLabel } from "../lib/behaviors";
import { EVENT_LIMIT, HIGH_SCORE, RANGES, bucketEvents, countBehaviors, rangeStart, summarize, type DashboardRange } from "../lib/dashboard";
import { clipOf, eventKey, snapshotOf, type MediaItem } from "../lib/events";
import { formatEventTime } from "../lib/format";
import type { LiveState } from "../lib/liveState";
import { who } from "../lib/seats";
import type { AnalysisJob, EventRow } from "../types";

const MAX_BEHAVIORS = 5;
const LATEST = 5;

const CAMERA: Record<LiveState | "off", { title: string; text: string }> = {
  live: { title: "Live", text: "Analysis is running" },
  connecting: { title: "Connecting…", text: "Waiting for the first frame" },
  ready: { title: "Camera on", text: "Analysis is not running" },
  off: { title: "Off", text: "Nothing is being monitored" },
};

const go = (hash: string) => () => {
  window.location.hash = hash;
};

function Tile({ area, title, icon, action, children }: { area: string; title: string; icon: IconName; action?: ReactNode; children: ReactNode }) {
  return (
    <section className={`tile tile-${area}`} aria-label={title}>
      <header className="tile-head">
        <Icon name={icon} size={16} />
        <h3>{title}</h3>
        {action}
      </header>
      {children}
    </section>
  );
}

/** The highest-scoring event of the period, with its evidence one click away. */
function TopEvent({ row, onView }: { row: EventRow | null; onView: (item: MediaItem | null) => void }) {
  // Remember which picture failed, so a new top event gets its own try.
  const [brokenUrl, setBrokenUrl] = useState<string | null>(null);
  if (!row) return <p className="tile-empty">No scored events in this period.</p>;
  const snapshot = fileUrl(row.snapshot_url);
  const media = clipOf(row) ?? snapshotOf(row);
  return (
    <>
      <p className="tile-hero">
        {row.suspicious_score}
        <small>/100</small>
      </p>
      <p className="tile-strong">{behaviorLabel(row.behavior)}</p>
      <p className="tile-note">
        {who(row)} · {formatEventTime(row.timestamp)}
      </p>
      <div className="tile-shot">
        {snapshot && snapshot !== brokenUrl ? (
          <img src={snapshot} alt={`Snapshot of ${behaviorLabel(row.behavior)}`} onError={() => setBrokenUrl(snapshot)} />
        ) : (
          <span>
            <Icon name="image" size={20} />
            No snapshot available
          </span>
        )}
      </div>
      {media && (
        <button type="button" onClick={() => onView(media)}>
          <Icon name={media.kind === "video" ? "play" : "image"} size={16} />
          {media.kind === "video" ? "Play clip" : "View snapshot"}
        </button>
      )}
    </>
  );
}

function Behaviors({ events }: { events: EventRow[] }) {
  const all = countBehaviors(events);
  if (all.length === 0) return <p className="tile-empty">No behaviors in this period.</p>;
  const shown = all.slice(0, MAX_BEHAVIORS);
  const max = shown[0].count;
  return (
    <>
      <ul className="rank-list">
        {shown.map(({ behavior, count }) => (
          <li key={behavior}>
            <span>{behaviorLabel(behavior)}</span>
            <strong>{count}</strong>
            <span className="rank-track" aria-hidden="true">
              <span className={count === max ? "rank-fill is-peak" : "rank-fill"} style={{ width: `${(count / max) * 100}%` }} />
            </span>
          </li>
        ))}
      </ul>
      <p className="tile-note tile-foot">
        {all.length > MAX_BEHAVIORS && `+${all.length - MAX_BEHAVIORS} more. `}An event can count for several behaviors.
      </p>
    </>
  );
}

function Videos({ jobs }: { jobs: AnalysisJob[] }) {
  const count = (status: string) => jobs.filter((job) => job.status === status).length;
  const running = jobs.filter(isRunning);
  return (
    <>
      <p className="tile-hero">{count("done")}</p>
      <p className="tile-note">analyzed in this period</p>
      <dl className="tile-facts">
        <div>
          <dt>In progress</dt>
          <dd>{running.length}</dd>
        </div>
        <div>
          <dt>Failed</dt>
          <dd>{count("failed")}</dd>
        </div>
        <div>
          <dt>Cancelled</dt>
          <dd>{count("cancelled")}</dd>
        </div>
      </dl>
    </>
  );
}

/** Owner's overview of live events, analyzed videos and the camera. */
export default function Dashboard({
  active,
  liveState,
  onView,
}: {
  active: boolean;
  liveState: LiveState | null;
  onView: (item: MediaItem | null) => void;
}) {
  const [range, setRange] = useState<DashboardRange>("7d");
  const { data, failed, retry } = useDashboardData(active);

  function renderTiles({ events: all, jobs }: { events: EventRow[]; jobs: AnalysisJob[] }) {
    const now = Date.now();
    const { events, truncated, previous, scored, high, top } = summarize(all, range, now);
    const period = RANGES.find((r) => r.value === range)!;
    const change = previous === null ? null : events.length - previous;
    const camera = CAMERA[liveState ?? "off"];
    const start = rangeStart(range, now);

    return (
      <>
        {truncated && (
          <p className="tile-note dash-note">Based on the latest {EVENT_LIMIT} events. This period has more.</p>
        )}
        <div className="bento">
          <Tile area="events" title="Live events" icon="bell">
            <div className="tile-row">
              <p className="tile-hero">{events.length}</p>
              {change !== null && (
                <p className="tile-note">
                  {change === 0 ? "Same as" : `${Math.abs(change)} ${change > 0 ? "more" : "fewer"} than`} {period.previous}
                </p>
              )}
            </div>
            <BarChart
              buckets={bucketEvents(events, range, now)}
              caption={`Live events per ${range === "today" ? "hour" : "day"}`}
            />
          </Tile>

          <Tile area="top" title="Most suspicious" icon="eye">
            <TopEvent row={top} onView={onView} />
          </Tile>

          <Tile area="high" title="High scores" icon="info">
            <p className="tile-hero">{high}</p>
            <p className="tile-note">
              of {scored} scored {scored === 1 ? "event" : "events"} reached {HIGH_SCORE} or more
            </p>
            <span className="rank-track tile-foot" aria-hidden="true">
              <span className="rank-fill is-peak" style={{ width: `${scored ? (high / scored) * 100 : 0}%` }} />
            </span>
          </Tile>

          <Tile area="camera" title="Camera" icon="camera">
            <p className="tile-status">
              <span className={`camera-dot is-${liveState ?? "off"}`} aria-hidden="true" />
              {camera.title}
            </p>
            <p className="tile-note">{camera.text}</p>
            <button type="button" className="secondary-btn tile-foot" onClick={go("#/live")}>
              Open Live
              <Icon name="arrowRight" size={16} />
            </button>
          </Tile>

          <Tile area="behaviors" title="Behaviors" icon="user">
            <Behaviors events={events} />
          </Tile>

          <Tile
            area="videos"
            title="Videos"
            icon="film"
            action={<a className="link-btn" href="#/results">View all</a>}
          >
            <Videos jobs={jobs.filter((job) => isRunning(job) || new Date(job.created_at ?? 0).getTime() >= start)} />
          </Tile>

          <Tile
            area="latest"
            title="Latest events"
            icon="inbox"
            action={<a className="link-btn" href="#/logs">View all</a>}
          >
            {events.length === 0 ? (
              <p className="tile-empty">No events in this period.</p>
            ) : (
              <ul className="latest-list">
                {events.slice(0, LATEST).map((row, i) => {
                  const media = clipOf(row) ?? snapshotOf(row);
                  return (
                    <li key={`${eventKey(row)}-${i}`}>
                      <span className="latest-text">
                        <strong>{behaviorLabel(row.behavior)}</strong>
                        <span>
                          {who(row)} · {formatEventTime(row.timestamp)}
                        </span>
                      </span>
                      <span className="latest-score" data-tooltip="Suspicious score">{row.suspicious_score ?? "—"}</span>
                      {media && (
                        <button
                          type="button"
                          className="event-icon-btn tone tone-violet"
                          aria-label={media.kind === "video" ? "Play clip" : "View snapshot"}
                          data-tooltip={media.kind === "video" ? "Play clip" : "View snapshot"}
                          onClick={() => onView(media)}
                        >
                          <Icon name={media.kind === "video" ? "film" : "image"} size={16} />
                        </button>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </Tile>
        </div>
      </>
    );
  }

  return (
    <div style={{ display: active ? "block" : "none" }}>
      <div className="dash-head">
        <h2>Dashboard</h2>
        <div className="tf-seg dash-range" role="group" aria-label="Period">
          {RANGES.map((r) => (
            <button key={r.value} type="button" className={range === r.value ? "is-on" : undefined} aria-pressed={range === r.value} onClick={() => setRange(r.value)}>
              {r.label}
            </button>
          ))}
        </div>
      </div>
      {data && failed && (
        <p className="state-stale" role="status">
          <Icon name="info" size={16} />
          Couldn't refresh the dashboard. Showing the last loaded data.
          <button type="button" className="link-btn" onClick={retry}>
            Try again
          </button>
        </p>
      )}
      {data ? (
        renderTiles(data)
      ) : failed ? (
        <StateView
          kind="error"
          title="Couldn't load the dashboard"
          description="Check that the server is running, then try again."
          action={
            <button type="button" className="secondary-btn" onClick={retry}>
              <Icon name="refresh" size={16} />
              Try again
            </button>
          }
        />
      ) : (
        <DashboardSkeleton />
      )}
    </div>
  );
}
