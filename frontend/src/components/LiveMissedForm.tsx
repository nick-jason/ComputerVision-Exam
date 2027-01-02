import { useRef, useState } from "react";
import type { FormEvent, RefObject } from "react";
import { sendLiveMissed } from "../api";

/** Report something the live analysis did not detect, with a picture of that moment. */
export function LiveMissedForm({ videoRef }: { videoRef: RefObject<HTMLVideoElement> }) {
  const [note, setNote] = useState("");
  const [message, setMessage] = useState("");
  const frame = useRef<Promise<Blob | null> | null>(null);

  // Taken on focus: by the time the note is typed, the moment has passed.
  function capture(): void {
    const video = videoRef.current;
    if (!video?.videoWidth) return;
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d")?.drawImage(video, 0, 0);
    frame.current = new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9));
  }

  async function submit(e: FormEvent): Promise<void> {
    e.preventDefault();
    const blob = await frame.current;
    if (!blob) {
      setMessage("No camera picture yet.");
      return;
    }
    try {
      await sendLiveMissed(blob, note);
      // The next report needs its own picture: drop this one and make the box refocus.
      frame.current = null;
      (document.activeElement as HTMLElement | null)?.blur();
      setNote("");
      setMessage("Feedback saved.");
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Could not save feedback");
    }
  }

  return (
    <form className="missed-form" onSubmit={(e) => void submit(e)}>
      <label>
        Missed something? (click here at that moment)
        <input
          value={note}
          maxLength={300}
          required
          placeholder="e.g. phone on the front desk"
          onFocus={capture}
          onChange={(e) => setNote(e.target.value)}
        />
      </label>
      <button type="submit" className="secondary-btn">
        Report missed
      </button>
      <span className="muted small" role="status">{message}</span>
    </form>
  );
}
