import { useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import { analysisVideoUrl, deleteEvent, fetchAnalysisJobs, fetchEvents, fetchQuickLoginEnabled, fileUrl, login, logout, me, quickLogin } from "./api";
import { behaviorLabel, durationLines } from "./lib/behaviors";
import Analysis from "./pages/Analysis";
import Results from "./pages/Results";
import { ConfirmDialog, Modal } from "./components/Modal";
import { ThemeToggle } from "./components/ThemeToggle";
import { Icon } from "./components/Icon";
import { ConfidenceMeter } from "./components/ConfidenceMeter";
import { StateView } from "./components/StateView";
import { HeaderFilter } from "./components/HeaderFilter";
import { TooltipLayer } from "./components/TooltipLayer";
import { TimeFilter } from "./components/TimeFilter";
import { SeatOverlay, SeatPanel } from "./components/SeatEditor";
import { who } from "./lib/seats";
import { TIME_FILTER_ALL, inTimeRange, timeBounds, type TimeFilterValue, type TimeSort } from "./lib/timeFilter";
import { useLiveSession } from "./hooks/useLiveSession";
import { useTheme } from "./lib/theme";
import type { AnalysisJob, EventRow, User } from "./types";

const LOG_PAGE_SIZE = 25;
const SIDEBAR_EVENTS = 8;

/** "2026-12-17T11:08:15+00:00" → "17 Dec, 11:08:15" in the viewer's local time. */
function formatEventTime(ts: string): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts.replace("T", " ");
  const date = d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
  const time = d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
  return `${date}, ${time}`;
}

/** Event-log time cell: local date + time, no microseconds or UTC offset. */
function formatLogTime(ts: string): { date: string; time: string } {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return { date: "", time: ts.replace("T", " ") };
  return {
    date: d.toLocaleDateString(undefined, { day: "2-digit", month: "short", year: "numeric" }),
    time: d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }),
  };
}

/** Events younger than this get the pulsing NEW chip in the sidebar roster. */
const NEW_EVENT_MS = 60_000;
const eventKey = (row: EventRow): string => `${row.timestamp}-${row.behavior}-${row.track_id}`;
const isNewEvent = (row: EventRow, now: number): boolean => {
  const t = new Date(row.timestamp).getTime();
  return !Number.isNaN(t) && now - t < NEW_EVENT_MS;
};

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
  const [showPassword, setShowPassword] = useState(false);
  const [quickEnabled, setQuickEnabled] = useState<boolean | null>(null);

  const [events, setEvents] = useState<EventRow[]>([]);
  const [eventsMsg, setEventsMsg] = useState<string | null>(null);
  const [page, setPage] = useState<Page>(pageFromHash);
  const [allEvents, setAllEvents] = useState<EventRow[]>([]);
  // Event Log fetch: "loading" until the first answer, "error" only if it never
  // loaded. A failed background refresh keeps "ready" and sets logError.
  const [logStatus, setLogStatus] = useState<"loading" | "ready" | "error">("loading");
  const [logError, setLogError] = useState<string | null>(null);
  const [jobs, setJobs] = useState<AnalysisJob[]>([]);
  const [behaviorFilter, setBehaviorFilter] = useState("all");
  const [timeFilter, setTimeFilter] = useState<TimeFilterValue>(TIME_FILTER_ALL);
  const [timeSort, setTimeSort] = useState<TimeSort>("newest");
  const [logPage, setLogPage] = useState(1);
  const [deleteTarget, setDeleteTarget] = useState<EventRow | null>(null);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  const [bulkDeleteOpen, setBulkDeleteOpen] = useState(false);
  const [bulkDeleting, setBulkDeleting] = useState(false);
  const [viewer, setViewer] = useState<{ kind: "image" | "video"; url: string; title: string; key?: string } | null>(null);
  const [navCollapsed, setNavCollapsed] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem("lcv-nav-collapsed") === "1";
    } catch {
      return false;
    }
  });
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [editingSeats, setEditingSeats] = useState(false);
  const accountRef = useRef<HTMLDivElement>(null);

  const {
    streaming,
    status,
    latest,
    mirror,
    beepOn,
    cameraOn,
    alertLog,
    seats,
    setSeats,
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
    const onHash = () => {
      setPage(pageFromHash());
      setMobileNavOpen(false);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    if (!mobileNavOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobileNavOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mobileNavOpen]);

  // Account menu closes on an outside click or Escape.
  useEffect(() => {
    if (!accountOpen) return;
    const onPointer = (e: PointerEvent) => {
      if (!accountRef.current?.contains(e.target as Node)) setAccountOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setAccountOpen(false);
    };
    document.addEventListener("pointerdown", onPointer);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      window.removeEventListener("keydown", onKey);
    };
  }, [accountOpen]);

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
      if (page === "logs") void loadAllEvents();
    }, 3000);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, page]);

  useEffect(() => {
    if (user?.role === "owner" && page === "logs") {
      void loadAllEvents();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, page]);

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
      setViewer({ kind: "image", url, key: eventKey(row), title: `Snapshot · ${behaviorLabel(row.behavior)} · ${formatEventTime(row.timestamp)}` });
    }
  }

  function openClip(row: EventRow): void {
    const url = fileUrl(row.clip_url);
    if (url) {
      setViewer({ kind: "video", url, key: eventKey(row), title: `Clip · ${behaviorLabel(row.behavior)} · ${formatEventTime(row.timestamp)}` });
    }
  }

  async function loadAllEvents(): Promise<void> {
    fetchAnalysisJobs().then(setJobs).catch(() => undefined);
    try {
      setAllEvents(await fetchEvents(500));
      setLogStatus("ready");
      setLogError(null);
    } catch (err) {
      setLogError(err instanceof Error ? err.message : "Could not load events");
      setLogStatus((prev) => (prev === "ready" ? "ready" : "error"));
    }
  }

  function retryLoadLog(): void {
    if (logStatus === "error") setLogStatus("loading");
    void loadAllEvents();
  }

  function clearLogFilters(): void {
    setBehaviorFilter("all");
    setTimeFilter(TIME_FILTER_ALL);
    setLogPage(1);
  }

  async function doDeleteSelected(ids: string[]): Promise<void> {
    setBulkDeleting(true);
    const deleted = new Set<string>();
    let failed = 0;
    // No bulk endpoint: delete a few at a time so a big selection doesn't flood the server.
    for (let i = 0; i < ids.length; i += 5) {
      const batch = ids.slice(i, i + 5);
      const results = await Promise.allSettled(batch.map((id) => deleteEvent(id)));
      results.forEach((r, j) => (r.status === "fulfilled" ? deleted.add(batch[j]) : (failed += 1)));
    }
    setEvents((prev) => prev.filter((e) => !e.id || !deleted.has(e.id)));
    setAllEvents((prev) => prev.filter((e) => !e.id || !deleted.has(e.id)));
    setSelectedIds((prev) => new Set([...prev].filter((id) => !deleted.has(id))));
    setEventsMsg(failed ? `Could not delete ${failed} of ${ids.length} selected events.` : null);
    setBulkDeleting(false);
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

  // Hamburger: icon rail on desktop, slide-in drawer on narrow screens.
  function handleMenuToggle(): void {
    if (window.matchMedia("(max-width: 900px)").matches) setMobileNavOpen((open) => !open);
    else toggleNav();
  }

  async function handleLogout(): Promise<void> {
    setMobileNavOpen(false);
    setAccountOpen(false);
    reset();
    await logout();
    setUser(null);
    // Next login starts from the loading state, not the previous user's log.
    setAllEvents([]);
    setLogStatus("loading");
    setLogError(null);
  }

  // NOTE: hooks must run unconditionally before the early returns below --
  // keep these useMemo calls above `if (!authChecked)` / `if (!user)`.
  const behaviorOptions = useMemo(
    () => Array.from(new Set(allEvents.map((e) => e.behavior))).sort(),
    [allEvents],
  );
  // Drop selections for events that disappeared (deleted elsewhere / polling).
  useEffect(() => {
    setSelectedIds((prev) => {
      if (prev.size === 0) return prev;
      const alive = new Set(allEvents.map((e) => e.id).filter(Boolean) as string[]);
      const next = new Set([...prev].filter((id) => alive.has(id)));
      return next.size === prev.size ? prev : next;
    });
  }, [allEvents]);
  const behaviorCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const e of allEvents) counts[e.behavior] = (counts[e.behavior] ?? 0) + 1;
    return counts;
  }, [allEvents]);
  const behaviorFiltered = useMemo(
    () => (behaviorFilter === "all" ? allEvents : allEvents.filter((row) => row.behavior === behaviorFilter)),
    [allEvents, behaviorFilter],
  );
  // allEvents refreshes every few seconds, so relative ranges ("last hour") stay current.
  const filteredEvents = useMemo(() => {
    const bounds = timeBounds(timeFilter, Date.now());
    const rows = behaviorFiltered.filter((row) => inTimeRange(row.timestamp, bounds));
    const ms = (ts: string) => new Date(ts).getTime() || 0;
    return rows.sort((a, b) => (timeSort === "newest" ? ms(b.timestamp) - ms(a.timestamp) : ms(a.timestamp) - ms(b.timestamp)));
  }, [behaviorFiltered, timeFilter, timeSort]);
  const logPageCount = Math.max(1, Math.ceil(filteredEvents.length / LOG_PAGE_SIZE));
  const currentLogPage = Math.min(logPage, logPageCount); // deletes can shrink the list under us
  // Up to 5 page numbers centred on the current page (admission-sokrates-v3 style).
  const logPageWindowEnd = Math.min(logPageCount, Math.max(1, currentLogPage - 2) + 4);
  const logPageWindowStart = Math.max(1, logPageWindowEnd - 4);
  const logPageWindow = Array.from({ length: logPageWindowEnd - logPageWindowStart + 1 }, (_, i) => logPageWindowStart + i);
  const visibleEvents = filteredEvents.slice(
    (currentLogPage - 1) * LOG_PAGE_SIZE,
    currentLogPage * LOG_PAGE_SIZE,
  );
  const pageSelectableIds = visibleEvents.map((e) => e.id).filter(Boolean) as string[];
  const pageSelectedCount = pageSelectableIds.filter((id) => selectedIds.has(id)).length;
  const logFiltersActive = behaviorFilter !== "all" || timeFilter.preset !== "all";

  if (!authChecked) {
    return (
      <div className="page loading-state">
        <StateView kind="loading" title="Loading…" size="sm" />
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
            <li>
              <span className="feature-icon" aria-hidden="true"><Icon name="camera" /></span>
              <span><strong>Live analysis</strong>Webcam feed with pose overlay</span>
            </li>
            <li>
              <span className="feature-icon" aria-hidden="true"><Icon name="film" /></span>
              <span><strong>Video processing</strong>Upload videos for annotated replay</span>
            </li>
            <li>
              <span className="feature-icon" aria-hidden="true"><Icon name="bell" /></span>
              <span><strong>Event log</strong>Saved events with snapshots and clips</span>
            </li>
          </ul>
          <p className="login-brand-foot">Pose · Behavior · Events</p>
        </aside>
        <div className="login-main">
          <div className="login-theme">
            <ThemeToggle theme={theme} onToggle={toggleTheme} />
          </div>
          <form className="login-card" onSubmit={handleLogin}>
            <div className="login-head">
              <span className="login-head-icon" aria-hidden="true"><Icon name="lock" size={20} /></span>
              <div>
                <h1>Sign in</h1>
                <p className="muted">Welcome back. Sign in to open the console.</p>
              </div>
            </div>
            {quickEnabled && (
              <>
                <div className="quick-login">
                  <button type="button" disabled={loggingIn} onClick={() => void handleQuickLogin("owner")}>
                    <Icon name="user" />
                    Continue as owner
                  </button>
                  <button
                    type="button"
                    className="showcase-btn tone tone-violet"
                    disabled={loggingIn}
                    onClick={() => void handleQuickLogin("showcase")}
                  >
                    <Icon name="eye" />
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
              <span className="input-wrap">
                <span className="input-icon" aria-hidden="true"><Icon name="user" size={17} /></span>
                <input
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  autoComplete="username"
                  placeholder="Enter your username"
                  required
                />
              </span>
            </label>
            <label>
              Password
              <span className="input-wrap">
                <span className="input-icon" aria-hidden="true"><Icon name="lock" size={17} /></span>
                <input
                  type={showPassword ? "text" : "password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete="current-password"
                  placeholder="Enter your password"
                  required
                />
                <button
                  type="button"
                  className="input-action"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  aria-pressed={showPassword}
                >
                  <Icon name={showPassword ? "eyeOff" : "eye"} size={17} />
                </button>
              </span>
            </label>
            {loginError && (
              <p className="login-error" role="alert">
                <Icon name="info" size={17} />
                <span>{loginError}</span>
              </p>
            )}
            <button type="submit" disabled={loggingIn}>
              {!loggingIn && <Icon name="logIn" />}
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
  const seatOrId = (id: number) => latest?.people?.find((p) => p.track_id === id)?.seat ?? `#${id}`;
  const suspiciousLimit = latest?.suspicious_threshold ?? 50;
  const suspiciousPeople = (latest?.people ?? [])
    .filter((p) => p.track_id !== null)
    .map((p) => ({
      trackId: p.track_id as number,
      name: p.seat ?? `Track #${p.track_id}`,
      score: Math.max(0, Math.min(100, latest?.suspicious_scores?.[String(p.track_id)] ?? 0)),
    }));
  const topSuspicious = suspiciousPeople.reduce(
    (top, p) => (p.score > top.score ? p : top),
    { trackId: null as number | null, name: "", score: 0 },
  );
  const suspiciousTone = topSuspicious.score >= suspiciousLimit ? "high" : topSuspicious.score > 0 ? "mid" : "low";
  // No status is shown while the camera is off.
  const liveState = streaming ? (latest ? "live" : "connecting") : cameraOn ? "ready" : null;
  const liveStateLabel = liveState && { live: "Live", connecting: "Connecting…", ready: "Camera on" }[liveState];

  const statusTone = liveState && { live: "online", connecting: "away", ready: "ready" }[liveState];
  const shellClass = ["app-shell", navCollapsed && "collapsed", mobileNavOpen && "nav-open"].filter(Boolean).join(" ");

  return (
    <div className={shellClass}>
      <TooltipLayer />
      <header className="app-header">
        <div className="header-left">
          <button
            type="button"
            className="sidebar-toggle"
            onClick={handleMenuToggle}
            aria-controls="app-sidebar"
            aria-label="Toggle sidebar"
            title="Toggle sidebar"
          >
            <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
              <path d="M4 7h16M4 12h16M4 17h16" />
            </svg>
          </button>
          <a className="header-logo" href="#/live">
            <span className="brand-mark" aria-hidden="true" />
            <span className="header-title">LiveComputerVision</span>
          </a>
        </div>
        <div className="header-right">
          {liveState && (
            <span className={`status-indicator ${statusTone}`} aria-live="polite">
              <span className="status-dot" aria-hidden="true" />
              <span className="status-text">{liveStateLabel}</span>
            </span>
          )}
          <ThemeToggle theme={theme} onToggle={toggleTheme} />
          <div className="account" ref={accountRef}>
            <button
              type="button"
              className={accountOpen ? "user-pill open" : "user-pill"}
              onClick={() => setAccountOpen((open) => !open)}
              aria-haspopup="menu"
              aria-expanded={accountOpen}
              aria-controls="account-menu"
              title="Account"
            >
              <span className="user-meta">
                <strong>{user.username}</strong>
                <span>{user.role}</span>
              </span>
              <span className="avatar" aria-hidden="true">{user.username.charAt(0)}</span>
            </button>
            {accountOpen && (
              <div className="context-menu" id="account-menu" role="menu" aria-label="Account">
                <div className="context-menu-head">
                  <span className="avatar" aria-hidden="true">{user.username.charAt(0)}</span>
                  <span className="context-menu-user">
                    <strong>{user.username}</strong>
                    <span>{user.role}</span>
                  </span>
                </div>
                <button type="button" role="menuitem" className="context-menu-item danger" onClick={handleLogout}>
                  <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M9 21H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3" />
                    <path d="M16 17l5-5-5-5M21 12H9" />
                  </svg>
                  Log out
                </button>
              </div>
            )}
          </div>
        </div>
      </header>

      <aside className="sidebar" id="app-sidebar">
        <nav className="sidebar-nav" aria-label="Pages">
          <span className="nav-group-label">Live</span>
          <a href="#/live" className={view === "live" ? "nav-btn active" : "nav-btn"} aria-current={view === "live" ? "page" : undefined} aria-label="Live" data-tooltip="Live" data-tooltip-placement="right" data-tooltip-when-hidden=".nav-label">
            <span className="nav-icon"><NavIcon kind="live" /></span>
            <span className="nav-label">Live</span>
          </a>
          {isOwner && (
            <a href="#/logs" className={view === "logs" ? "nav-btn active" : "nav-btn"} aria-current={view === "logs" ? "page" : undefined} aria-label="Event Log" data-tooltip="Event Log" data-tooltip-placement="right" data-tooltip-when-hidden=".nav-label">
              <span className="nav-icon"><NavIcon kind="logs" /></span>
              <span className="nav-label">Event Log</span>
            </a>
          )}
          <span className="nav-group-label">Video Analysis</span>
          <a href="#/analysis" className={view === "analysis" ? "nav-btn active" : "nav-btn"} aria-current={view === "analysis" ? "page" : undefined} aria-label="Video Analysis" data-tooltip="Video Analysis" data-tooltip-placement="right" data-tooltip-when-hidden=".nav-label">
            <span className="nav-icon"><NavIcon kind="analysis" /></span>
            <span className="nav-label">Video Analysis</span>
          </a>
          <a href="#/results" className={view === "results" ? "nav-btn active" : "nav-btn"} aria-current={view === "results" ? "page" : undefined} aria-label="Analysis Results" data-tooltip="Analysis Results" data-tooltip-placement="right" data-tooltip-when-hidden=".nav-label">
            <span className="nav-icon"><NavIcon kind="results" /></span>
            <span className="nav-label">Analysis Results</span>
          </a>
        </nav>
      </aside>
      <div className="sidebar-backdrop" onClick={() => setMobileNavOpen(false)} aria-hidden="true" />

      <div className="content">
        <div className="content-inner">
      {!isOwner && (
        <p className="banner">
          Showcase demo: live analysis only — nothing is recorded or saved, and the session ends automatically after a few minutes.
        </p>
      )}

      <div className="layout" style={{ display: view === "live" ? "grid" : "none" }}>
        <div className="main-col">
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
            {editingSeats && cameraOn && <SeatOverlay seats={seats} onChange={setSeats} />}
            {liveState && <span className={`state-pill ${liveState}`}>{liveStateLabel}</span>}
            <div className="badges">
              {latest?.recording && <span className="badge rec">● REC</span>}
              {showAlertBadge && <span className="badge alert">ALERT</span>}
            </div>
            {!cameraOn && (
              <div className="stage-empty">
                <span className="lens" aria-hidden="true" />
                <h3>Camera is off</h3>
                <p>Start analysis to see the live pose overlay. Frames stay in your browser until you start.</p>
                <button type="button" className="btn-lg tone tone-green" onClick={startAnalysis}>
                  <Icon name="play" />
                  Start analysis
                </button>
              </div>
            )}
          </section>

          <section className="controls">
            {!streaming ? (
              <button type="button" className="tone tone-green" onClick={startAnalysis}>
                <Icon name="play" />
                Start analysis
              </button>
            ) : (
              <button type="button" className="stop-btn" onClick={stopAnalysis}>
                <Icon name="stop" />
                Stop analysis
              </button>
            )}
            <button type="button" className="secondary-btn tone tone-amber" disabled={!cameraOn} onClick={handleStopCamera}>
              <Icon name="cameraOff" />
              Turn off camera
            </button>
            <button
              type="button"
              className="secondary-btn tone tone-violet"
              disabled={!cameraOn}
              aria-pressed={editingSeats}
              onClick={() => setEditingSeats((v) => !v)}
            >
              Edit seats
            </button>
            <span className="controls-spacer" />
            <label className="toggle-chip">
              <Icon name="flip" />
              Mirror view
              <input type="checkbox" role="switch" className="switch" checked={mirror} onChange={(e) => handleMirrorChange(e.target.checked)} />
            </label>
            <label className="toggle-chip">
              <Icon name="bell" />
              Beep on alert
              <input type="checkbox" role="switch" className="switch" checked={beepOn} onChange={(e) => handleBeepChange(e.target.checked)} />
            </label>
          </section>
          </div>

          {editingSeats && cameraOn && (
            <SeatPanel seats={seats} onChange={setSeats} onDone={() => setEditingSeats(false)} />
          )}

          <p className="status" aria-live="polite">{status}</p>
          {alertsNow.length > 0 && (
            <p className="alert-line" role="alert">
              Alert: {alertsNow.map((a) => `${behaviorLabel(a.behavior)} (${seatOrId(a.track_id)})`).join(", ")}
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
                      {p.seat ?? `#${p.track_id ?? "?"}`} {p.tags}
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
          {latest && (
            <section className="suspicious-panel">
              <div className="suspicious-head">
                <span className="suspicious-label">Suspicious score</span>
                <span className={`suspicious-value ${suspiciousTone}`}>
                  {topSuspicious.score}<small>/100</small>
                </span>
              </div>
              <div
                className="suspicious-bar"
                role="progressbar"
                aria-label="Highest suspicious score"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={topSuspicious.score}
              >
                <span className={`suspicious-fill ${suspiciousTone}`} style={{ width: `${topSuspicious.score}%` }} />
              </div>
              {topSuspicious.trackId !== null && (
                <span className="suspicious-caption">
                  {topSuspicious.score >= suspiciousLimit ? "Above alert threshold" : "Below alert threshold"}
                  {" · "}{topSuspicious.name}
                </span>
              )}
              {suspiciousPeople.length > 1 && (
                <ul className="suspicious-tracks">
                  {suspiciousPeople.map((p) => (
                    <li key={p.trackId}>
                      <span>{p.name}</span>
                      <span className={p.score >= suspiciousLimit ? "high" : undefined}>{p.score}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}
          {isOwner ? (
            <section className="events-panel">
              {(() => {
                const now = Date.now();
                const shown = events.slice(0, SIDEBAR_EVENTS);
                const newCount = shown.filter((row) => isNewEvent(row, now)).length;
                return (
                  <>
              <div className="roster-head">
                <span className="roster-title">
                  Recent events ({shown.length})
                  {newCount > 0 && <span className="roster-new-count">&nbsp;•&nbsp;{newCount} new</span>}
                </span>
                <a className="link-btn" href="#/logs">
                  View all <Icon name="arrowRight" size={16} />
                </a>
              </div>
              {eventsMsg && <p className="error">{eventsMsg}</p>}
              {events.length === 0 ? (
                <StateView
                  kind="empty"
                  size="sm"
                  icon="bell"
                  title="No events yet"
                  description="Start analysis and trigger a behavior, for example phone use for a few seconds."
                />
              ) : (
                <ul className="roster-list">
                  {shown.map((row, index) => {
                    const fresh = isNewEvent(row, now);
                    const selected = viewer?.key === eventKey(row);
                    return (
                    <li
                      key={`${eventKey(row)}-${index}`}
                      className={`roster-item${fresh ? " is-new" : ""}${selected ? " selected" : ""}`}
                    >
                      <div className="roster-text">
                        <div className="roster-name">
                          <span className="roster-name-label">{behaviorLabel(row.behavior)}</span>
                          {fresh && <span className="live-chip">New</span>}
                        </div>
                        <div className={`roster-status-line${fresh ? " is-new" : ""}`}>
                          <span className={`status-dot${fresh ? " pulse" : ""}`} aria-hidden="true" />
                          <span className="status-text">{row.meta?.seat ?? `Track #${row.track_id}`}</span>
                          <span className="status-sep" aria-hidden="true">—</span>
                          <span className="status-meta">
                            {row.duration_s.toFixed(1)}s ·{" "}
                            <time dateTime={row.timestamp} title={row.timestamp}>
                              {formatEventTime(row.timestamp)}
                            </time>
                          </span>
                        </div>
                      </div>
                      <span className="event-actions">
                        {fileUrl(row.snapshot_url) && (
                          <button
                            type="button"
                            className="event-icon-btn tone tone-amber"
                            onClick={() => openSnapshot(row)}
                            title="View snapshot"
                            aria-label="View snapshot"
                          >
                            <Icon name="image" size={16} />
                          </button>
                        )}
                        {fileUrl(row.clip_url) && (
                          <button
                            type="button"
                            className="event-icon-btn tone tone-violet"
                            onClick={() => openClip(row)}
                            title="Play clip"
                            aria-label="Play clip"
                          >
                            <Icon name="film" size={16} />
                          </button>
                        )}
                      </span>
                    </li>
                    );
                  })}
                </ul>
              )}
              <div className="roster-note">
                <Icon name="info" size={15} />
                <span>Snapshots and clips are saved to your owner folder. This list refreshes every 3 seconds.</span>
              </div>
                  </>
                );
              })()}
            </section>
          ) : (
            <section className="events-panel">
              <div className="events-head">
                <h2>Live session log</h2>
                <button
                  type="button"
                  className="secondary-btn tone tone-amber"
                  disabled={alertLog.length === 0}
                  onClick={clearAlertLog}
                >
                  <Icon name="eraser" size={16} />
                  Clear
                </button>
              </div>
              {alertLog.length === 0 ? (
                <StateView
                  kind="empty"
                  size="sm"
                  icon="bell"
                  title="No alerts this session"
                  description="Alerts appear here while analysis is running and a behavior is detected."
                />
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
                Event log
                {/* <span className="live-dot" aria-hidden="true" title="Auto-updates every 3 seconds">●</span> */}
              </h2>
              {/* <span className="log-subtitle">
                {filteredEvents.length} of {allEvents.length} saved events · updates automatically
              </span> */}
            </div>
            <button
              type="button"
              className="danger-btn"
              disabled={selectedIds.size === 0 || bulkDeleting}
              onClick={() => setBulkDeleteOpen(true)}
              title={selectedIds.size === 0 ? "Select events in the table first" : undefined}
            >
              <Icon name="trash" size={16} />
              {bulkDeleting ? "Deleting…" : selectedIds.size > 0 ? `Delete selected (${selectedIds.size})` : "Delete selected"}
            </button>
          </div>
          {/* Delete failures (single / bulk). */}
          {eventsMsg && <p className="error">{eventsMsg}</p>}
          {logStatus === "ready" && logError && (
            <p className="state-stale" role="status">
              <Icon name="info" size={16} />
              Couldn't refresh the log. Showing the last loaded events.
              <button type="button" className="link-btn" onClick={retryLoadLog}>
                Try again
              </button>
            </p>
          )}
          {logStatus === "loading" ? (
            <StateView kind="loading" title="Loading events…" />
          ) : logStatus === "error" ? (
            <StateView
              kind="error"
              title="Couldn't load the event log"
              description={logError ?? "Check that the server is running, then try again."}
              action={
                <button type="button" className="secondary-btn" onClick={retryLoadLog}>
                  <Icon name="refresh" size={16} />
                  Try again
                </button>
              }
            />
          ) : allEvents.length === 0 ? (
            <StateView
              kind="empty"
              icon="bell"
              title="No saved events yet"
              description="Events are saved here once a behavior is detected. Start analysis on the Live page and trigger one, for example phone use for a few seconds."
              action={
                <button type="button" className="secondary-btn" onClick={() => (window.location.hash = "#/live")}>
                  Go to Live
                  <Icon name="arrowRight" size={16} />
                </button>
              }
            />
          ) : (
            <>
              <div className="log-table-wrap">
                <table className="log-table">
                  <thead>
                    <tr>
                      <th className="log-select">
                        <input
                          type="checkbox"
                          aria-label="Select all events on this page"
                          checked={pageSelectableIds.length > 0 && pageSelectedCount === pageSelectableIds.length}
                          ref={(el) => {
                            if (el) el.indeterminate = pageSelectedCount > 0 && pageSelectedCount < pageSelectableIds.length;
                          }}
                          disabled={pageSelectableIds.length === 0}
                          onChange={(e) => {
                            const on = e.target.checked;
                            setSelectedIds((prev) => {
                              const next = new Set(prev);
                              pageSelectableIds.forEach((id) => (on ? next.add(id) : next.delete(id)));
                              return next;
                            });
                          }}
                        />
                      </th>
                      <th className="th-filter">
                        <TimeFilter
                          value={timeFilter}
                          onChange={(v) => {
                            setTimeFilter(v);
                            setLogPage(1);
                          }}
                          sort={timeSort}
                          onSortChange={(v) => {
                            setTimeSort(v);
                            setLogPage(1);
                          }}
                          timestamps={behaviorFiltered.map((e) => e.timestamp)}
                        />
                      </th>
                      <th className="th-filter">
                        <HeaderFilter
                          label="Behavior"
                          allLabel="All behaviors"
                          allCount={allEvents.length}
                          value={behaviorFilter}
                          options={behaviorOptions.map((b) => ({ value: b, label: behaviorLabel(b), count: behaviorCounts[b] ?? 0 }))}
                          onChange={(v) => {
                            setBehaviorFilter(v);
                            setLogPage(1);
                          }}
                        />
                      </th>
                      <th>Track</th>
                      <th>Duration</th>
                      <th>Confidence</th>
                      <th>Suspicious</th>
                      <th>Media</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredEvents.length === 0 && (
                      <tr>
                        <td colSpan={9} className="log-empty">
                          <StateView
                            kind="no-results"
                            size="sm"
                            title="No events match these filters"
                            description="Try a different behavior or time range."
                            action={
                              logFiltersActive && (
                                <button type="button" className="secondary-btn" onClick={clearLogFilters}>
                                  <Icon name="eraser" size={16} />
                                  Clear filters
                                </button>
                              )
                            }
                          />
                        </td>
                      </tr>
                    )}
                    {visibleEvents.map((row, index) => (
                      <tr
                        key={`${row.timestamp}-${row.behavior}-${index}`}
                        className={row.id && selectedIds.has(row.id) ? "is-selected" : undefined}
                      >
                        <td className="log-select">
                          <input
                            type="checkbox"
                            aria-label={`Select ${behaviorLabel(row.behavior)} event at ${formatEventTime(row.timestamp)}`}
                            disabled={!row.id}
                            checked={!!row.id && selectedIds.has(row.id)}
                            onChange={(e) => {
                              const id = row.id;
                              if (!id) return;
                              const on = e.target.checked;
                              setSelectedIds((prev) => {
                                const next = new Set(prev);
                                if (on) next.add(id);
                                else next.delete(id);
                                return next;
                              });
                            }}
                          />
                        </td>
                        <td className="log-time">
                          <time dateTime={row.timestamp} title={row.timestamp}>
                            <span className="log-time-clock">{formatLogTime(row.timestamp).time}</span>
                            <span className="log-time-date">{formatLogTime(row.timestamp).date}</span>
                          </time>
                        </td>
                        <td>
                          <span className="behavior-badge" title={behaviorLabel(row.behavior)}>{behaviorLabel(row.behavior)}</span>
                          {row.meta?.reason && <div className="muted small">{behaviorLabel(row.meta.reason)}</div>}
                        </td>
                        <td>{who(row)}</td>
                        <td>
                          {durationLines(row).map((line) => (
                            <div key={line}>{line}</div>
                          ))}
                        </td>
                        <td>
                          <ConfidenceMeter value={row.confidence} />
                        </td>
                        <td>{row.suspicious_score ?? "—"}</td>
                        <td className="event-links">
                          {fileUrl(row.snapshot_url) && (
                            <button
                              type="button"
                              className="thumb-btn"
                              data-tooltip="View snapshot"
                              aria-label="View snapshot"
                              onClick={() => openSnapshot(row)}
                            >
                              <img src={fileUrl(row.snapshot_url)} alt="snapshot" />
                            </button>
                          )}
                          {fileUrl(row.clip_url) && (
                            <button
                              type="button"
                              className="link-btn tone tone-violet"
                              data-tooltip="Play clip"
                              onClick={() => openClip(row)}
                            >
                              <Icon name="film" size={16} />
                              Clip
                            </button>
                          )}
                          {!fileUrl(row.snapshot_url) && !fileUrl(row.clip_url) && <span className="muted">—</span>}
                        </td>
                        <td>
                          {row.id && (
                            <button
                              type="button"
                              className="icon-btn danger"
                              data-tooltip="Delete event"
                              aria-label="Delete event"
                              onClick={() => setDeleteTarget(row)}
                            >
                              <Icon name="trash" size={16} />
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {filteredEvents.length > 0 && (
              <nav className="log-pagination" aria-label="Event log pages">
                <span className="pagination-info">
                  Showing {(currentLogPage - 1) * LOG_PAGE_SIZE + 1} – {Math.min(currentLogPage * LOG_PAGE_SIZE, filteredEvents.length)} of {filteredEvents.length}
                </span>
                {logPageCount > 1 && (
                  <div className="pagination-controls">
                    <button
                      type="button"
                      className="pagination-btn"
                      disabled={currentLogPage <= 1}
                      onClick={() => setLogPage(currentLogPage - 1)}
                      aria-label="Previous page"
                    >
                      <Icon name="chevronLeft" size={14} />
                    </button>
                    {logPageWindow.map((n) => (
                      <button
                        key={n}
                        type="button"
                        className={n === currentLogPage ? "pagination-btn active" : "pagination-btn"}
                        aria-current={n === currentLogPage ? "page" : undefined}
                        onClick={() => setLogPage(n)}
                      >
                        {n}
                      </button>
                    ))}
                    <button
                      type="button"
                      className="pagination-btn"
                      disabled={currentLogPage >= logPageCount}
                      onClick={() => setLogPage(currentLogPage + 1)}
                      aria-label="Next page"
                    >
                      <Icon name="chevronRight" size={14} />
                    </button>
                  </div>
                )}
              </nav>
              )}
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
          message={`Permanently delete this ${behaviorLabel(deleteTarget.behavior)} log (${who(deleteTarget)})? Its snapshot/clip files will also be deleted. This cannot be undone.`}
          confirmLabel="Delete event"
          onConfirm={() => {
            const row = deleteTarget;
            setDeleteTarget(null);
            void doDeleteOne(row);
          }}
          onClose={() => setDeleteTarget(null)}
        />
      )}
      {bulkDeleteOpen && (
        <ConfirmDialog
          title={`Delete ${selectedIds.size} selected ${selectedIds.size === 1 ? "event" : "events"}?`}
          message={`Permanently delete the ${selectedIds.size} selected event ${selectedIds.size === 1 ? "log" : "logs"}? Their snapshot/clip files will also be deleted. This cannot be undone.`}
          confirmLabel="Delete selected"
          onConfirm={() => {
            const ids = [...selectedIds];
            setBulkDeleteOpen(false);
            void doDeleteSelected(ids);
          }}
          onClose={() => setBulkDeleteOpen(false)}
        />
      )}
      {viewer && (
        <Modal title={viewer.title} onClose={() => setViewer(null)}>
          <div className="events-actions viewer-actions">
            <a className="link-btn pill tone tone-green" href={viewer.url.replace("?stream=1", "")} download>
              <Icon name="download" size={16} />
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
