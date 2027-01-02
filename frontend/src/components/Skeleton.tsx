import type { ReactNode } from "react";
import { readNavCollapsed } from "../lib/navCollapsed";

/**
 * Loading placeholders. Each one reuses the layout classes of the content it
 * stands in for, so nothing jumps when the data arrives.
 */
function Bone({ w, h = 12, r }: { w: number | string; h?: number; r?: number }) {
  return <span className="bone" style={{ width: w, height: h, borderRadius: r }} />;
}

/** Announces the wait once; the bones themselves are decoration. */
function Loading({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div role="status" aria-busy="true">
      <span className="visually-hidden">{label}</span>
      <div aria-hidden="true">{children}</div>
    </div>
  );
}

const rows = (n: number) => Array.from({ length: n }, (_, i) => i);
/** Uneven widths read as text rather than as a grid of identical bars. */
const vary = (i: number, widths: number[]) => widths[i % widths.length];

function TimeBones() {
  return (
    <span className="bone-stack">
      <Bone w={62} />
      <Bone w={72} h={9} />
    </span>
  );
}

function ActionBones() {
  return (
    <td className="log-actions">
      <div className="row-actions"><Bone w={34} h={34} r={10} /><Bone w={34} h={34} r={10} /></div>
    </td>
  );
}

export function EventsTableSkeleton() {
  return (
    <Loading label="Loading events…">
      <div className="log-table-wrap is-loading">
        <table className="log-table events-table">
          <thead>
            <tr>
              <th className="log-select"><Bone w={17} h={17} r={4} /></th>
              {["Behavior", "Person", "Detected", "Confidence", "Review"].map((h) => <th key={h}>{h}</th>)}
              <th className="log-actions">Actions</th>
            </tr>
          </thead>
          <tbody>
            {rows(10).map((i) => (
              <tr key={i}>
                <td className="log-select"><Bone w={17} h={17} r={4} /></td>
                <td>
                  <div className="event-what">
                    <Bone w={80} h={48} r={8} />
                    <Bone w={vary(i, [112, 94, 134])} h={24} r={999} />
                  </div>
                </td>
                <td>
                  <span className="bone-stack">
                    <Bone w={78} />
                    <Bone w={92} h={9} />
                  </span>
                </td>
                <td><TimeBones /></td>
                <td><Bone w={96} h={8} r={999} /></td>
                <td className="log-review">
                  <span className="verdict-cell"><Bone w={92} h={34} r={10} /><Bone w={84} h={34} r={10} /></span>
                </td>
                <ActionBones />
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="log-pagination">
        <Bone w={140} />
        <Bone w={146} h={32} r={6} />
      </div>
    </Loading>
  );
}

export function VideosTableSkeleton() {
  return (
    <Loading label="Loading videos…">
      <div className="log-table-wrap is-loading">
        <table className="log-table videos-table">
          <thead>
            <tr>
              <th className="log-select"><Bone w={17} h={17} r={4} /></th>
              {["Video", "Uploaded", "Behaviors", "Events"].map((h) => <th key={h}>{h}</th>)}
              <th className="log-actions">Actions</th>
            </tr>
          </thead>
          <tbody>
            {rows(6).map((i) => (
              <tr key={i}>
                <td className="log-select"><Bone w={17} h={17} r={4} /></td>
                <td><Bone w={vary(i, [180, 130, 220])} /></td>
                <td><TimeBones /></td>
                <td>
                  <span className="video-behaviors">
                    <Bone w={vary(i, [110, 90, 124])} h={26} r={999} />
                    {i % 3 !== 1 && <Bone w={92} h={26} r={999} />}
                  </span>
                </td>
                <td><Bone w={20} /></td>
                <ActionBones />
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="log-pagination"><Bone w={140} /></div>
    </Loading>
  );
}

function JobRows({ manage = false }: { manage?: boolean }) {
  return (
    <div className="log-table-wrap jobs-wrap is-loading">
      <table className="log-table jobs-table">
        <thead>
          <tr>
            {manage && <th className="log-select"><Bone w={17} h={17} r={4} /></th>}
            <th className="job-video">Video</th>
            <th className="job-uploaded">Uploaded</th>
            <th className="job-result">Result</th>
            <th className="job-status">Status</th>
            <th className="log-actions">Actions</th>
          </tr>
        </thead>
        <tbody>
          {rows(5).map((i) => (
            <tr key={i}>
              {manage && <td className="log-select"><Bone w={17} h={17} r={4} /></td>}
              <td className="job-video">
                <div className="job-file"><Bone w={40} h={40} r={10} /><Bone w={vary(i, [150, 110, 180])} h={14} /></div>
              </td>
              <td className="job-uploaded"><TimeBones /></td>
              <td className="job-result"><Bone w={vary(i, [150, 110])} h={24} r={999} /></td>
              <td className="job-status"><Bone w={56} h={24} r={999} /></td>
              <td className="log-actions">
                <div className="row-actions"><Bone w={34} h={34} r={10} />{manage && <Bone w={34} h={34} r={10} />}</div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function JobListSkeleton() {
  return (
    <Loading label="Loading your uploads…">
      <JobRows />
    </Loading>
  );
}

export function ResultsSkeleton() {
  return (
    <Loading label="Loading analysis results…">
      <div className="results-bar">
        <span className="results-all"><Bone w={60} /></span>
        <Bone w={300} h={40} r={20} />
        <Bone w={150} h={40} r={20} />
      </div>
      <JobRows manage />
    </Loading>
  );
}

export function ResultDetailSkeleton() {
  return (
    <Loading label="Loading this result…">
      <div className="result-head">
        <Bone w={90} h={14} />
        <div className="result-title"><span className="bone-stack"><Bone w={220} h={20} /><Bone w={260} h={10} /></span></div>
      </div>
      <div className="result-grid">
        <span className="bone result-video-bone" />
        <div className="result-side">
          <Bone w={120} h={18} />
          {rows(5).map((i) => (
            <span key={i} className="bone-row">
              <Bone w={62} h={28} r={999} />
              <Bone w={vary(i, [150, 190, 120])} h={24} r={999} />
            </span>
          ))}
        </div>
      </div>
    </Loading>
  );
}

export function RecentEventsSkeleton() {
  return (
    <Loading label="Loading recent events…">
      <ul className="roster-list is-loading">
        {rows(6).map((i) => (
          <li key={i} className="roster-item">
            <span className="bone-stack">
              <Bone w={vary(i, [88, 66, 110])} h={14} />
              <Bone w={vary(i, [170, 150])} h={10} />
            </span>
            <span className="event-actions">
              <Bone w={92} h={34} r={10} />
              <Bone w={88} h={34} r={10} />
              <span className="event-media">
                <Bone w={34} h={34} r={10} />
                <Bone w={34} h={34} r={10} />
              </span>
            </span>
          </li>
        ))}
      </ul>
    </Loading>
  );
}

export function DashboardSkeleton() {
  return (
    <Loading label="Loading dashboard…">
      <div className="bento">
        {["review", "camera", "accuracy", "events", "behaviors", "seats", "videos", "found"].map((area) => (
          <div key={area} className={`tile tile-${area}`}>
            <Bone w={110} h={14} />
            {(area === "review" || area === "events") && <span className="bone tile-bone" />}
            {(area === "seats" || area === "behaviors") && rows(4).map((i) => <Bone key={i} w="100%" h={22} />)}
            {(area === "camera" || area === "accuracy") && <Bone w={120} h={30} r={8} />}
            {(area === "videos" || area === "found") && <span className="bone tile-bone" />}
          </div>
        ))}
      </div>
    </Loading>
  );
}

/** First paint, while the session is being checked. Fades in late so a fast answer shows nothing. */
export function AppSkeleton() {
  return (
    <div className="app-skeleton">
      <Loading label="Loading…">
        <div className={readNavCollapsed() ? "app-shell collapsed" : "app-shell"}>
          <div className="app-header">
            <div className="header-left">
              <span className="header-logo">
                <Bone w={36} h={36} r={10} />
                <Bone w={134} h={14} />
              </span>
            </div>
            <div className="header-right"><Bone w={90} h={36} r={999} /></div>
          </div>
          <div className="sidebar">
            <div className="sidebar-nav">
              {rows(4).map((i) => <span key={i} className="nav-btn"><Bone w="100%" h={22} r={6} /></span>)}
            </div>
          </div>
          <div className="content">
            <div className="content-inner">
              <div className="events-panel logs-page">
                <div className="events-head"><Bone w={180} h={22} /></div>
                <JobRows />
              </div>
            </div>
          </div>
        </div>
      </Loading>
    </div>
  );
}
