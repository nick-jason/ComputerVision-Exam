import { useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import { analysisVideoUrl, clearEvents, deleteEvent, fetchAnalysisJobs, fetchEvents,fetchQuickLoginEnabled, fileUrl, login, logout, me, quickLogin } from "./api";
import { behaviorLabel } from "./lib/behaviors";
import Analysis from "./pages/Analysis";
import Results from "./pages/Results";
import { ConfirmDialog, Modal } from "./components/Modal";
import { ThemeToggle } from "./components/ThemeToggle";
import { useLiveSession } from "./hooks/useLiveSession";
import { useTheme } from "./lib/theme";
import type { AnalysisJob, EventRow, User } from "./types";

const LOG_PAGE_SIZE = 25;
const SIDEBAR_EVENTS = 8;

type Page = "live" | "logs" | "analysis" | "results";
// Hash routes so back/forward, refresh and bookmarks keep the current page.
const pageFromHash = (): Page =>
  window.location.hash === "#/logs"
    ? "logs"
    : window.location.hash === "#/analysis"
      ? "analysis"
      : window.location.hash.startsWith("#/results")
        ? "results"
        : "live";

function Brand() {
  return (
    <div className="brand">
      <span className="brand-mark" aria-hidden="true" />
      <span className="brand-text">
        <span className="brand-name">LiveComputerVision</span>
        <span className="brand-sub">Vision console</span>
      </span>
    </div>
  );
}

function NavIcon({ kind }: { kind: Page }) {
  const common = {
    viewBox: "0 0 24 24",
    width: 20,
    height: 20,
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
  };
  if (kind === "live") {
    return (
      <svg {...common}>
        <rect x="3" y="7" width="12" height="10" rx="2" />
        <path d="M15 10.5l6-3v9l-6-3" />
      </svg>
    );
  }
  if (kind === "analysis") {
    return (
      <svg {...common}>
        <path d="M12 15V4m0 0L8 8m4-4l4 4" />
        <path d="M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4" />
      </svg>
    );
  }
  if (kind === "results") {
    return (
      <svg {...common}>
        <path d="M5 20v-6M11 20V6M17 20v-9" />
        <path d="M3 20h18" />
      </svg>
    );
  }
  return (
    <svg {...common}>
      <path d="M9 6h12M9 12h12M9 18h12" />
      <circle cx="4" cy="6" r="1.3" fill="currentColor" stroke="none" />
      <circle cx="4" cy="12" r="1.3" fill="currentColor" stroke="none" />
      <circle cx="4" cy="18" r="1.3" fill="currentColor" stroke="none" />
    </svg>
  );
}

export default function App() {
  const [theme, toggleTheme] = useTheme();
  const [user, setUser] = useState<User | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [loginError, setLoginError] = useState<string | null>(null);
  const [loggingIn, setLoggingIn] = useState(false);
  const [quickEnabled, setQuickEnabled] = useState<boolean | null>(null);

  const [events, setEvents] = useState<EventRow[]>([]);
  const [eventsMsg, setEventsMsg] = useState<string | null>(null);
  const [page, setPage] = useState<Page>(pageFromHash);
  const [allEvents, setAllEvents] = useState<EventRow[]>([]);
  const [jobs, setJobs] = useState<AnalysisJob[]>([]);
  const [logSearch, setLogSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [behaviorFilter, setBehaviorFilter] = useState("all");
  const [logPage, setLogPage] = useState(1);
  const [deleteTarget, setDeleteTarget] = useState<EventRow | null>(null);
  const [clearLogOpen, setClearLogOpen] = useState(false);
  const [viewer, setViewer] = useState<{ kind: "image" | "video"; url: string; title: string } | null>(null);
  const [navCollapsed, setNavCollapsed] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem("lcv-nav-collapsed") === "1";
    } catch {
      return false;
    }
  });

  const {
    streaming,
    status,
    latest,
    mirror,
    beepOn,
    cameraOn,
    alertLog,
    videoRef,
    canvasRef,
    handleMirrorChange,
    handleBeepChange,
    startAnalysis,
    stopAnalysis,
    handleStopCamera,
    clearAlertLog,
    reset,
  } = useLiveSession(user, () => {
    if (user?.role === "owner") void loadEvents().catch(() => undefined);
  });

  useEffect(() => {
    let cancelled = false;
    me()
      .then((current) => {
        if (!cancelled) setUser(current);
      })
      .catch(() => undefined)
      .finally(() => {
        if (!cancelled) setAuthChecked(true);
      });
    fetchQuickLoginEnabled()
      .then((enabled) => {
        if (!cancelled) setQuickEnabled(enabled);
      })
      .catch(() => {
        if (!cancelled) setQuickEnabled(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const onHash = () => setPage(pageFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    if (user?.role === "owner") {
      loadEvents().catch(() => undefined);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user]);

  // Keep the owner's event log current without pressing Refresh: poll the
  // persisted log every 3s (rows land server-side at event finish/flush).
  useEffect(() => {
    if (user?.role !== "owner") return;
    const timer = window.setInterval(() => {
      void loadEvents(true);
      if (page === "logs") void loadAllEvents(true);
    }, 3000);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, page]);

  useEffect(() => {
    if (user?.role === "owner" && page === "logs") {
      void loadAllEvents(true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, page]);

  // Debounce the log search so typing does not refilter on every keystroke.
  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(logSearch), 250);
    return () => window.clearTimeout(timer);
  }, [logSearch]);

  async function loadEvents(silent = false): Promise<void> {
    try {
      setEvents(await fetchEvents(30));
      setEventsMsg(null);
    } catch (err) {
      if (!silent) {
        setEventsMsg(err instanceof Error ? err.message : "Could not load events");
      }
    }
  }

  function openSnapshot(row: EventRow): void {
    const url = fileUrl(row.snapshot_url);
    if (url) {
      setViewer({ kind: "image", url, title: `Snapshot · ${behaviorLabel(row.behavior)} · ${row.timestamp.replace("T", " ")}` });
    }
  }

  function openClip(row: EventRow): void {
    const url = fileUrl(row.clip_url);
    if (url) {
      setViewer({ kind: "video", url, title: `Clip · ${behaviorLabel(row.behavior)} · ${row.timestamp.replace("T", " ")}` });
    }
  }

  async function loadAllEvents(silent = false): Promise<void> {
    fetchAnalysisJobs().then(setJobs).catch(() => undefined);
    try {
      setAllEvents(await fetchEvents(500));
      if (!silent) setEventsMsg(null);
    } catch (err) {
      if (!silent) {
        setEventsMsg(err instanceof Error ? err.message : "Could not load events");
      }
    }
  }

  async function doClearOwnerLog(): Promise<void> {
    try {
      await clearEvents();
      setEvents([]);
      setAllEvents([]);
      setEventsMsg(null);
    } catch (err) {
      setEventsMsg(err instanceof Error ? err.message : "Could not clear the log");
    }
  }

  async function doDeleteOne(row: EventRow): Promise<void> {
    if (!row.id) return;
    try {
      await deleteEvent(row.id);
      setEvents((prev) => prev.filter((e) => e.id !== row.id));
      setAllEvents((prev) => prev.filter((e) => e.id !== row.id));
      setEventsMsg(null);
    } catch (err) {
      setEventsMsg(err instanceof Error ? err.message : "Could not delete this event");
    }
  }

  async function handleLogin(event: FormEvent): Promise<void> {
    event.preventDefault();
    setLoginError(null);
    setLoggingIn(true);
    try {
      const loggedIn = await login(username.trim(), password);
      setUser(loggedIn);
      setPassword("");
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setLoggingIn(false);
    }
  }

  async function handleQuickLogin(account: "owner" | "showcase"): Promise<void> {
    setLoginError(null);
    setLoggingIn(true);
    try {
      setUser(await quickLogin(account));
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : "Quick login failed");
    } finally {
      setLoggingIn(false);
    }
  }

  function toggleNav(): void {
    setNavCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem("lcv-nav-collapsed", next ? "1" : "0");
      } catch {
        // Non-fatal: collapse still works for this session.
      }
      return next;
    });
  }

  async function handleLogout(): Promise<void> {
    reset();
    await logout();
    setUser(null);
  }

  // NOTE: hooks must run unconditionally before the early returns below --
  // keep these useMemo calls above `if (!authChecked)` / `if (!user)`.
  const behaviorOptions = useMemo(
    () => Array.from(new Set(allEvents.map((e) => e.behavior))).sort(),
    [allEvents],
  );
  const filteredEvents = useMemo(() => {
    const needle = debouncedSearch.trim().toLowerCase();
    return allEvents.filter((row) => {
      if (behaviorFilter !== "all" && row.behavior !== behaviorFilter) return false;
      if (!needle) return true;
      const haystack = `${row.timestamp} ${row.behavior} #${row.track_id}`.toLowerCase();
      return haystack.includes(needle);
    });
  }, [allEvents, debouncedSearch, behaviorFilter]);
  const logPageCount = Math.max(1, Math.ceil(filteredEvents.length / LOG_PAGE_SIZE));
  const currentLogPage = Math.min(logPage, logPageCount); // deletes can shrink the list under us
  const visibleEvents = filteredEvents.slice(
    (currentLogPage - 1) * LOG_PAGE_SIZE,
    currentLogPage * LOG_PAGE_SIZE,
  );

  if (!authChecked) {
    return (
      <div className="page loading-state">
        <p>Loading…</p>
      </div>
    );
  }

  if (!user) {
    return (
      <div className="login-shell">
        <aside className="login-brand">
          <Brand />
          <h2>See what your camera sees.</h2>
          <p>Live pose and behavior analysis, video processing, and a searchable event log — in one console.</p>
          <ul className="login-features">
            <li><span className="dot" aria-hidden="true" />Live webcam analysis with pose overlay</li>
            <li><span className="dot" aria-hidden="true" />Upload videos for annotated replay</li>
            <li><span className="dot" aria-hidden="true" />Saved events with snapshots and clips</li>
          </ul>
          <p className="login-brand-foot">Pose · Behavior · Events</p>
        </aside>
        <div className="login-main">
          <div className="login-theme">
            <ThemeToggle theme={theme} onToggle={toggleTheme} />
          </div>
          <form className="login-card" onSubmit={handleLogin}>
            <h1>Sign in</h1>
            <p className="muted">Sign in to start live pose and behavior analysis.</p>
            {quickEnabled && (
              <>
                <div className="quick-login">
                  <button type="button" disabled={loggingIn} onClick={() => void handleQuickLogin("owner")}>
                    Continue as owner
                  </button>
                  <button
                    type="button"
                    className="showcase-btn"
                    disabled={loggingIn}
                    onClick={() => void handleQuickLogin("showcase")}
                  >
                    Continue as showcase
                  </button>
                </div>
                <p className="muted divider">or sign in with password</p>
              </>
            )}
            {quickEnabled === false && (
              <p className="muted small">One-click login is off on the server (LCV_ALLOW_QUICK_LOGIN).</p>
            )}
            <label>
              Username
              <input
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoComplete="username"
                required
              />
            </label>
            <label>
              Password
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
                required
              />
            </label>
            {loginError && <p className="error" role="alert">{loginError}</p>}
            <button type="submit" disabled={loggingIn}>
              {loggingIn ? "Signing in…" : "Sign in"}
            </button>
          </form>
        </div>
      </div>
    );
  }

  const isOwner = user.role === "owner";
  const view: Page = isOwner || page === "analysis" || page === "results" ? page : "live"; // showcase saves no live logs, but can use Analysis/Results
  const alertsNow = latest?.alerts ?? [];
  const activeNow = latest?.active_events ?? [];
  const showAlertBadge = alertsNow.length > 0 || activeNow.length > 0;
  const taggedPeople = (latest?.people ?? []).filter((p) => p.tags);
  const liveState = streaming ? (latest ? "live" : "connecting") : cameraOn ? "ready" : "idle";
  const liveStateLabel = { live: "Live", connecting: "Connecting…", ready: "Camera on", idle: "Idle" }[liveState];

  return (
    <div className={navCollapsed ? "app-shell collapsed" : "app-shell"}>
      <aside className="sidebar">
        <Brand />
        <nav className="sidebar-nav" aria-label="Pages">
          <span className="nav-group-label">Live</span>
          <a href="#/live" className={view === "live" ? "nav-btn active" : "nav-btn"} aria-current={view === "live" ? "page" : undefined} aria-label="Live" title="Live">
            <span className="nav-icon"><NavIcon kind="live" /></span>
            <span className="nav-label">Live</span>
          </a>
          {isOwner && (
            <a href="#/logs" className={view === "logs" ? "nav-btn active" : "nav-btn"} aria-current={view === "logs" ? "page" : undefined} aria-label="Event Log" title="Event Log">
              <span className="nav-icon"><NavIcon kind="logs" /></span>
              <span className="nav-label">Event Log</span>
            </a>
          )}
          <span className="nav-group-label">Video Analysis</span>
          <a href="#/analysis" className={view === "analysis" ? "nav-btn active" : "nav-btn"} aria-current={view === "analysis" ? "page" : undefined} aria-label="Video Analysis" title="Video Analysis">
            <span className="nav-icon"><NavIcon kind="analysis" /></span>
            <span className="nav-label">Video Analysis</span>
          </a>
          <a href="#/results" className={view === "results" ? "nav-btn active" : "nav-btn"} aria-current={view === "results" ? "page" : undefined} aria-label="Analysis Results" title="Analysis Results">
            <span className="nav-icon"><NavIcon kind="results" /></span>
            <span className="nav-label">Analysis Results</span>
          </a>
        </nav>
        <div className="sidebar-foot">
          <button
            type="button"
            className="secondary-btn collapse-btn"
            onClick={toggleNav}
            aria-expanded={!navCollapsed}
            aria-label={navCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            title={navCollapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              {navCollapsed ? <path d="M9 6l6 6-6 6" /> : <path d="M15 6l-6 6 6 6" />}
            </svg>
            <span className="nav-label">{navCollapsed ? "Expand" : "Collapse"}</span>
          </button>
          <ThemeToggle theme={theme} onToggle={toggleTheme} />
          <div className="user-chip">
            <span className="avatar" aria-hidden="true">{user.username.charAt(0)}</span>
            <span className="user-meta">
              <strong>{user.username}</strong>
              <span>{user.role}</span>
            </span>
          </div>
          <button type="button" className="secondary-btn logout-btn" onClick={handleLogout} aria-label="Log out" title="Log out">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M9 21H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3" />
              <path d="M16 17l5-5-5-5M21 12H9" />
            </svg>
            <span className="nav-label">Log out</span>
          </button>
        </div>
      </aside>

      <div className="content">
        <div className="content-inner">
      {!isOwner && (
        <p className="banner">
          Showcase demo: live analysis only — nothing is recorded or saved, and the session ends automatically after a few minutes.
        </p>
      )}

      <div className="layout" style={{ display: view === "live" ? "grid" : "none" }}>
        <div className="main-col">
          <div className="page-head">
            <p className="eyebrow">Live monitoring</p>
            <h2>Live analysis</h2>
            <p className="page-sub">Camera frames are analyzed on the server in real time. Detected behaviors appear here and in the event log.</p>
          </div>

          <div className="stage-card">
          <section
            className="stage"
            style={
              latest && latest.width && latest.height
                ? { aspectRatio: latest.width / latest.height }
                : undefined
            }
          >
            <video
              ref={videoRef}
              muted
              playsInline
              style={{ transform: mirror ? "scaleX(-1)" : "none" }}
            />
            <canvas ref={canvasRef} width={640} height={480} />
            <span className={`state-pill ${liveState}`}>{liveStateLabel}</span>
            <div className="badges">
              {latest?.recording && <span className="badge rec">● REC</span>}
              {showAlertBadge && <span className="badge alert">ALERT</span>}
            </div>
            {!cameraOn && (
              <div className="stage-empty">
                <span className="lens" aria-hidden="true" />
                <h3>Camera is off</h3>
                <p>Start analysis to see the live pose overlay. Frames stay in your browser until you start.</p>
                <button type="button" onClick={startAnalysis}>
                  Start analysis
                </button>
              </div>
            )}
          </section>

          <section className="controls">
            {!streaming ? (
              <button type="button" onClick={startAnalysis}>
                Start analysis
              </button>
            ) : (
              <button type="button" onClick={stopAnalysis}>
                Stop analysis
              </button>
            )}
            <button type="button" className="secondary-btn" disabled={!cameraOn} onClick={handleStopCamera}>
              Turn off camera
            </button>
            <span className="controls-spacer" />
            <label className="toggle-chip">
              <input type="checkbox" checked={mirror} onChange={(e) => handleMirrorChange(e.target.checked)} />
              Mirror view
            </label>
            <label className="toggle-chip">
              <input type="checkbox" checked={beepOn} onChange={(e) => handleBeepChange(e.target.checked)} />
              Beep on alert
            </label>
          </section>
          </div>

          <p className="status" aria-live="polite">{status}</p>
          {alertsNow.length > 0 && (
            <p className="alert-line" role="alert">
              Alert: {alertsNow.map((a) => `${behaviorLabel(a.behavior)} (#${a.track_id})`).join(", ")}
            </p>
          )}
          {latest && (
            <>
              <div className="kpi-grid" title={`Frame ${latest.seq ?? "-"}`}>
                <div className="kpi">
                  <span className="kpi-label">People</span>
                  <span className="kpi-value">{latest.people?.length ?? 0}</span>
                </div>
                <div className="kpi">
                  <span className="kpi-label">Pose inference</span>
                  <span className="kpi-value">{latest.infer_ms?.toFixed(0) ?? "-"}</span>
                  <span className="kpi-unit">ms</span>
                </div>
                <div className="kpi">
                  <span className="kpi-label">Total</span>
                  <span className="kpi-value">{latest.total_ms?.toFixed(0) ?? "-"}</span>
                  <span className="kpi-unit">ms</span>
                </div>
              </div>
              {taggedPeople.length > 0 && (
                <div className="stats">
                  {taggedPeople.map((p, index) => (
                    <span key={`${p.track_id}-${index}`} className="behavior-badge">
                      #{p.track_id ?? "?"} {p.tags}
                    </span>
                  ))}
                </div>
              )}
            </>
          )}

          <p className="muted small">
            Camera frames are sent to the server for analysis
            {isOwner ? "; event clips/snapshots are saved to your owner folder." : "; nothing is saved for the showcase account."}
          </p>
        </div>

        <aside className="side-col">
          {isOwner ? (
            <section className="events-panel">
              <div className="events-head">
                <div>
                  <h2>
                    Recent events <span className="live-dot" aria-hidden="true" title="Auto-updates every 3 seconds">●</span>
                  </h2>
                  <span className="log-subtitle">Updates automatically</span>
                </div>
                <a className="link-btn" href="#/logs">
                  View all →
                </a>
              </div>
              {eventsMsg && <p className="error">{eventsMsg}</p>}
              {events.length === 0 ? (
                <p className="muted">No events yet. Start analysis and trigger a behavior (e.g. phone use for a few seconds).</p>
              ) : (
                <ul className="events-list">
                  {events.slice(0, SIDEBAR_EVENTS).map((row, index) => (
                    <li key={`${row.timestamp}-${row.behavior}-${index}`}>
                      <div>
                        <strong>{behaviorLabel(row.behavior)}</strong>
                        <span className="muted small">
                          {" "}
                          #{row.track_id} · {row.duration_s.toFixed(1)}s
                        </span>
                        <div className="muted small">{row.timestamp.replace("T", " ")}</div>
                      </div>
                      <span className="event-links">
                        {fileUrl(row.snapshot_url) && (
                          <button type="button" className="link-btn" onClick={() => openSnapshot(row)}>
                            Snapshot
                          </button>
                        )}
                        {fileUrl(row.clip_url) && (
                          <button type="button" className="link-btn" onClick={() => openClip(row)}>
                            Clip
                          </button>
                        )}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          ) : (
            <section className="events-panel">
              <div className="events-head">
                <h2>Live session log</h2>
                <button
                  type="button"
                  className="secondary-btn"
                  disabled={alertLog.length === 0}
                  onClick={clearAlertLog}
                >
                  Clear
                </button>
              </div>
              {alertLog.length === 0 ? (
                <p className="muted">No alerts yet this session. Start analysis and trigger a behavior.</p>
              ) : (
                <ul className="events-list" aria-live="polite">
                  {alertLog.map((entry, index) => (
                    <li key={`${entry.time}-${index}`}>
                      <span>
                        {entry.time} · <strong>{entry.text}</strong>
                      </span>
                    </li>
                  ))}
                </ul>
              )}
              <p className="muted small">
                Showcase is live-only — this log stays in your browser and nothing is saved on the server.
              </p>
            </section>
          )}
        </aside>
      </div>
      {isOwner && (
        <section
          className="events-panel logs-page"
          style={{ display: view === "logs" ? "block" : "none" }}
        >
          <div className="events-head">
            <div>
              <h2>
                Event log <span className="live-dot" aria-hidden="true" title="Auto-updates every 3 seconds">●</span>
              </h2>
              <span className="log-subtitle">
                {filteredEvents.length} of {allEvents.length} saved events · updates automatically
              </span>
            </div>
            <button
              type="button"
              className="danger-btn"
              disabled={allEvents.length === 0}
              onClick={() => setClearLogOpen(true)}
            >
              Delete all…
            </button>
          </div>
          {eventsMsg && <p className="error">{eventsMsg}</p>}
          <div className="log-toolbar">
            <label>
              Search
              <input
                value={logSearch}
                onChange={(e) => {
                  setLogSearch(e.target.value);
                  setLogPage(1);
                }}
                placeholder="behavior, track, date..."
              />
            </label>
            <label>
              Behavior
              <select
                value={behaviorFilter}
                onChange={(e) => {
                  setBehaviorFilter(e.target.value);
                  setLogPage(1);
                }}
              >
                <option value="all">All behaviors</option>
                {behaviorOptions.map((behavior) => (
                  <option key={behavior} value={behavior}>
                    {behaviorLabel(behavior)}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {allEvents.length === 0 ? (
            <p className="muted">No saved events yet. Start analysis on the Live page and trigger a behavior.</p>
          ) : filteredEvents.length === 0 ? (
            <p className="muted">No events match the current search/filter.</p>
          ) : (
            <>
              <div className="log-table-wrap">
                <table className="log-table">
                  <thead>
                    <tr>
                      <th>Time</th>
                      <th>Behavior</th>
                      <th>Track</th>
                      <th>Duration</th>
                      <th>Confidence</th>
                      <th>Media</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visibleEvents.map((row, index) => (
                      <tr key={`${row.timestamp}-${row.behavior}-${index}`}>
                        <td className="log-time">{row.timestamp.replace("T", " ")}</td>
                        <td>
                          <span className="behavior-badge">{behaviorLabel(row.behavior)}</span>
                        </td>
                        <td>#{row.track_id}</td>
                        <td>{row.duration_s.toFixed(1)}s</td>
                        <td>{row.confidence.toFixed(2)}</td>
                        <td className="event-links">
                          {fileUrl(row.snapshot_url) && (
                            <button
                              type="button"
                              className="thumb-btn"
                              title="View snapshot"
                              onClick={() => openSnapshot(row)}
                            >
                              <img src={fileUrl(row.snapshot_url)} alt="snapshot" />
                            </button>
                          )}
                          {fileUrl(row.clip_url) && (
                            <button type="button" className="link-btn" onClick={() => openClip(row)}>
                              ▶ clip
                            </button>
                          )}
                          {!fileUrl(row.snapshot_url) && !fileUrl(row.clip_url) && <span className="muted">—</span>}
                        </td>
                        <td>
                          {row.id && (
                            <button
                              type="button"
                              className="link-btn delete-btn"
                              title="Permanently delete this log entry and its files"
                              onClick={() => setDeleteTarget(row)}
                            >
                              Delete
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="log-pagination">
                <button
                  type="button"
                  className="secondary-btn"
                  disabled={currentLogPage <= 1}
                  onClick={() => setLogPage(currentLogPage - 1)}
                >
                  Previous
                </button>
                <span>
                  Page {currentLogPage} of {logPageCount}
                </span>
                <button
                  type="button"
                  className="secondary-btn"
                  disabled={currentLogPage >= logPageCount}
                  onClick={() => setLogPage(currentLogPage + 1)}
                >
                  Next
                </button>
              </div>
            </>
          )}
          {jobs.some((job) => job.output_storage_path && job.status === "done") && (
            <>
              <h3>Analyzed videos</h3>
              <div className="log-table-wrap">
                <table className="log-table">
                  <thead>
                    <tr>
                      <th>Uploaded</th>
                      <th>File</th>
                      <th>Events</th>
                      <th>Media</th>
                    </tr>
                  </thead>
                  <tbody>
                    {jobs
                      .filter((job) => job.output_storage_path && job.status === "done")
                      .map((job) => (
                        <tr key={job.id}>
                          <td className="log-time">{job.created_at ? new Date(job.created_at).toLocaleString() : "—"}</td>
                          <td>{job.filename}</td>
                          <td>{Object.values(job.summary?.by_behavior ?? {}).reduce((sum, b) => sum + b.count, 0)}</td>
                          <td className="event-links">
                            <button
                              type="button"
                              className="link-btn"
                              // Direct first; the player retries converted if it cannot decode.
                              onClick={() => setViewer({ kind: "video", url: analysisVideoUrl(job.id).replace("?stream=1", ""), title: `Analyzed video · ${job.filename}` })}
                            >
                              ▶ video
                            </button>
                          </td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </section>
      )}
      <div style={{ display: view === "analysis" ? "block" : "none" }}>
        <Analysis />
      </div>
      <div style={{ display: view === "results" ? "block" : "none" }}>
        <Results />
      </div>
        </div>
      </div>
      {deleteTarget && (
        <ConfirmDialog
          title="Delete this event?"
          message={`Permanently delete this ${behaviorLabel(deleteTarget.behavior)} log (track #${deleteTarget.track_id})? Its snapshot/clip files will also be deleted. This cannot be undone.`}
          confirmLabel="Delete event"
          onConfirm={() => {
            const row = deleteTarget;
            setDeleteTarget(null);
            void doDeleteOne(row);
          }}
          onClose={() => setDeleteTarget(null)}
        />
      )}
      {clearLogOpen && (
        <ConfirmDialog
          title="Delete all event logs?"
          message="Permanently delete ALL event logs? This deletes the database rows, cloud storage copies, and the local snapshot/clip files. This cannot be undone."
          confirmLabel="Delete all logs"
          requireText="DELETE"
          onConfirm={() => {
            setClearLogOpen(false);
            void doClearOwnerLog();
          }}
          onClose={() => setClearLogOpen(false)}
        />
      )}
      {viewer && (
        <Modal title={viewer.title} onClose={() => setViewer(null)}>
          <div className="events-actions viewer-actions">
            <a className="link-btn" href={viewer.url.replace("?stream=1", "")} download>
              Download original
            </a>
          </div>
          {viewer.kind === "image" ? (
            <img src={viewer.url} alt={viewer.title} />
          ) : (
            // New clips are H.264 and play directly. Older ones fail to
            // decode, so retry through the server's converting stream.
            <video
              key={viewer.url}
              src={viewer.url}
              controls
              autoPlay
              onError={() => {
                if (!viewer.url.includes("?stream=1")) setViewer({ ...viewer, url: `${viewer.url}?stream=1` });
              }}
            />
          )}
        </Modal>
      )}
    </div>
  );
}
