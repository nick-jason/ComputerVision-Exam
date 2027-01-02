import type { AnalysisJob, EventRow, Seat, User, Verdict } from "./types";

// Same-origin by default (Vite proxy in dev, FastAPI static serving in prod).
// Set VITE_API_BASE_URL / VITE_WS_URL when hosting the frontend separately
// from the backend (e.g. Cloudflare Pages + tunnel backend).
const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "";

async function errorDetail(response: Response, fallback: string): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: string };
    return body.detail ?? fallback;
  } catch {
    return fallback;
  }
}

export async function login(username: string, password: string): Promise<User> {
  const response = await fetch(`${API_BASE}/api/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify({ username, password }),
  });
  if (!response.ok) {
    throw new Error(await errorDetail(response, `Login failed (${response.status})`));
  }
  const body = (await response.json()) as { user: User };
  return body.user;
}

export async function quickLogin(account: "owner" | "showcase"): Promise<User> {
  const response = await fetch(`${API_BASE}/api/quick-login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify({ account }),
  });
  if (!response.ok) {
    throw new Error(await errorDetail(response, `Quick login failed (${response.status})`));
  }
  const body = (await response.json()) as { user: User };
  return body.user;
}

export async function fetchQuickLoginEnabled(): Promise<boolean> {
  try {
    const response = await fetch(`${API_BASE}/api/health`, { credentials: "include" });
    if (!response.ok) return false;
    const body = (await response.json()) as { quick_login_enabled?: boolean };
    return body.quick_login_enabled === true;
  } catch {
    return false;
  }
}

export async function logout(): Promise<void> {
  await fetch(`${API_BASE}/api/logout`, { method: "POST", credentials: "include" }).catch(
    () => undefined,
  );
}

export async function me(): Promise<User | null> {
  const response = await fetch(`${API_BASE}/api/me`, { credentials: "include" });
  if (!response.ok) return null;
  const body = (await response.json()) as { user: User };
  return body.user;
}

export async function fetchEvents(limit = 30): Promise<EventRow[]> {
  const response = await fetch(`${API_BASE}/api/events?limit=${limit}`, {
    credentials: "include",
  });
  if (!response.ok) {
    throw new Error(await errorDetail(response, `Could not load events (${response.status})`));
  }
  const body = (await response.json()) as { events: EventRow[] };
  return body.events;
}

export async function clearEvents(): Promise<void> {
  const response = await fetch(`${API_BASE}/api/events`, {
    method: "DELETE",
    credentials: "include",
  });
  if (!response.ok) {
    throw new Error(await errorDetail(response, `Could not clear log (${response.status})`));
  }
}

export async function deleteEvent(id: string): Promise<void> {
  const response = await fetch(`${API_BASE}/api/events/${encodeURIComponent(id)}`, {
    method: "DELETE",
    credentials: "include",
  });
  if (!response.ok) {
    throw new Error(await errorDetail(response, `Could not delete event (${response.status})`));
  }
}

export function uploadAnalysis(
  file: File,
  onProgress?: (percent: number) => void,
  seats: Seat[] = [],
): Promise<AnalysisJob> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}/api/analysis`);
    xhr.withCredentials = true;
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) {
        onProgress?.(Math.round((100 * event.loaded) / event.total));
      }
    };
    xhr.onload = () => {
      try {
        const body = JSON.parse(xhr.responseText) as AnalysisJob & { detail?: string };
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(body as AnalysisJob);
        } else {
          reject(new Error(body.detail ?? `Upload failed (${xhr.status})`));
        }
      } catch {
        reject(new Error(`Upload failed (${xhr.status})`));
      }
    };
    xhr.onerror = () => reject(new Error("Upload failed — connection error"));
    const form = new FormData();
    form.append("file", file);
    if (seats.length > 0) form.append("seats", JSON.stringify(seats));
    xhr.send(form);
  });
}

/** Seat boxes (fractions of the frame) found in one still image. */
export async function detectSeats(image: Blob): Promise<Seat["rect"][]> {
  const form = new FormData();
  form.append("file", image, "frame.jpg");
  const response = await fetch(`${API_BASE}/api/seats/detect`, {
    method: "POST",
    credentials: "include",
    body: form,
  });
  if (!response.ok) {
    throw new Error(await errorDetail(response, `Seat detection failed (${response.status})`));
  }
  const body = (await response.json()) as { rects: Seat["rect"][] };
  return body.rects;
}

export async function fetchAnalysisJobs(): Promise<AnalysisJob[]> {
  const response = await fetch(`${API_BASE}/api/analysis`, { credentials: "include" });
  if (!response.ok) {
    throw new Error(await errorDetail(response, `Could not load jobs (${response.status})`));
  }
  const body = (await response.json()) as { jobs: AnalysisJob[] };
  return body.jobs;
}

export async function fetchAnalysisJob(id: string): Promise<AnalysisJob> {
  const response = await fetch(`${API_BASE}/api/analysis/${encodeURIComponent(id)}`, {
    credentials: "include",
  });
  if (!response.ok) {
    throw new Error(await errorDetail(response, `Could not load job (${response.status})`));
  }
  return (await response.json()) as AnalysisJob;
}

export async function cancelAnalysis(id: string): Promise<AnalysisJob> {
  const response = await fetch(`${API_BASE}/api/analysis/${encodeURIComponent(id)}/cancel`, {
    method: "POST",
    credentials: "include",
  });
  if (!response.ok) {
    throw new Error(await errorDetail(response, `Could not cancel job (${response.status})`));
  }
  return (await response.json()) as AnalysisJob;
}

export async function deleteAnalysis(id: string): Promise<void> {
  const response = await fetch(`${API_BASE}/api/analysis/${encodeURIComponent(id)}`, {
    method: "DELETE",
    credentials: "include",
  });
  if (!response.ok) {
    throw new Error(await errorDetail(response, `Could not delete analysis (${response.status})`));
  }
}

export async function sendFeedback(
  id: string,
  body: { verdict: Verdict | "none"; index: number } | { verdict: "missed"; time_s: number; note: string },
): Promise<{ frame: boolean }> {
  const response = await fetch(`${API_BASE}/api/analysis/${encodeURIComponent(id)}/feedback`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    throw new Error(await errorDetail(response, `Could not save feedback (${response.status})`));
  }
  return (await response.json()) as { frame: boolean };
}

export async function sendEventFeedback(id: string, verdict: Verdict | "none"): Promise<{ frame: boolean }> {
  const response = await fetch(`${API_BASE}/api/events/${encodeURIComponent(id)}/feedback`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ verdict }),
  });
  if (!response.ok) {
    throw new Error(await errorDetail(response, `Could not save feedback (${response.status})`));
  }
  return (await response.json()) as { frame: boolean };
}

export async function sendLiveMissed(frame: Blob, note: string): Promise<void> {
  const body = new FormData();
  body.append("file", frame, "frame.jpg");
  body.append("note", note);
  const response = await fetch(`${API_BASE}/api/feedback/live`, { method: "POST", credentials: "include", body });
  if (!response.ok) {
    throw new Error(await errorDetail(response, `Could not save feedback (${response.status})`));
  }
}

export function analysisVideoUrl(id: string): string {
  return `${API_BASE}/api/analysis/${encodeURIComponent(id)}/video?stream=1`;
}

export function fileUrl(path: string | null | undefined): string | undefined {
  if (!path) return undefined;
  return `${API_BASE}${path}`;
}

export function streamUrl(): string {
  const configured = import.meta.env.VITE_WS_URL;
  if (configured) return configured;
  if (API_BASE) {
    const base = API_BASE.replace(/^http/, "ws");
    return `${base}/ws/stream`;
  }
  const protocol = window.location.protocol === "https:" ? "wss" : "ws";
  return `${protocol}://${window.location.host}/ws/stream`;
}
