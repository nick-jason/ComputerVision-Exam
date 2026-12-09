import { useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import { clearEvents, deleteEvent, fetchEvents, fetchQuickLoginEnabled, fileUrl, login, logout, me, quickLogin, streamFileUrl, streamUrl } from "./api";
import { clearCanvas, drawResult } from "./overlay";
import type { EventRow, FrameResult, User } from "./types";

const CAPTURE_WIDTH = 640;
const CAPTURE_INTERVAL_MS = 100; // ~10 fps uploads; server inference is the bottleneck
const LOG_PAGE_SIZE = 25;

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [loginError, setLoginError] = useState<string | null>(null);
  const [loggingIn, setLoggingIn] = useState(false);
  const [quickEnabled, setQuickEnabled] = useState<boolean | null>(null);

  const [streaming, setStreaming] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [latest, setLatest] = useState<FrameResult | null>(null);
  const [mirror, setMirror] = useState(false);
  const [beepOn, setBeepOn] = useState(true);
  const [events, setEvents] = useState<EventRow[]>([]);
  const [eventsMsg, setEventsMsg] = useState<string | null>(null);
  const [cameraOn, setCameraOn] = useState(false);
  const [alertLog, setAlertLog] = useState<{ time: string; text: string }[]>([]);
  const [page, setPage] = useState<"live" | "logs">("live");
  const [allEvents, setAllEvents] = useState<EventRow[]>([]);
  const [logSearch, setLogSearch] = useState("");
  const [behaviorFilter, setBehaviorFilter] = useState("all");
  const [logPage, setLogPage] = useState(1);
  const [viewer, setViewer] = useState<{ kind: "image" | "video"; url: string; title: string } | null>(null);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const timerRef = useRef<number | undefined>(undefined);
  const audioRef = useRef<AudioContext | null>(null);
  const mirrorRef = useRef(false);
  const beepRef = useRef(true);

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
      window.clearInterval(timerRef.current);
      wsRef.current?.close();
      streamRef.current?.getTracks().forEach((track) => track.stop());
    };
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

  useEffect(() => {
    if (!viewer) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setViewer(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [viewer]);

  function openSnapshot(row: EventRow): void {
    const url = fileUrl(row.snapshot_url);
    if (url) {
      setViewer({ kind: "image", url, title: `Snapshot · ${row.behavior} · ${row.timestamp.replace("T", " ")}` });
    }
  }

  function openClip(row: EventRow): void {
    const url = streamFileUrl(row.clip_url);
    if (url) {
      setViewer({ kind: "video", url, title: `Clip · ${row.behavior} · ${row.timestamp.replace("T", " ")}` });
    }
  }

  async function loadAllEvents(silent = false): Promise<void> {
    try {
      setAllEvents(await fetchEvents(500));
      if (!silent) setEventsMsg(null);
    } catch (err) {
      if (!silent) {
        setEventsMsg(err instanceof Error ? err.message : "Could not load events");
      }
    }
  }

  async function handleClearOwnerLog(): Promise<void> {
    const typed = window.prompt(
      "Permanently delete ALL event logs? This deletes the database rows, cloud storage copies, and the local snapshot/clip files. This cannot be undone. Type DELETE to confirm:",
    );
    if (typed !== "DELETE") return;
    try {
      await clearEvents();
      setEvents([]);
      setAllEvents([]);
      setEventsMsg(null);
    } catch (err) {
      setEventsMsg(err instanceof Error ? err.message : "Could not clear the log");
    }
  }

  async function handleDeleteOne(row: EventRow): Promise<void> {
    if (!row.id) return;
    if (
      !window.confirm(
        `Permanently delete this ${row.behavior} log (track #${row.track_id})? Its snapshot/clip files will also be deleted. This cannot be undone.`,
      )
    ) {
      return;
    }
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

  function handleMirrorChange(next: boolean): void {
    setMirror(next);
    mirrorRef.current = next;
  }

  function handleBeepChange(next: boolean): void {
    setBeepOn(next);
    beepRef.current = next;
  }

  function addLog(text: string): void {
    setAlertLog((prev) =>
      [...prev, { time: new Date().toLocaleTimeString(), text }].slice(-30),
    );
  }

  function beep(): void {
    if (!beepRef.current) return;
    try {
      if (!audioRef.current) {
        const Ctor = window.AudioContext;
        if (!Ctor) return;
        audioRef.current = new Ctor();
      }
      const ctx = audioRef.current;
      void ctx.resume();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.frequency.value = 880;
      gain.gain.setValueAtTime(0.12, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.18);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.2);
    } catch {
      // Audio is best-effort only.
    }
  }

  function captureFrame(): void {
    const video = videoRef.current;
    const ws = wsRef.current;
    if (!video || !ws || ws.readyState !== WebSocket.OPEN) return;
    if (video.videoWidth === 0) return;
    // Latest-wins: drop frames while the socket is backed up.
    if (ws.bufferedAmount > 300_000) return;

    const width = Math.min(CAPTURE_WIDTH, video.videoWidth);
    const height = Math.round((width * video.videoHeight) / video.videoWidth);
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    if (mirrorRef.current) {
      ctx.translate(width, 0);
      ctx.scale(-1, 1);
    }
    ctx.drawImage(video, 0, 0, width, height);
    canvas.toBlob(
      (blob) => {
        if (blob && wsRef.current?.readyState === WebSocket.OPEN) {
          wsRef.current.send(blob);
        }
      },
      "image/jpeg",
      0.72,
    );
  }

  function handleMessage(event: MessageEvent): void {
    let data: FrameResult;
    try {
      data = JSON.parse(String(event.data)) as FrameResult;
    } catch {
      return;
    }
    if (data.type === "status") {
      setStatus(
        data.status === "loading_models"
          ? "Loading models on the server… first frames can take a while."
          : "Live — analysis running.",
      );
      return;
    }
    if (data.type === "error") {
      if (data.error === "session_busy") {
        setStatus("Another analysis session is already active. Try again later.");
      } else if (data.error === "session_expired") {
        setStatus("Session ended (showcase time limit). Start again to continue.");
      }
      return; // transient errors (bad_frame etc.) are ignored
    }
    if (data.type === "result") {
      setLatest(data);
      const canvas = canvasRef.current;
      const ctx = canvas?.getContext("2d");
      if (canvas && ctx && data.width && data.height) {
        if (canvas.width !== data.width || canvas.height !== data.height) {
          canvas.width = data.width;
          canvas.height = data.height;
        }
        drawResult(ctx, data);
      }
      if (data.alerts && data.alerts.length > 0) {
        beep();
        for (const alert of data.alerts) {
          addLog(`ALERT ${alert.behavior} #${alert.track_id}`);
        }
      }
    }
  }

  async function startAnalysis(): Promise<void> {
    const video = videoRef.current;
    if (!video) return;
    setStatus(null);
    try {
      if (!streamRef.current) {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: "user" },
          audio: false,
        });
        streamRef.current = stream;
        video.srcObject = stream;
        await video.play();
        setCameraOn(true);
      }
    } catch {
      setStatus("Camera access failed — check browser permission and that no other app is using the camera.");
      return;
    }

    const ws = new WebSocket(streamUrl());
    wsRef.current = ws;
    ws.onopen = () => {
      setStreaming(true);
      setCameraOn(true);
      addLog("Analysis started");
      setStatus("Connected — loading models on the server…");
      window.clearInterval(timerRef.current);
      timerRef.current = window.setInterval(captureFrame, CAPTURE_INTERVAL_MS);
    };
    ws.onmessage = handleMessage;
    ws.onerror = () => setStatus("Connection error — is the server running?");
    ws.onclose = () => {
      window.clearInterval(timerRef.current);
      timerRef.current = undefined;
      setStreaming(false);
      if (user?.role === "owner") {
        void loadEvents().catch(() => undefined);
      }
    };
  }

  function stopAnalysis(): void {
    window.clearInterval(timerRef.current);
    timerRef.current = undefined;
    wsRef.current?.close();
    wsRef.current = null;
    setStreaming(false);
    setStatus("Analysis stopped.");
    clearCanvas(canvasRef.current);
  }

  function stopCamera(): void {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    setCameraOn(false);
    if (videoRef.current) videoRef.current.srcObject = null;
  }

  function handleStopCamera(): void {
    if (streaming) stopAnalysis();
    stopCamera();
    clearCanvas(canvasRef.current);
    setStatus("Camera stopped. Click Start analysis to use the camera again.");
    addLog("Camera stopped");
  }

  async function handleLogout(): Promise<void> {
    stopAnalysis();
    stopCamera();
    setLatest(null);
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
    const needle = logSearch.trim().toLowerCase();
    return allEvents.filter((row) => {
      if (behaviorFilter !== "all" && row.behavior !== behaviorFilter) return false;
      if (!needle) return true;
      const haystack = `${row.timestamp} ${row.behavior} #${row.track_id}`.toLowerCase();
      return haystack.includes(needle);
    });
  }, [allEvents, logSearch, behaviorFilter]);
  const logPageCount = Math.max(1, Math.ceil(filteredEvents.length / LOG_PAGE_SIZE));
  const visibleEvents = filteredEvents.slice(
    (logPage - 1) * LOG_PAGE_SIZE,
    logPage * LOG_PAGE_SIZE,
  );

  if (!authChecked) {
    return <div className="page"><p>Loading…</p></div>;
  }

  if (!user) {
    return (
      <div className="page">
        <form className="login-card" onSubmit={handleLogin}>
          <h1>LiveComputerVision</h1>
          <p className="muted">Sign in to start live pose/behavior analysis.</p>
          {quickEnabled && (
            <>
              <div className="quick-login">
                <button type="button" disabled={loggingIn} onClick={() => void handleQuickLogin("owner")}>
                  Login as owner
                </button>
                <button
                  type="button"
                  className="showcase-btn"
                  disabled={loggingIn}
                  onClick={() => void handleQuickLogin("showcase")}
                >
                  Login as showcase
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
          {loginError && <p className="error">{loginError}</p>}
          <button type="submit" disabled={loggingIn}>
            {loggingIn ? "Signing in…" : "Sign in"}
          </button>
        </form>
      </div>
    );
  }

  const isOwner = user.role === "owner";
  const alertsNow = latest?.alerts ?? [];
  const activeNow = latest?.active_events ?? [];
  const showAlertBadge = alertsNow.length > 0 || activeNow.length > 0;
  const tagSummary = (latest?.people ?? [])
    .filter((p) => p.tags)
    .map((p) => `#${p.track_id ?? "?"} ${p.tags}`)
    .join("  ·  ");

  return (
    <div className="page">
      <header className="topbar">
        <h1>LiveComputerVision</h1>
        <div className="user-chip">
          <span>
            {user.username} ({user.role})
          </span>
          <button type="button" onClick={handleLogout}>
            Log out
          </button>
        </div>
      </header>

      <nav className="navbar" aria-label="Pages">
        <button
          type="button"
          className={page === "live" ? "nav-btn active" : "nav-btn"}
          aria-current={page === "live" ? "page" : undefined}
          onClick={() => setPage("live")}
        >
          Live
        </button>
        <button
          type="button"
          className={page === "logs" ? "nav-btn active" : "nav-btn"}
          aria-current={page === "logs" ? "page" : undefined}
          onClick={() => setPage("logs")}
        >
          Logs
        </button>
      </nav>

      {!isOwner && (
        <p className="banner">
          Showcase demo: live analysis only — nothing is recorded or saved, and the session ends automatically after a few minutes.
        </p>
      )}

      <div className="layout" style={{ display: page === "live" ? "grid" : "none" }}>
        <div className="main-col">
      <section className="stage">
        <video
          ref={videoRef}
          muted
          playsInline
          style={{ transform: mirror ? "scaleX(-1)" : "none" }}
        />
        <canvas ref={canvasRef} width={640} height={480} />
        <div className="badges">
          {latest?.recording && <span className="badge rec">● REC</span>}
          {showAlertBadge && <span className="badge alert">ALERT</span>}
        </div>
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
        <button type="button" className="danger-btn" disabled={!cameraOn} onClick={handleStopCamera}>
          Stop camera
        </button>
        <label>
          <input type="checkbox" checked={mirror} onChange={(e) => handleMirrorChange(e.target.checked)} />
          Mirror selfie view
        </label>
        <label>
          <input type="checkbox" checked={beepOn} onChange={(e) => handleBeepChange(e.target.checked)} />
          Beep on alert
        </label>
      </section>

      {status && <p className="status">{status}</p>}
      {latest && (
        <p className="hud">
          seq {latest.seq ?? "-"} · infer {latest.infer_ms?.toFixed(1) ?? "-"} ms · total{" "}
          {latest.total_ms?.toFixed(1) ?? "-"} ms · people {latest.people?.length ?? 0}
          {tagSummary ? ` · ${tagSummary}` : ""}
        </p>
      )}
      {alertsNow.length > 0 && (
        <p className="error">
          ALERT: {alertsNow.map((a) => `${a.behavior} #${a.track_id}`).join(", ")}
        </p>
      )}

      <p className="muted small">
        Camera frames are sent to the server for analysis
        {isOwner ? "; event clips/snapshots are saved to your owner folder." : "; nothing is saved for the showcase account."}
      </p>

        </div>

        <aside className="side-col">
      {isOwner ? (
        <>
        <section className="events-panel">
          <div className="events-head">
            <div>
              <h2>
                Recent events <span className="live-dot" title="Auto-updates every 3 seconds">●</span>
              </h2>
              <span className="log-subtitle">
                {events.length} saved · auto-updates every 3s
              </span>
            </div>
            <span className="events-actions">
              <button type="button" onClick={() => void loadEvents()}>
                Refresh
              </button>
              <button
                type="button"
                className="danger-btn"
                disabled={events.length === 0}
                onClick={() => void handleClearOwnerLog()}
              >
                Delete permanently
              </button>
            </span>
          </div>
          {eventsMsg && <p className="error">{eventsMsg}</p>}
          {events.length === 0 ? (
            <p className="muted">No events yet. Start analysis and trigger a behavior (e.g. phone use for a few seconds).</p>
          ) : (
            <ul className="events-list">
              {events.map((row, index) => (
                <li key={`${row.timestamp}-${row.behavior}-${index}`}>
                  <span>
                    {row.timestamp} · <strong>{row.behavior}</strong> · track #{row.track_id} ·{" "}
                    {row.duration_s.toFixed(1)}s
                  </span>
                  <span className="event-links">
                    {fileUrl(row.snapshot_url) && (
                      <button type="button" className="link-btn" onClick={() => openSnapshot(row)}>
                        snapshot
                      </button>
                    )}
                    {fileUrl(row.clip_url) && (
                      <button type="button" className="link-btn" onClick={() => openClip(row)}>
                        clip
                      </button>
                    )}
                    {row.id && (
                      <button
                        type="button"
                        className="link-btn delete-btn"
                        title="Permanently delete this log entry and its files"
                        onClick={() => void handleDeleteOne(row)}
                      >
                        Delete
                      </button>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
        </>
      ) : (
        <section className="events-panel">
          <div className="events-head">
            <h2>Live session log</h2>
            <button
              type="button"
              className="danger-btn"
              disabled={alertLog.length === 0}
              onClick={() => setAlertLog([])}
            >
              Clear log
            </button>
          </div>
          {alertLog.length === 0 ? (
            <p className="muted">No alerts yet this session. Start analysis and trigger a behavior.</p>
          ) : (
            <ul className="events-list">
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
      {isOwner ? (
        <section
          className="events-panel logs-page"
          style={{ display: page === "logs" ? "block" : "none" }}
        >
          <div className="events-head">
            <div>
              <h2>
                All events <span className="live-dot" title="Auto-updates every 3 seconds">●</span>
              </h2>
              <span className="log-subtitle">
                {filteredEvents.length} of {allEvents.length} saved events · auto-updates every 3s
              </span>
            </div>
            <span className="events-actions">
              <button type="button" onClick={() => void loadAllEvents()}>
                Refresh
              </button>
              <button
                type="button"
                className="danger-btn"
                disabled={allEvents.length === 0}
                onClick={() => void handleClearOwnerLog()}
              >
                Delete permanently
              </button>
            </span>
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
                    {behavior}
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
                          <span className="behavior-badge">{row.behavior}</span>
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
                              onClick={() => void handleDeleteOne(row)}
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
                  disabled={logPage <= 1}
                  onClick={() => setLogPage((p) => Math.max(1, p - 1))}
                >
                  Previous
                </button>
                <span>
                  Page {logPage} of {logPageCount}
                </span>
                <button
                  type="button"
                  disabled={logPage >= logPageCount}
                  onClick={() => setLogPage((p) => Math.min(logPageCount, p + 1))}
                >
                  Next
                </button>
              </div>
            </>
          )}
        </section>
      ) : (
        <section
          className="events-panel logs-page"
          style={{ display: page === "logs" ? "block" : "none" }}
        >
          <div className="events-head">
            <div>
              <h2>Live session log</h2>
              <span className="log-subtitle">{alertLog.length} entries this session · browser only</span>
            </div>
            <button
              type="button"
              className="danger-btn"
              disabled={alertLog.length === 0}
              onClick={() => setAlertLog([])}
            >
              Clear log
            </button>
          </div>
          {alertLog.length === 0 ? (
            <p className="muted">No alerts yet this session. Start analysis and trigger a behavior.</p>
          ) : (
            <ul className="events-list">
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
            Saved server logs are owner-only. Showcase sessions are live-only — nothing is saved on the server.
          </p>
        </section>
      )}
      {viewer && (
        <div
          className="viewer-backdrop"
          onClick={(event) => {
            if (event.target === event.currentTarget) setViewer(null);
          }}
        >
          <div className="viewer-card" role="dialog" aria-modal="true" aria-label={viewer.title}>
            <div className="viewer-head">
              <strong>{viewer.title}</strong>
              <span className="events-actions">
                <a className="link-btn" href={viewer.url.replace("?stream=1", "")} download>
                  Download original
                </a>
                <button type="button" onClick={() => setViewer(null)}>
                  Close
                </button>
              </span>
            </div>
            {viewer.kind === "image" ? (
              <img src={viewer.url} alt={viewer.title} />
            ) : (
              <video src={viewer.url} controls autoPlay />
            )}
          </div>
        </div>
      )}
    </div>
  );
}
