import { useEffect, useRef, useState } from "react";
import { streamUrl } from "../api";
import { behaviorLabel } from "../lib/behaviors";
import { loadSeats, saveSeats, seatsMessage, seatsValid } from "../lib/seats";
import { clearCanvas, drawResult } from "../overlay";
import type { FrameResult, Seat, User } from "../types";

const CAPTURE_WIDTH = 1280; // smaller frames lose the back rows, whatever the server's imgsz
const CAPTURE_INTERVAL_MS = 100; // ~10 fps uploads; server inference is the bottleneck

/**
 * Owns the browser camera, the analysis WebSocket and the alert log.
 * Extracted from App so the page shell stays about layout and routing.
 */
export function useLiveSession(user: User | null, onSessionClosed?: () => void) {
  const [streaming, setStreaming] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [latest, setLatest] = useState<FrameResult | null>(null);
  const [mirror, setMirror] = useState(false);
  const [beepOn, setBeepOn] = useState(true);
  const [cameraOn, setCameraOn] = useState(false);
  const [alertLog, setAlertLog] = useState<{ time: string; text: string }[]>([]);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const timerRef = useRef<number | undefined>(undefined);
  const audioRef = useRef<AudioContext | null>(null);
  const mirrorRef = useRef(false);
  const beepRef = useRef(true);
  const connectingRef = useRef(false);
  const closedRef = useRef(onSessionClosed);
  closedRef.current = onSessionClosed;
  const userRef = useRef(user);
  userRef.current = user;
  const [seats, setSeats] = useState<Seat[]>(loadSeats);
  const seatsRef = useRef(seats);
  seatsRef.current = seats;

  function sendSeats(): void {
    const ws = wsRef.current;
    if (ws?.readyState === WebSocket.OPEN && seatsValid(seatsRef.current)) {
      ws.send(seatsMessage(seatsRef.current));
    }
  }

  // Half-typed (empty or duplicate) names are neither saved nor sent.
  useEffect(() => {
    if (!seatsValid(seats)) return;
    saveSeats(seats);
    sendSeats();
  }, [seats]);

  useEffect(() => {
    return () => {
      window.clearInterval(timerRef.current);
      wsRef.current?.close();
      streamRef.current?.getTracks().forEach((track) => track.stop());
    };
  }, []);

  function handleMirrorChange(next: boolean): void {
    setMirror(next);
    mirrorRef.current = next;
  }

  function handleBeepChange(next: boolean): void {
    setBeepOn(next);
    beepRef.current = next;
  }

  function addLog(text: string): void {
    setAlertLog((prev) =>
      [...prev, { time: new Date().toLocaleTimeString(), text }].slice(-30),
    );
  }

  function beep(): void {
    if (!beepRef.current) return;
    try {
      if (!audioRef.current) {
        const Ctor = window.AudioContext;
        if (!Ctor) return;
        audioRef.current = new Ctor();
      }
      const ctx = audioRef.current;
      void ctx.resume();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.frequency.value = 880;
      gain.gain.setValueAtTime(0.12, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.18);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.2);
    } catch {
      // Audio is best-effort only.
    }
  }

  function captureFrame(): void {
    const video = videoRef.current;
    const ws = wsRef.current;
    if (!video || !ws || ws.readyState !== WebSocket.OPEN) return;
    if (video.videoWidth === 0) return;
    // Latest-wins: drop frames while the socket is backed up.
    if (ws.bufferedAmount > 600_000) return;

    const width = Math.min(CAPTURE_WIDTH, video.videoWidth);
    const height = Math.round((width * video.videoHeight) / video.videoWidth);
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    if (mirrorRef.current) {
      ctx.translate(width, 0);
      ctx.scale(-1, 1);
    }
    ctx.drawImage(video, 0, 0, width, height);
    canvas.toBlob(
      (blob) => {
        if (blob && wsRef.current?.readyState === WebSocket.OPEN) {
          wsRef.current.send(blob);
        }
      },
      "image/jpeg",
      0.72,
    );
  }

  function handleMessage(event: MessageEvent): void {
    let data: FrameResult;
    try {
      data = JSON.parse(String(event.data)) as FrameResult;
    } catch {
      return;
    }
    if (data.type === "status") {
      setStatus(
        data.status === "loading_models"
          ? "Loading models on the server… first frames can take a while."
          : "Live — analysis running.",
      );
      return;
    }
    if (data.type === "error") {
      if (data.error === "session_busy") {
        setStatus("Another analysis session is already active. Try again later.");
      } else if (data.error === "session_expired") {
        setStatus("Session ended (showcase time limit). Start again to continue.");
      } else if (data.error === "inference_failed") {
        setStatus("Analysis crashed on the server. Start again to restart it.");
      }
      // Server is closing/rejecting this session; stop the local loop now.
      if (
        data.error === "session_busy" ||
        data.error === "session_expired" ||
        data.error === "inference_failed"
      ) {
        window.clearInterval(timerRef.current);
        timerRef.current = undefined;
        setStreaming(false);
      }
      return; // transient errors (bad_frame etc.) are ignored
    }
    if (data.type === "result") {
      setLatest(data);
      const canvas = canvasRef.current;
      const ctx = canvas?.getContext("2d");
      if (canvas && ctx && data.width && data.height) {
        if (canvas.width !== data.width || canvas.height !== data.height) {
          canvas.width = data.width;
          canvas.height = data.height;
        }
        drawResult(ctx, data);
      }
      if (data.alerts && data.alerts.length > 0) {
        beep();
        for (const alert of data.alerts) {
          const seat = data.people?.find((p) => p.track_id === alert.track_id)?.seat;
          addLog(`${behaviorLabel(alert.behavior)} · ${seat ?? `#${alert.track_id}`}`);
        }
      }
    }
  }

  async function startAnalysis(): Promise<void> {
    const video = videoRef.current;
    if (!video || connectingRef.current || wsRef.current) return;
    connectingRef.current = true;
    setStatus(null);
    try {
      if (!streamRef.current) {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: "user" },
          audio: false,
        });
        streamRef.current = stream;
        video.srcObject = stream;
        await video.play();
        setCameraOn(true);
      }
    } catch {
      connectingRef.current = false;
      setStatus("Camera access failed — check browser permission and that no other app is using the camera.");
      return;
    }

    const ws = new WebSocket(streamUrl());
    wsRef.current = ws;
    ws.onopen = () => {
      if (wsRef.current !== ws) return;
      connectingRef.current = false;
      setStreaming(true);
      setCameraOn(true);
      addLog("Analysis started");
      setStatus("Connected — loading models on the server…");
      sendSeats(); // the server holds them until the models are ready
      window.clearInterval(timerRef.current);
      timerRef.current = window.setInterval(captureFrame, CAPTURE_INTERVAL_MS);
    };
    ws.onmessage = (event) => {
      if (wsRef.current !== ws) return;
      handleMessage(event);
    };
    ws.onerror = () => {
      if (wsRef.current !== ws) return;
      setStatus("Connection error — is the server running?");
    };
    ws.onclose = () => {
      if (wsRef.current !== ws) return;
      connectingRef.current = false;
      window.clearInterval(timerRef.current);
      timerRef.current = undefined;
      wsRef.current = null;
      setStreaming(false);
      // Only replace a "running" message; a refusal or error already says why.
      setStatus((prev) =>
        prev && /^(Live|Connected|Loading)/.test(prev)
          ? "Connection lost. Nothing is being analyzed; click Start analysis."
          : prev,
      );
      if (userRef.current?.role === "owner") closedRef.current?.();
    };
  }

  function stopAnalysis(): void {
    connectingRef.current = false;
    window.clearInterval(timerRef.current);
    timerRef.current = undefined;
    const ws = wsRef.current;
    wsRef.current = null;
    ws?.close();
    setStreaming(false);
    setStatus("Analysis stopped.");
    clearCanvas(canvasRef.current);
  }

  function stopCamera(): void {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    setCameraOn(false);
    if (videoRef.current) videoRef.current.srcObject = null;
  }

  function handleStopCamera(): void {
    if (streaming) stopAnalysis();
    stopCamera();
    setStatus("Camera stopped. Click Start analysis to use the camera again.");
    addLog("Camera stopped");
  }

  function reset(): void {
    stopAnalysis();
    stopCamera();
    setLatest(null);
  }

  return {
    streaming,
    status,
    latest,
    mirror,
    beepOn,
    cameraOn,
    alertLog,
    seats,
    setSeats,
    videoRef,
    canvasRef,
    handleMirrorChange,
    handleBeepChange,
    startAnalysis,
    stopAnalysis,
    handleStopCamera,
    clearAlertLog: () => setAlertLog([]),
    reset,
  };
}
