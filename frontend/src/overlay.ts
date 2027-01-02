import { corners } from "./lib/seats";
import type { FrameResult } from "./types";

// COCO-17 skeleton edges (mirrors SKELETON_EDGES in src/models.py).
const SKELETON_EDGES: [number, number][] = [
  [5, 7], [7, 9], [6, 8], [8, 10],
  [5, 6],
  [5, 11], [6, 12], [11, 12],
  [11, 13], [13, 15], [12, 14], [14, 16],
  [0, 1], [0, 2], [1, 3], [2, 4],
  [0, 5], [0, 6],
];

const LEFT_IDX = new Set([1, 3, 5, 7, 9, 11, 13, 15]);
const RIGHT_IDX = new Set([2, 4, 6, 8, 10, 12, 14, 16]);
const KPT_CONF = 0.3;

const COLOR_LEFT = "#1e90ff";
const COLOR_RIGHT = "#ff901e";
const COLOR_CENTER = "#50dc50";
const COLOR_LEVEL = { low: "#22c55e", mid: "#facc15", high: "#ef4444" };
const COLOR_PHONE = "#ffdc00";
const COLOR_SEAT = "#b48cff";

function pointColor(index: number): string {
  if (RIGHT_IDX.has(index)) return COLOR_RIGHT;
  if (LEFT_IDX.has(index)) return COLOR_LEFT;
  return COLOR_CENTER;
}

function edgeColor(a: number, b: number): string {
  if (RIGHT_IDX.has(a) || RIGHT_IDX.has(b)) return COLOR_RIGHT;
  if (LEFT_IDX.has(a) || LEFT_IDX.has(b)) return COLOR_LEFT;
  return COLOR_CENTER;
}

function drawLabel(
  ctx: CanvasRenderingContext2D,
  text: string,
  x: number,
  y: number,
  background: string,
  size = 14,
  weight = "",
): void {
  // Sizes are for a 640px-wide frame; bigger frames are shrunk more on screen.
  const k = Math.max(1, ctx.canvas.width / 640);
  ctx.font = `${weight} ${size * k}px system-ui, sans-serif`.trim();
  const tw = ctx.measureText(text).width;
  const labelY = Math.max(18 * k, y - 6 * k);
  ctx.fillStyle = background;
  ctx.fillRect(x, labelY - 16 * k, tw + 10 * k, 20 * k);
  ctx.fillStyle = "#000000";
  ctx.fillText(text, x + 5 * k, labelY - 2 * k);
}

function drawSeats(ctx: CanvasRenderingContext2D, result: FrameResult): void {
  const { width, height } = ctx.canvas;
  for (const seat of result.seats ?? []) {
    const points = corners(seat);
    ctx.strokeStyle = COLOR_SEAT;
    ctx.lineWidth = 2 * Math.max(1, width / 640);
    ctx.beginPath();
    for (const [x, y] of points) ctx.lineTo(x * width, y * height);
    ctx.closePath();
    ctx.stroke();
    drawLabel(ctx, seat.name, points[3][0] * width, points[3][1] * height, COLOR_SEAT);
  }
}

/** Draw one server result. The canvas must already be sized to the frame. */
export function drawResult(ctx: CanvasRenderingContext2D, result: FrameResult): void {
  const width = ctx.canvas.width;
  const height = ctx.canvas.height;
  ctx.clearRect(0, 0, width, height);
  const thickness = Math.max(1, Math.round(width / 640), Math.round(Math.min(width, height) / 480));
  const radius = Math.max(2, thickness + 1);

  drawSeats(ctx, result);

  for (const person of result.people ?? []) {
    const [x1, y1, x2, y2] = person.bbox;
    // Green below half the alert threshold, yellow up to it, red (thicker) from it.
    const score = person.score ?? 0;
    const limit = result.suspicious_threshold ?? 50;
    const level = score >= limit ? "high" : score >= limit / 2 ? "mid" : "low";
    const color = COLOR_LEVEL[level];
    ctx.strokeStyle = color;
    ctx.lineWidth = level === "high" ? thickness * 2 : thickness;
    ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);

    const who = person.seat ?? (person.track_id !== null ? `#${person.track_id}` : "det");
    const label = [who, String(score), person.activity].filter(Boolean).join(" · ");
    drawLabel(ctx, label, x1, y1 - 6, color, 15, "bold");

    ctx.lineWidth = thickness;
    for (const [a, b] of SKELETON_EDGES) {
      const pa = person.keypoints[a];
      const pb = person.keypoints[b];
      if (!pa || !pb || pa[2] < KPT_CONF || pb[2] < KPT_CONF) continue;
      ctx.strokeStyle = edgeColor(a, b);
      ctx.beginPath();
      ctx.moveTo(pa[0], pa[1]);
      ctx.lineTo(pb[0], pb[1]);
      ctx.stroke();
    }

    for (let i = 0; i < person.keypoints.length; i += 1) {
      const kp = person.keypoints[i];
      if (!kp || kp[2] < KPT_CONF) continue;
      ctx.fillStyle = pointColor(i);
      ctx.beginPath();
      ctx.arc(kp[0], kp[1], radius, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  for (const phone of result.phones ?? []) {
    const [x1, y1, x2, y2] = phone.bbox;
    ctx.strokeStyle = COLOR_PHONE;
    ctx.lineWidth = thickness;
    ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
    drawLabel(ctx, `${phone.label || "phone"} ${phone.conf.toFixed(2)}`, x1, y1 - 6, COLOR_PHONE);
  }
}

export function clearCanvas(canvas: HTMLCanvasElement | null): void {
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (ctx) ctx.clearRect(0, 0, canvas.width, canvas.height);
}
