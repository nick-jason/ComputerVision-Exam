import { useState } from "react";
import type { DragEvent } from "react";
import { Icon } from "./Icon";

const EXTENSIONS = [".mp4", ".webm", ".mov", ".mkv", ".avi"]; // what the server accepts

export function isSupportedVideo(file: File): boolean {
  const name = file.name.toLowerCase();
  return EXTENSIONS.some((ext) => name.endsWith(ext));
}

/** The hidden file input; put it inside the <label> that should open the file dialog. */
export function VideoInput({ onPick }: { onPick: (file: File) => void }) {
  return (
    <input
      className="visually-hidden"
      type="file"
      accept={`video/*,${EXTENSIONS.join(",")}`}
      onChange={(e) => {
        const file = e.target.files?.[0];
        e.target.value = ""; // so the same file can be picked again
        if (file) onPick(file);
      }}
    />
  );
}

/** Drop a video here, or click anywhere on it to choose one. */
export function Dropzone({ onPick }: { onPick: (file: File) => void }) {
  const [over, setOver] = useState(false);

  function drop(e: DragEvent): void {
    e.preventDefault();
    setOver(false);
    const file = e.dataTransfer.files?.[0];
    if (file) onPick(file);
  }

  return (
    <label
      className={over ? "dropzone active" : "dropzone"}
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={(e) => {
        // Moving onto the text or button inside is not leaving.
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false);
      }}
      onDrop={drop}
    >
      <span className="state-icon" aria-hidden="true">
        <Icon name="upload" size={24} />
      </span>
      <span className="dropzone-text">
        <strong>{over ? "Drop it to continue" : "Drag and drop a video here"}</strong>
        <span>MP4, WebM, MOV, MKV or AVI, up to 500 MB and 10 minutes</span>
      </span>
      <span className="upload-btn">Choose video</span>
      <VideoInput onPick={onPick} />
    </label>
  );
}
