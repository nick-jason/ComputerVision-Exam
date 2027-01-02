import type { CSSProperties } from "react";
import { useState } from "react";
import { Icon } from "../components/Icon";
import { LiveMissedForm } from "../components/LiveMissedForm";
import { RecentEvents } from "../components/RecentEvents";
import { SeatOverlay, SeatPanel } from "../components/SeatEditor";
import { SessionLog } from "../components/SessionLog";
import { SuspiciousPanel } from "../components/SuspiciousPanel";
import type { EventVerdicts } from "../hooks/useEventVerdicts";
import type { useLiveSession } from "../hooks/useLiveSession";
import { behaviorLabel } from "../lib/behaviors";
import type { MediaItem } from "../lib/events";
import { LIVE_STATE_LABEL, liveStateOf } from "../lib/liveState";
import type { EventRow } from "../types";

type LiveSession = ReturnType<typeof useLiveSession>;

/**
 * Camera, controls and the side panels. Stays mounted while another page is
 * open (`active` only hides it), so the camera and analysis keep running.
 */
export default function Live({
  active,
  isOwner,
  session,
  events,
  eventsLoading,
  eventsError,
  verdicts,
  viewingKey,
  onView,
}: {
  active: boolean;
  isOwner: boolean;
  session: LiveSession;
  events: EventRow[];
  eventsLoading: boolean;
  eventsError: string | null;
  verdicts: EventVerdicts;
  viewingKey?: string;
  onView: (item: MediaItem | null) => void;
}) {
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
  } = session;
  const [editingSeats, setEditingSeats] = useState(false);

  const alertsNow = latest?.alerts ?? [];
  const activeNow = latest?.active_events ?? [];
  const showAlertBadge = alertsNow.length > 0 || activeNow.length > 0;
  const taggedPeople = (latest?.people ?? []).filter((p) => p.tags);
  const seatOrId = (id: number) => latest?.people?.find((p) => p.track_id === id)?.seat ?? `#${id}`;
  const liveState = liveStateOf(session);
  const liveStateLabel = liveState && LIVE_STATE_LABEL[liveState];

  return (
    <div
      className="layout"
      style={{
        display: active ? "grid" : "none",
        ...(latest?.width && latest.height ? ({ "--stage-ratio": latest.width / latest.height } as CSSProperties) : undefined),
      }}
    >
      <div className="main-col">
        <div className="stage-card">
        <section
          className="stage"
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

        {isOwner && cameraOn && <LiveMissedForm videoRef={videoRef} />}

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
        {latest && <SuspiciousPanel frame={latest} />}
        {isOwner ? (
          <RecentEvents events={events} loading={eventsLoading} error={eventsError} verdicts={verdicts} viewingKey={viewingKey} onView={onView} />
        ) : (
          <SessionLog entries={alertLog} onClear={clearAlertLog} />
        )}
      </aside>
    </div>
  );
}
