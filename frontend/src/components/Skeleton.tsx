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

export function EventsTableSkeleton() {
  return (
    <Loading label="Loading events…">
      <div className="log-table-wrap is-loading">
        <table className="log-table events-table">
          <thead>
            <tr>
              <th className="log-select"><Bone w={17} h={17} r={4} /></th>
              {["Time", "Person", "Behavior", "Confidence", "Media", "Correct?", ""].map((h) => <th key={h}>{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows(10).map((i) => (
              <tr key={i}>
                <td className="log-select"><Bone w={17} h={17} r={4} /></td>
                <td><TimeBones /></td>
                <td>
                  <span className="person-cell">
                    <Bone w={48} h={48} r={10} />
                    <span className="bone-stack">
                      <Bone w={78} />
                      <Bone w={92} h={9} />
                    </span>
                  </span>
                </td>
                <td><Bone w={vary(i, [112, 94, 134])} h={26} r={999} /></td>
                <td><Bone w={96} h={8} r={999} /></td>
                <td className="event-links">
                  <Bone w={64} h={48} r={6} />
                  <Bone w={34} h={34} r={9} />
                </td>
                <td><Bone w={74} h={26} r={6} /></td>
                <td><Bone w={34} h={34} r={9} /></td>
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
              {["Uploaded", "File", "Behaviors", "Events", "Media", "Action"].map((h) => <th key={h}>{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows(6).map((i) => (
              <tr key={i}>
                <td className="log-select"><Bone w={17} h={17} r={4} /></td>
                <td><TimeBones /></td>
                <td><Bone w={vary(i, [180, 130, 220])} /></td>
                <td>
                  <span className="video-behaviors">
                    <Bone w={vary(i, [110, 90, 124])} h={26} r={999} />
                    {i % 3 !== 1 && <Bone w={92} h={26} r={999} />}
                  </span>
                </td>
                <td><Bone w={20} /></td>
                <td><Bone w={67} h={28} r={999} /></td>
                <td><Bone w={34} h={34} r={9} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="log-pagination"><Bone w={140} /></div>
    </Loading>
  );
}

/** `manage`: rows with a select box and a delete button, as on the Results page. */
function JobRows({ manage = false }: { manage?: boolean }) {
  return (
    <ul className="events-list is-loading">
      {rows(5).map((i) => (
        <li key={i} className={manage ? "result-item" : undefined}>
          {manage && <Bone w={17} h={17} r={4} />}
          <span className={manage ? "bone-row result-open" : "bone-row"}>
            <Bone w={vary(i, [120, 168, 96])} h={14} />
            <Bone w={vary(i, [150, 130])} h={10} />
          </span>
          <span className="event-links">
            <Bone w={vary(i, [64, 92])} h={26} r={999} />
            {manage && <Bone w={34} h={34} r={9} />}
          </span>
        </li>
      ))}
    </ul>
  );
}

export function JobListSkeleton() {
  return (
    <Loading label="Loading your uploads…">
      <ul className="job-list is-loading">
        {rows(4).map((i) => (
          <li key={i} className="job-row">
            <Bone w={40} h={40} r={10} />
            <span className="bone-stack">
              <Bone w={vary(i, [180, 130, 220])} h={14} />
              <Bone w={vary(i, [110, 140])} h={10} />
            </span>
            <Bone w={vary(i, [52, 84])} h={24} r={999} />
          </li>
        ))}
      </ul>
    </Loading>
  );
}

/** Includes the search/status toolbar and select-all bar, which appear with the data. */
export function ResultsSkeleton() {
  return (
    <Loading label="Loading analysis results…">
      <div className="log-toolbar">
        {[120, 50].map((w) => (
          <span key={w} className="bone-field">
            <Bone w={w} />
            <Bone w={220} h={38} r={8} />
          </span>
        ))}
      </div>
      <div className="bulk-bar"><Bone w={160} h={23} r={6} /></div>
      <JobRows manage />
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
              <Bone w={34} h={34} r={10} />
              <Bone w={34} h={34} r={10} />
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
        {["events", "top", "high", "camera", "behaviors", "videos", "latest"].map((area) => (
          <div key={area} className={`tile tile-${area}`}>
            <Bone w={110} h={14} />
            <Bone w={72} h={34} r={8} />
            {(area === "events" || area === "top") && <span className="bone tile-bone" />}
            {(area === "behaviors" || area === "latest" || area === "videos") && rows(4).map((i) => <Bone key={i} w="100%" h={22} />)}
            {(area === "high" || area === "camera") && <Bone w="80%" />}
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
