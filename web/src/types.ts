export interface User {
  username: string;
  role: string; // "owner" | "showcase"
}

export interface Person {
  track_id: number | null;
  bbox: [number, number, number, number];
  conf: number;
  tags: string;
  keypoints: [number, number, number][];
}

export interface PhoneBox {
  bbox: [number, number, number, number];
  conf: number;
  label: string;
}

export interface FrameResult {
  type: string;
  seq?: number;
  width?: number;
  height?: number;
  infer_ms?: number;
  total_ms?: number;
  people?: Person[];
  phones?: PhoneBox[];
  counts?: Record<string, number>;
  alerts?: { behavior: string; track_id: number }[];
  active_events?: { behavior: string; track_id: number }[];
  recording?: boolean;
  record_enabled?: boolean;
  status?: string;
  error?: string;
}

export interface EventRow {
  id?: string;
  timestamp: string;
  ended_at?: string;
  track_id: number;
  behavior: string;
  confidence: number;
  duration_s: number;
  bbox: number[];
  snapshot_path?: string;
  clip_path?: string;
  snapshot_url?: string | null;
  clip_url?: string | null;
}
