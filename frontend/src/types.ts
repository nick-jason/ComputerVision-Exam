export interface User {
  username: string;
  role: string; // "owner" | "showcase"
}

export interface Seat {
  name: string;
  rect: [number, number, number, number]; // x1,y1,x2,y2 as fractions of the frame
  quad?: [number, number][]; // 4 dragged corners; rect is then their bounding box
}

export interface EventMeta {
  seat?: string;
  reason?: string; // why a "suspicious" event fired
  durations?: Record<string, number>; // seconds per behavior, kept when rows merge
  video_s?: number; // analyzed videos: middle of the event, in seconds from the start
  person_box?: [number, number, number, number]; // the person in the snapshot, as fractions of it
}

export interface Person {
  seat?: string | null;
  score?: number; // suspicious score 0-100
  activity?: string; // what they are doing, e.g. "Phone use, Talking"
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
  seats?: Seat[];
  phones?: PhoneBox[];
  counts?: Record<string, number>;
  suspicious_scores?: Record<string, number>;
  suspicious_threshold?: number;
  alerts?: { behavior: string; track_id: number; suspicious_score?: number }[];
  active_events?: { behavior: string; track_id: number }[];
  recording?: boolean;
  record_enabled?: boolean;
  status?: string;
  error?: string;
}

export interface AnalysisEvent {
  timestamp: string;
  ended_at?: string;
  track_id: number;
  behavior: string;
  confidence: number;
  duration_s: number;
  bbox: number[];
  meta?: EventMeta;
}

export interface AnalysisSummary {
  frames_processed: number;
  duration_s: number;
  by_behavior: Record<string, { count: number; duration_s: number }>;
}

export type Verdict = "correct" | "wrong";
/** Answers given in this session; null means taken back. */
export type GivenVerdicts = Record<string, Verdict | null>;

export interface AnalysisJob {
  id: string;
  username?: string;
  filename: string;
  status: string; // queued | processing | done | failed | cancelled
  progress: number;
  error?: string;
  summary?: AnalysisSummary | null;
  storage_path?: string;
  output_storage_path?: string;
  events?: AnalysisEvent[];
  feedback?: Record<string, Verdict>; // by event index; only sent to the owner
  detections?: number; // in the job list, for the owner: events found in a finished video
  unchecked?: number; // how many of those have no ✓/✗ yet
  created_at?: string;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface EventRow {
  id?: string;
  timestamp: string;
  ended_at?: string;
  track_id: number;
  behavior: string;
  confidence: number;
  suspicious_score?: number;
  feedback?: Verdict;
  duration_s: number;
  bbox: number[];
  snapshot_path?: string;
  clip_path?: string;
  snapshot_url?: string | null;
  clip_url?: string | null;
  meta?: EventMeta;
}
