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
  suspicion?: number; // points; see suspicion_threshold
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
  suspicion_threshold?: number;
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
  suspicious?: boolean; // the person's points reached the threshold
}

export interface AnalysisSummary {
  frames_processed: number;
  duration_s: number;
  flagged?: number;
  by_behavior: Record<string, { count: number; duration_s: number }>;
}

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
  has_output?: boolean; // backend kept an annotated video (Storage or local)
  events?: AnalysisEvent[];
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
  duration_s: number;
  bbox: number[];
  snapshot_path?: string;
  clip_path?: string;
  snapshot_url?: string | null;
  clip_url?: string | null;
  suspicious?: boolean; // the person's points reached the threshold
}
