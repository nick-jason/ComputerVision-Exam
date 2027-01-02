import { useRef, useState } from "react";
import type { CSSProperties } from "react";
import { detectSeats } from "../api";
import { Icon } from "./Icon";
import { SeatList, SeatOverlay } from "./SeatEditor";
import { StateView } from "./StateView";
import { VideoInput } from "./VideoInput";
import { formatClock, formatFileSize } from "../lib/format";
import { loadSeats, numberSeats, seatsValid } from "../lib/seats";
import type { Seat } from "../types";

// Server defaults (backend/config.yaml). Only used to warn before a long upload.
const MAX_BYTES = 500 * 1024 * 1024;
const MAX_SECONDS = 600;

type Front = "bottom" | "top";

/** The picked video before upload: look at it, optionally mark the seats, then start. */
export function AnalysisSetup({
  file,
  url,
  onPick,
  onCancel,
  onStart,
}: {
  file: File;
  url: string;
  onPick: (file: File) => void;
  onCancel: () => void;
  onStart: (seats: Seat[]) => void;
}) {
  const [seats, setSeats] = useState<Seat[]>([]);
  const [front, setFront] = useState<Front>("bottom");
  const [noPreview, setNoPreview] = useState(false);
  const [duration, setDuration] = useState(0);
  const [ratio, setRatio] = useState(16 / 9);
  const [frameAt, setFrameAt] = useState(0.1);
  const [detecting, setDetecting] = useState(false);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  const tooBig = file.size > MAX_BYTES;
  const tooLong = duration > MAX_SECONDS;

  // Adding or deleting a box renumbers front to back; typing a name does not.
  function changeSeats(next: Seat[]): void {
    setSeats(next.length !== seats.length ? numberSeats(next, front) : next);
  }

  function changeFront(next: Front): void {
    setFront(next);
    setSeats(numberSeats(seats, next));
  }

  function copyFromLive(): void {
    const saved = loadSeats();
    if (saved.length === 0) {
      setMessage({ text: "No seats are saved on the Live page yet.", error: true });
      return;
    }
    setSeats(saved);
    setMessage(null);
  }

  async function handleDetect(): Promise<void> {
    const video = videoRef.current;
    if (!video || video.videoWidth === 0 || detecting) return;
    const scale = Math.min(1, 1920 / video.videoWidth);
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(video.videoWidth * scale);
    canvas.height = Math.round(video.videoHeight * scale);
    canvas.getContext("2d")?.drawImage(video, 0, 0, canvas.width, canvas.height);
    setDetecting(true);
    setMessage(null);
    try {
      const image = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
      if (!image) throw new Error("Could not read this frame. Try another one.");
      const rects = await detectSeats(image);
      setSeats(numberSeats(rects.map((rect) => ({ name: "Seat 1", rect })), front));
      setMessage(
        rects.length === 0
          ? { text: "No seats found in this frame. Try another frame, or draw them by hand.", error: true }
          : {
              text: `Found ${rects.length} ${rects.length === 1 ? "seat" : "seats"}. Check the boxes: draw a missing one, delete a wrong one, or rename them.`,
              error: false,
            },
      );
    } catch (err) {
      setMessage({ text: err instanceof Error ? err.message : "Seat detection failed", error: true });
    } finally {
      setDetecting(false);
    }
  }

  return (
    <div className="setup">
      <div className="setup-file">
        <span className="job-icon" aria-hidden="true">
          <Icon name="film" size={20} />
        </span>
        <span className="job-main">
          <strong>{file.name}</strong>
          <span className="job-note">
            {formatFileSize(file.size)}
            {duration > 0 && ` · ${formatClock(duration)}`}
          </span>
        </span>
        <span className="events-actions">
          <label className="link-btn pill tone tone-amber setup-change">
            Change video
            <VideoInput onPick={onPick} />
          </label>
          <button
            type="button"
            className="icon-btn"
            data-tooltip="Remove video"
            aria-label="Remove video"
            onClick={onCancel}
          >
            <Icon name="x" size={16} />
          </button>
        </span>
      </div>

      {(tooBig || tooLong) && (
        <p className="banner" role="status">
          This video is {tooBig ? "larger than 500 MB" : "longer than 10 minutes"}, so the server will probably reject it.
          Trim it first, or pick another one.
        </p>
      )}

      <div className="setup-grid">
        {noPreview ? (
          <StateView
            kind="empty"
            bare
            icon="film"
            title="This browser can't preview the video"
            description="It can still be analyzed. Seats can't be drawn here, but you can copy them from the Live page."
          />
        ) : (
          <div className="setup-stage">
            <div className="seat-preview" style={{ "--ratio": ratio } as CSSProperties}>
              <video
                ref={videoRef}
                src={`${url}#t=0.1`}
                muted
                playsInline
                preload="auto"
                onLoadedMetadata={(e) => {
                  const v = e.currentTarget;
                  setDuration(Number.isFinite(v.duration) ? v.duration : 0);
                  if (v.videoWidth > 0) setRatio(v.videoWidth / v.videoHeight);
                }}
                onError={() => setNoPreview(true)}
              />
              <SeatOverlay seats={seats} onChange={changeSeats} />
            </div>
            {duration > 0 && (
              <label className="frame-picker">
                Frame
                <input
                  type="range"
                  min={0}
                  max={duration}
                  step={0.1}
                  value={frameAt}
                  onChange={(e) => {
                    const t = Number(e.target.value);
                    setFrameAt(t);
                    if (videoRef.current) videoRef.current.currentTime = t;
                  }}
                />
                <span className="frame-time">
                  {formatClock(frameAt)} / {formatClock(duration)}
                </span>
              </label>
            )}
          </div>
        )}

        <div className="setup-side">
          <div className="setup-side-head">
            <h3>Seats</h3>
            <span className="logs-tab-count">{seats.length > 0 ? seats.length : "Optional"}</span>
            {seats.length > 0 && (
              <button type="button" className="link-btn" onClick={() => changeSeats([])}>
                Delete all
              </button>
            )}
          </div>
          <p className="job-note">
            {noPreview
              ? "Mark who sits where, so results show a seat name instead of a number."
              : "Mark who sits where, so results show a seat name instead of a number. Detect them, or drag on the video to draw a box."}
          </p>
          <div className="setup-tools">
            {!noPreview && (
              <button
                type="button"
                className="secondary-btn"
                disabled={detecting}
                data-tooltip={seats.length > 0 ? "Replaces the current boxes" : undefined}
                onClick={() => void handleDetect()}
              >
                <Icon name="search" size={16} />
                {detecting ? "Detecting…" : seats.length > 0 ? "Detect again" : "Detect seats"}
              </button>
            )}
            <button type="button" className="secondary-btn" onClick={copyFromLive}>
              Copy from Live
            </button>
          </div>
          {message && (
            <p className={message.error ? "setup-message is-error" : "setup-message"} role="status">
              {message.text}
            </p>
          )}
          {seats.length > 0 && (
            <>
              <label className="setup-front">
                Front row is at the
                <select value={front} onChange={(e) => changeFront(e.target.value as Front)}>
                  <option value="bottom">bottom of the picture</option>
                  <option value="top">top of the picture</option>
                </select>
              </label>
              <div className="setup-seats">
                <SeatList seats={seats} onChange={changeSeats} />
              </div>
            </>
          )}
          <button
            type="button"
            className="btn-lg setup-start"
            disabled={!seatsValid(seats) || detecting}
            onClick={() => onStart(seats)}
          >
            <Icon name="play" />
            {seats.length > 0
              ? `Analyze with ${seats.length} ${seats.length === 1 ? "seat" : "seats"}`
              : "Analyze video"}
          </button>
        </div>
      </div>
    </div>
  );
}
