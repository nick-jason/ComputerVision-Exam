import { fileUrl } from "../api";
import type { EventRow } from "../types";
import { behaviorLabel } from "./behaviors";
import { formatEventTime } from "./format";

/** What the media viewer shows; `key` links it back to its event row. */
export interface MediaItem {
  kind: "image" | "video";
  url: string;
  title: string;
  key?: string;
}

/** Events younger than this get the pulsing NEW chip in the sidebar roster. */
const NEW_EVENT_MS = 60_000;
export const eventKey = (row: EventRow): string => `${row.timestamp}-${row.behavior}-${row.track_id}`;
export const isNewEvent = (row: EventRow, now: number): boolean => {
  const t = new Date(row.timestamp).getTime();
  return !Number.isNaN(t) && now - t < NEW_EVENT_MS;
};

export function snapshotOf(row: EventRow): MediaItem | null {
  const url = fileUrl(row.snapshot_url);
  return url ? { kind: "image", url, key: eventKey(row), title: `Snapshot · ${behaviorLabel(row.behavior)} · ${formatEventTime(row.timestamp)}` } : null;
}

export function clipOf(row: EventRow): MediaItem | null {
  const url = fileUrl(row.clip_url);
  return url ? { kind: "video", url, key: eventKey(row), title: `Clip · ${behaviorLabel(row.behavior)} · ${formatEventTime(row.timestamp)}` } : null;
}
