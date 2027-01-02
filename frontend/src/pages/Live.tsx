import { useState } from "react";
import type { CSSProperties } from "react";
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
import { formatDuration } from "../lib/format";
import { LIVE_STATE_LABEL, liveStateOf } from "../lib/liveState";
import type { EventRow } from "../types";

type LiveSession = ReturnType<typeof useLiveSession>;

/** Above this, boxes and alerts visibly lag behind the video. */
const SLOW_MS = 2000;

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

  const editing = editingSeats && cameraOn;
  const slow = streaming && (latest?.total_ms ?? 0) > SLOW_MS;

  return (
    <div
      className="layout live-layout"
      style={{
        display: active ? "grid" : "none",
        ...(latest?.width && latest.height ? ({ "--stage-ratio": latest.width / latest.height } as CSSProperties) : undefined),
      }}
    >
      <div className="main-col">
        <div className="stage-card">
        <section className="stage">
          <video
            ref={videoRef}
            muted
            playsInline
            style={{ transform: mirror ? "scaleX(-1)" : "none" }}
          />
          <canvas ref={canvasRef} width={640} height={480} />
          {editing && <SeatOverlay seats={seats} onChange={setSeats} />}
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
            aria-pressed={editing}
            onClick={() => setEditingSeats((v) => !v)}
          >
            Edit seats
          </button>
          <span className="controls-spacer" />
          <label className="toggle-chip" data-tooltip="Mirror view">
            <Icon name="flip" />
            <span className="chip-text">Mirror view</span>
            <input type="checkbox" role="switch" aria-label="Mirror view" className="switch" checked={mirror} onChange={(e) => handleMirrorChange(e.target.checked)} />
          </label>
          <label className="toggle-chip" data-tooltip="Beep on alert">
            <Icon name="bell" />
            <span className="chip-text">Beep on alert</span>
            <input type="checkbox" role="switch" aria-label="Beep on alert" className="switch" checked={beepOn} onChange={(e) => handleBeepChange(e.target.checked)} />
          </label>
        </section>
        </div>

        {alertsNow.length > 0 && (
          <p className="alert-line" role="alert">
            Alert: {alertsNow.map((a) => `${behaviorLabel(a.behavior)} (${seatOrId(a.track_id)})`).join(", ")}
          </p>
        )}
        {(status || latest) && (
          <section className="live-status" title={latest ? `Frame ${latest.seq ?? "-"}` : undefined}>
            <p className="status" aria-live="polite">{status}</p>
            {latest && (
              <dl className="live-metrics">
                <div>
                  <dt>People</dt>
                  <dd>{latest.people?.length ?? 0}</dd>
                </div>
                <div>
                  <dt>Pose inference</dt>
                  <dd>{formatDuration(latest.infer_ms)}</dd>
                </div>
                <div>
                  <dt>Per frame</dt>
                  <dd className={slow ? "is-slow" : undefined}>{formatDuration(latest.total_ms)}</dd>
                </div>
              </dl>
            )}
            {slow && (
              <p className="live-slow">
                <Icon name="info" size={16} />
                The server needs {formatDuration(latest?.total_ms)} per frame, so boxes and alerts arrive late. Closing other heavy programs on it can help.
              </p>
            )}
            {taggedPeople.length > 0 && (
              <div className="stats">
                {taggedPeople.map((p, index) => (
                  <span key={`${p.track_id}-${index}`} className="behavior-badge">
                    {p.seat ?? `#${p.track_id ?? "?"}`} {p.tags}
                  </span>
                ))}
              </div>
            )}
          </section>
        )}
        {isOwner && cameraOn && <LiveMissedForm videoRef={videoRef} />}

        <p className="muted small">
          Camera frames are sent to the server for analysis
          {isOwner ? "; event clips/snapshots are saved to your owner folder." : "; nothing is saved for the showcase account."}
        </p>
      </div>

      <aside className="side-col">
        {/* The seat list needs the room, so the events step aside until Done. */}
        {editing && (
          <SeatPanel seats={seats} onChange={setSeats} onDone={() => setEditingSeats(false)} />
        )}
        {latest && <SuspiciousPanel frame={latest} />}
        {editing ? null : isOwner ? (
          <RecentEvents events={events} loading={eventsLoading} error={eventsError} verdicts={verdicts} viewingKey={viewingKey} onView={onView} />
        ) : (
          <SessionLog entries={alertLog} onClear={clearAlertLog} />
        )}
      </aside>
    </div>
  );
}
