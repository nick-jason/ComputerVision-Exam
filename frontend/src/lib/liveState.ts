import type { FrameResult } from "../types";

export type LiveState = "live" | "connecting" | "ready";

/** null while the camera is off. */
export function liveStateOf({
  streaming,
  latest,
  cameraOn,
}: {
  streaming: boolean;
  latest: FrameResult | null;
  cameraOn: boolean;
}): LiveState | null {
  return streaming ? (latest ? "live" : "connecting") : cameraOn ? "ready" : null;
}

export const LIVE_STATE_LABEL: Record<LiveState, string> = { live: "Live", connecting: "Connecting…", ready: "Camera on" };
