import { useState } from "react";
import type { ReactNode } from "react";
import { BarChart } from "../../components/BarChart";
import { BehaviorChart } from "../../components/BehaviorChart";
import { Donut, type Slice } from "../../components/Donut";
import { Icon, type IconName } from "../../components/Icon";
import { active as isRunning } from "../../components/JobStatus";
import { ReviewQueue } from "../../components/ReviewQueue";
import { DashboardSkeleton } from "../../components/Skeleton";
import { StateView } from "../../components/StateView";
import { useDashboardData } from "../../hooks/useDashboardData";
import type { EventVerdicts } from "../../hooks/useEventVerdicts";
import { behaviorLabel } from "../../lib/behaviors";
import {
  EVENT_LIMIT,
  HIGH_SCORE,
  RANGES,
  accuracyOf,
  bucketEvents,
  countBehaviors,
  countSeats,
  countVideoBehaviors,
  rangeStart,
  summarize,
  type DashboardRange,
} from "../../lib/dashboard";
import { verdictOf, type MediaItem } from "../../lib/events";
import { percent } from "../../lib/format";
import type { LiveState } from "../../lib/liveState";
import type { AnalysisJob, EventRow } from "../../types";

const MAX_BEHAVIORS = 8;
const MAX_SLICES = 4; // in a donut, the last one being "Other"

const CAMERA: Record<LiveState | "off", { title: string; text: string }> = {
  live: { title: "Live", text: "Analysis is running" },
  connecting: { title: "Connecting…", text: "Waiting for the first frame" },
  ready: { title: "Camera on", text: "Analysis is not running" },
  off: { title: "Off", text: "Nothing is being monitored" },
};

const go = (hash: string) => () => {
  window.location.hash = hash;
};

function Tile({
  area,
  title,
  icon,
  badge,
  action,
  children,
}: {
  area: string;
  title: string;
  icon: IconName;
  badge?: number;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className={`tile tile-${area}`} aria-label={title}>
      <header className="tile-head">
        <Icon name={icon} size={16} />
        <h3>{title}</h3>
        {badge ? <span className="logs-tab-count">{badge}</span> : null}
        {action}
      </header>
      {children}
    </section>
  );
}

/** The most common ones by name, the rest together. Expects them sorted. */
function toSlices(all: Slice[]): Slice[] {
  if (all.length <= MAX_SLICES) return all;
  const own = all.slice(0, MAX_SLICES - 1);
  return [...own, { name: "Other", count: all.slice(own.length).reduce((sum, s) => sum + s.count, 0) }];
}

/** How much of something already has a ✓/✗. */
function Checked({ total, open }: { total: number; open: number }) {
  return (
    <div className="tile-foot" data-tooltip={`${total - open} checked, ${open} left`}>
      <p className="tile-note">
        {percent(total - open, total)} checked, {open} of {total} left
      </p>
      <span className="rank-track" aria-hidden="true">
        <span className="rank-fill is-peak" style={{ width: `${((total - open) / total) * 100}%` }} />
      </span>
    </div>
  );
}

function Behaviors({ events }: { events: EventRow[] }) {
  const all = countBehaviors(events);
  if (all.length === 0) return <p className="tile-empty">No behaviors in this period.</p>;
  return (
    <>
      <BehaviorChart rows={all.slice(0, MAX_BEHAVIORS)} events={events.length} />
      <p className="tile-note tile-foot">
        {all.length > MAX_BEHAVIORS && `+${all.length - MAX_BEHAVIORS} more. `}Share of all events. An event can have several behaviors.
      </p>
    </>
  );
}

function Seats({ events }: { events: EventRow[] }) {
  const all = countSeats(events);
  if (all.length === 0) {
    return (
      <p className="tile-empty">
        {events.length === 0 ? "No events in this period." : "No event has a seat yet. Set the seats on the Live page to see them here."}
      </p>
    );
  }
  const unseated = events.length - all.reduce((sum, s) => sum + s.count, 0);
  const top = all.reduce((best, s) => ((s.top ?? -1) > (best.top ?? -1) ? s : best));
  return (
    <>
      <Donut label={all[0].seat} slices={toSlices(all.map(({ seat, count }) => ({ name: seat, count })))} />
      <p className="tile-note tile-foot">
        {top.top !== null && `Highest score: ${top.top}, ${top.seat}. `}
        {unseated > 0 && `${unseated} ${unseated === 1 ? "event has" : "events have"} no seat.`}
      </p>
    </>
  );
}

function Accuracy({ events, verdicts }: { events: EventRow[]; verdicts: EventVerdicts }) {
  const { checked, correct, worst } = accuracyOf(events, verdicts.given);
  if (checked === 0) return <p className="tile-empty">Mark events as correct or wrong to see how reliable the detections are.</p>;
  return (
    <>
      <Donut
        label={`${correct} of ${checked}`}
        legend={false}
        slices={[{ name: `${correct} correct`, count: correct }, { name: `${checked - correct} wrong`, count: checked - correct }]}
      />
      <p className="tile-note">
        {worst
          ? `Most often wrong: ${behaviorLabel(worst.behavior)}, ${worst.wrong} of ${worst.checked}.`
          : "None of the checked events was wrong."}
      </p>
    </>
  );
}

/** How many of the finished videos had anything in them. */
function Videos({ jobs }: { jobs: AnalysisJob[] }) {
  const done = jobs.filter((job) => job.status === "done");
  const found = done.filter((job) => Object.keys(job.summary?.by_behavior ?? {}).length > 0).length;
  const running = jobs.filter(isRunning).length;
  const failed = jobs.filter((job) => job.status === "failed").length;
  return (
    <>
      {done.length > 0 ? (
        <Donut
          label="detected"
          slices={[{ name: "With detections", count: found }, { name: "No detections", count: done.length - found }]}
        />
      ) : (
        <div className="tile-empty">
          <p>No video was analyzed in this period.</p>
          <a className="link-btn" href="#/analysis">Analyze a video</a>
        </div>
      )}
      {running + failed > 0 && (
        <p className="tile-note tile-foot">
          {running > 0 && `${running} in progress. `}
          {failed > 0 && <span className="tile-bad">{failed} failed.</span>}
        </p>
      )}
    </>
  );
}

/** What was detected in the finished videos, and how much of it has a ✓/✗. */
function FoundInVideos({ jobs }: { jobs: AnalysisJob[] }) {
  const done = jobs.filter((job) => job.status === "done");
  const all = countVideoBehaviors(done);
  if (all.length === 0) {
    return <p className="tile-empty">{done.length === 0 ? "No video was analyzed in this period." : "Nothing was detected in these videos."}</p>;
  }
  const slices = toSlices(all.map(({ behavior, count }) => ({ name: behaviorLabel(behavior), count })));
  const total = done.reduce((sum, job) => sum + (job.detections ?? 0), 0);
  const open = done.reduce((sum, job) => sum + (job.unchecked ?? 0), 0);
  return (
    <>
      <Donut label={slices[0].name} slices={slices} />
      {/* Not sent by a server from before this count existed. */}
      {total > 0 && <Checked total={total} open={open} />}
    </>
  );
}

/** What the owner has to look at now, then how the period went. */
export default function Dashboard({
  active,
  liveState,
  verdicts,
  onView,
}: {
  active: boolean;
  liveState: LiveState | null;
  verdicts: EventVerdicts;
  onView: (item: MediaItem | null) => void;
}) {
  const [range, setRange] = useState<DashboardRange>("7d");
  const { data, failed, retry } = useDashboardData(active);

  function renderTiles({ events: all, jobs }: { events: EventRow[]; jobs: AnalysisJob[] }) {
    const now = Date.now();
    const { events, truncated, previous, high } = summarize(all, range, now);
    const period = RANGES.find((r) => r.value === range)!;
    const change = previous === null ? null : events.length - previous;
    const reviewable = high.filter((row) => row.id);
    const waiting = reviewable.filter((row) => !verdictOf(row, verdicts.given)).length;
    const camera = CAMERA[liveState ?? "off"];
    const start = rangeStart(range, now);
    const periodJobs = jobs.filter((job) => isRunning(job) || new Date(job.created_at ?? 0).getTime() >= start);

    return (
      <>
        {truncated && (
          <p className="tile-note dash-note">Based on the latest {EVENT_LIMIT} events. This period has more.</p>
        )}
        <div className="bento">
          <Tile
            area="review"
            title="Needs review"
            icon="eye"
            badge={waiting}
            action={<a className="link-btn" href="#/logs">Event Log</a>}
          >
            <p className="tile-note">Live events that scored {HIGH_SCORE} or more and are not checked yet, highest first.</p>
            <ReviewQueue events={high} verdicts={verdicts} onView={onView} />
            {reviewable.length > 0 && <Checked total={reviewable.length} open={waiting} />}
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

          <Tile area="accuracy" title="Accuracy" icon="check">
            <Accuracy events={events} verdicts={verdicts} />
          </Tile>

          <Tile area="events" title="Live events" icon="inbox">
            <div className="tile-row">
              <p className="tile-hero">{events.length}</p>
              {change !== null && previous! > 0 && (
                <span className="tile-change">
                  {change > 0 ? "+" : change < 0 ? "−" : ""}
                  {Math.round((Math.abs(change) / previous!) * 100)}%
                </span>
              )}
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

          <Tile area="behaviors" title="Behaviors" icon="bell">
            <Behaviors events={events} />
          </Tile>

          <Tile area="seats" title="Seats with most events" icon="user">
            <Seats events={events} />
          </Tile>

          <Tile area="videos" title="Videos" icon="film">
            <Videos jobs={periodJobs} />
          </Tile>

          <Tile
            area="found"
            title="Found in videos"
            icon="search"
            action={<a className="link-btn" href="#/results">View results</a>}
          >
            <FoundInVideos jobs={periodJobs} />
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
