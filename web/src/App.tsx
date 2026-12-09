import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { clearEvents, fetchEvents, fetchQuickLoginEnabled, fileUrl, login, logout, me, quickLogin, streamUrl } from "./api";
import { clearCanvas, drawResult } from "./overlay";
import type { EventRow, FrameResult, User } from "./types";

const CAPTURE_WIDTH = 640;
const CAPTURE_INTERVAL_MS = 100; // ~10 fps uploads; server inference is the bottleneck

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
    }, 3000);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user]);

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

  async function handleClearOwnerLog(): Promise<void> {
    if (!window.confirm("Clear the saved event log? Snapshot/clip files are kept.")) return;
    try {
      await clearEvents();
      setEvents([]);
      setEventsMsg(null);
    } catch (err) {
      setEventsMsg(err instanceof Error ? err.message : "Could not clear the log");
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

      {!isOwner && (
        <p className="banner">
          Showcase demo: live analysis only — nothing is recorded or saved, and the session ends automatically after a few minutes.
        </p>
      )}

      <div className="layout">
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
            <h2>
              Recent events <span className="live-dot" title="Auto-updates every 3 seconds">●</span>
            </h2>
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
                Clear log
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
                      <a href={fileUrl(row.snapshot_url)} target="_blank" rel="noreferrer">
                        snapshot
                      </a>
                    )}
                    {fileUrl(row.clip_url) && (
                      <a href={fileUrl(row.clip_url)} target="_blank" rel="noreferrer">
                        clip
                      </a>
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
    </div>
  );
}
