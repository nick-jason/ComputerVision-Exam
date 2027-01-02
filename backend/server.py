from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal, Optional
from urllib.parse import urlparse

from fastapi import (
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import _load_model, load_config
from src.device import configure_torch, describe, resolve_device
from src.logger import CSV_FIELDS, LOG_FILE_LOCK
from src.models import FaceEngine, ObjectEngine, PoseEngine
from src.pipeline import PipelineEngine
from src.seats import parse_seats, seat_rects
from src.web.auth import LoginLimiter, User, UserStore, make_user_store
from src.web import feedback
from src.web.events_db import PostgresEventWriter
from src.web.jobs import (
    _db_create_job,
    _db_delete_job,
    _db_delete_job_events,
    _ensure_analysis_worker,
    _now_iso,
    _restore_analysis_jobs,
)
from src.web.service import FrameService, decode_jpeg
from src.web.storage import (
    StorageUploadQueue,
    SupabaseStorageUploader,
    storage_key_for_local_path,
)

COOKIE_NAME = "lcv_session"
MAX_FRAME_BYTES = 2_000_000
MAX_CONTROL_BYTES = 16_000


def _apply_control_message(service, text: str) -> bool:
    """Handle a JSON text message on the live socket (currently only
    ``{"type": "seats", "seats": [...]}``). Bad input is ignored, never fatal."""
    if len(text) > MAX_CONTROL_BYTES:
        return False
    try:
        message = json.loads(text)
        if not isinstance(message, dict) or message.get("type") != "seats":
            return False
        service.set_seats(message.get("seats"))
        return True
    except (ValueError, AttributeError) as exc:
        print(f"[web] ignored control message: {exc}", file=sys.stderr, flush=True)
        return False


def _event_row_id(row: dict) -> str:
    """Stable id for a file-backed log row (DB rows use their uuid id)."""
    canonical = json.dumps(row, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def _collect_local_target(raw_path, owner_dir: Path, local_targets: list[Path]) -> None:
    """Map one logged snapshot/clip path to its local file under owner_dir."""
    if not raw_path:
        return
    parts = Path(str(raw_path)).parts
    target = None
    for marker in ("snapshots", "clips"):
        if marker in parts:
            idx = parts.index(marker)
            if idx + 1 < len(parts):
                target = owner_dir / marker / parts[idx + 1]
            break
    if target is None:
        try:
            target = owner_dir / Path(str(raw_path)).relative_to(owner_dir)
        except ValueError:
            target = owner_dir / Path(str(raw_path)).name
    local_targets.append(target)

_FFMPEG_ENCODER: Optional[str] = None
_FFMPEG_ENCODER_CHECKED = False


def _ffmpeg_video_encoder() -> Optional[str]:
    """ffmpeg H.264 encoder name if available (cached), else None.

    Used to transcode older mp4v clips on serve so they are playable in
    browsers (Chrome/Edge/Safari don't decode MPEG-4 Part 2)."""
    global _FFMPEG_ENCODER, _FFMPEG_ENCODER_CHECKED
    if _FFMPEG_ENCODER_CHECKED:
        return _FFMPEG_ENCODER
    _FFMPEG_ENCODER_CHECKED = True
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except Exception:
        return None
    output = proc.stdout or ""
    if "libx264" in output:
        _FFMPEG_ENCODER = "libx264"
    elif "libopenh264" in output:
        _FFMPEG_ENCODER = "libopenh264"
    return _FFMPEG_ENCODER


def _ffmpeg_transcode_command(ffmpeg: str, source: str, encoder: str, output: str = "-") -> list[str]:
    """ffmpeg command for a browser-playable H.264 MP4 (no audio).

    output "-" streams a fragmented MP4 to stdout; a file path writes a
    regular MP4 with the index up front (faststart) for Range playback."""
    # libopenh264 rejects the x264-only -preset/-crf flags; use a bitrate.
    quality = ["-preset", "veryfast", "-crf", "23"] if encoder == "libx264" else ["-b:v", "2M"]
    to_file = output != "-"
    return [
        ffmpeg, "-v", "error", *(["-y"] if to_file else []), "-i", source,
        "-an", "-c:v", encoder, *quality, "-pix_fmt", "yuv420p",
        "-movflags", "+faststart" if to_file else "frag_keyframe+empty_moov+default_base_moof",
        "-f", "mp4", output,
    ]


# Browser-playable clip cache. Transcoding used to run on *every* view and
# streamed through a pipe without HTTP Range support, so the UI had to download
# the whole clip before it could show (and seek) it. Now: H.264 sources are
# served as-is, others are transcoded once into this cache and served as plain
# files (Range-capable, so playback starts immediately and seeking works).
_CLIP_CACHE_DIR = Path(tempfile.gettempdir()) / "cv-exam-clip-cache"
_CLIP_CACHE_MAX_BYTES = 1024 * 1024 * 1024  # prune oldest beyond ~1 GB
_BROWSER_CODECS = {"h264", "vp8", "vp9", "av1"}
_CODEC_CACHE: dict[str, Optional[str]] = {}
_CLIP_LOCKS: dict[str, threading.Lock] = {}
_CLIP_LOCKS_GUARD = threading.Lock()


def _video_codec(source: str, cache_key: str) -> Optional[str]:
    """First video stream's codec name via ffprobe (cached per key), else None."""
    if cache_key in _CODEC_CACHE:
        return _CODEC_CACHE[cache_key]
    codec: Optional[str] = None
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        try:
            proc = subprocess.run(
                [ffprobe, "-v", "error", "-select_streams", "v:0",
                 "-show_entries", "stream=codec_name", "-of", "csv=p=0", source],
                capture_output=True, text=True, timeout=15,
            )
            lines = (proc.stdout or "").strip().splitlines()
            codec = lines[0].strip().rstrip(",") or None if lines else None
        except Exception:
            codec = None
    if codec is not None:
        _CODEC_CACHE[cache_key] = codec
    return codec


def _prune_clip_cache() -> None:
    try:
        files = sorted(
            (p for p in _CLIP_CACHE_DIR.glob("*.mp4") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
        )
        total = sum(p.stat().st_size for p in files)
        for p in files:
            if total <= _CLIP_CACHE_MAX_BYTES:
                break
            total -= p.stat().st_size
            p.unlink(missing_ok=True)
    except OSError:
        pass


def _cached_browser_clip(source: str, cache_key: str) -> Optional[Path]:
    """Path to an H.264 MP4 (faststart) for `source`, transcoding once and caching.

    Returns None when ffmpeg is unavailable or the transcode fails."""
    encoder = _ffmpeg_video_encoder()
    ffmpeg = shutil.which("ffmpeg")
    if not encoder or not ffmpeg:
        return None
    digest = hashlib.sha1(cache_key.encode("utf-8")).hexdigest()
    target = _CLIP_CACHE_DIR / f"{digest}.mp4"
    with _CLIP_LOCKS_GUARD:
        lock = _CLIP_LOCKS.setdefault(digest, threading.Lock())
    with lock:  # concurrent requests for the same clip share one transcode
        if target.is_file() and target.stat().st_size > 0:
            try:
                os.utime(target)  # LRU-ish for pruning
            except OSError:
                pass
            return target
        _CLIP_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(f".{uuid.uuid4().hex}.part")
        try:
            proc = subprocess.run(
                _ffmpeg_transcode_command(ffmpeg, source, encoder, str(partial)),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=900,
            )
            if proc.returncode != 0 or not partial.is_file() or partial.stat().st_size == 0:
                print(f"[web] video conversion failed: ffmpeg exit {proc.returncode}", file=sys.stderr, flush=True)
                return None
            os.replace(partial, target)
        except Exception as exc:
            # The message would include the signed URL.
            print(f"[web] video conversion failed: {type(exc).__name__}", file=sys.stderr, flush=True)
            return None
        finally:
            partial.unlink(missing_ok=True)
    _prune_clip_cache()
    return target


def _delete_local(targets: list[Path], owner_dir: Path) -> int:
    """Delete the given files, only inside owner_dir. Returns how many."""
    deleted = 0
    owner_resolved = owner_dir.resolve()
    for target in dict.fromkeys(targets):
        try:
            resolved = target.resolve()
            if resolved.parent.name == "snapshots" and resolved.is_relative_to(owner_resolved):
                (owner_resolved / "clean" / resolved.name).unlink(missing_ok=True)  # its overlay-free copy
            if resolved.is_relative_to(owner_resolved) and resolved.is_file():
                resolved.unlink(missing_ok=True)
                deleted += 1
        except OSError as exc:
            print(f"[web] could not delete local media {target}: {exc}", file=sys.stderr, flush=True)
    return deleted


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class AppState:
    config: dict
    auth: UserStore
    limiter: LoginLimiter = field(default_factory=LoginLimiter)
    pipeline: Any = None
    _pipeline_lock: threading.Lock = field(default_factory=threading.Lock)
    session_lock: threading.Lock = field(default_factory=threading.Lock)
    cookie_secure: bool = False
    cookie_samesite: str = "lax"
    session_days: float = 7.0
    showcase_max_s: float = 300.0
    cors_origins: list[str] = field(default_factory=list)
    # One-click login buttons (local testing only; bypasses passwords).
    quick_login_enabled: bool = False
    # Supabase wiring (all optional; unset -> SQLite/local-file fallbacks).
    database_url: Optional[str] = None
    supabase_url: str = ""
    service_role_key: str = ""
    storage_bucket: str = "event-media"
    # Offline video analysis jobs (in-memory runtime state, mirrored to
    # Postgres analysis_jobs when a database URL is configured).
    analysis_pipeline: Any = None
    jobs: dict = field(default_factory=dict)
    jobs_lock: threading.Lock = field(default_factory=threading.Lock)
    job_queue: queue.Queue = field(default_factory=queue.Queue)
    _analysis_thread: Any = None
    analysis_max_bytes: int = 500_000_000
    analysis_max_duration_s: float = 600.0
    analysis_target_fps: float = 10.0
    analysis_max_queued: int = 10

    @property
    def owner_output_dir(self) -> Path:
        recording = self.config.get("recording", {}) or {}
        return Path(str(recording.get("output_dir", "events"))) / "owner"


def build_pipeline(config: dict) -> PipelineEngine:
    """Build the shared inference pipeline exactly as app.py does (no camera)."""
    inference_cfg = config.get("inference", {}) or {}
    device = resolve_device(inference_cfg.get("device", "auto"))
    configure_torch(device, benchmark=bool(inference_cfg.get("cudnn_benchmark", False)))
    if "quantize" in inference_cfg:
        quantize_cfg = inference_cfg.get("quantize")
    else:
        quantize_cfg = 16 if inference_cfg.get("half", True) else None
    kpt_conf = float(inference_cfg.get("kpt_conf", 0.5))
    print(f"[web] device={describe(device)} quantize={quantize_cfg}", flush=True)

    pose = _load_model(
        PoseEngine,
        weights=inference_cfg.get("model_pose", "models/yolo26n-pose.pt"),
        device=device,
        imgsz=int(inference_cfg.get("imgsz", 640)),
        conf=float(inference_cfg.get("conf", 0.25)),
        iou=float(inference_cfg.get("iou", 0.7)),
        tracker=(config.get("tracking", {}) or {}).get("tracker", "bytetrack.yaml"),
        kpt_conf=kpt_conf,
        quantize=quantize_cfg,
    )
    if inference_cfg.get("warmup", False):
        pose.warmup()
        print("[web] pose warmup done", flush=True)

    phone_engine = None
    try:
        phone_engine = _load_model(
            ObjectEngine,
            weights=inference_cfg.get("model_detect", "models/yolo26n.pt"),
            device=device,
            imgsz=int(inference_cfg.get("detect_imgsz", 960)),
            conf=float(inference_cfg.get("detect_conf", 0.10)),
            iou=float(inference_cfg.get("iou", 0.7)),
            # Resolve classes by name (like app.py); without it a custom model keeps the COCO id 67 filter.
            labels=tuple(inference_cfg.get("detect_labels") or ()) or None,
            quantize=quantize_cfg,
        )
        if inference_cfg.get("warmup", False):
            phone_engine.warmup()
        print("[web] phone detector ready", flush=True)
    except Exception as exc:
        print(f"[web] phone detector disabled: {exc}", file=sys.stderr, flush=True)

    face_engine = None
    try:
        face_engine = FaceEngine(
            model_path=inference_cfg.get("face_task", "models/face_landmarker.task")
        )
        print("[web] face landmarks ready", flush=True)
    except Exception as exc:
        print(f"[web] face landmarks disabled: {exc}", file=sys.stderr, flush=True)

    return PipelineEngine(
        pose,
        phone_engine,
        face_engine,
        detect_every_n=max(1, int(inference_cfg.get("detect_every_n", 2))),
        face_hz=float(inference_cfg.get("face_hz", 15)),
        max_face_tracks=int(inference_cfg.get("max_face_tracks", 2)),
        kpt_conf=float((config.get("thresholds", {}) or {}).get("kpt_conf", kpt_conf)),
    )


def get_pipeline(state: AppState) -> Any:
    with state._pipeline_lock:
        if state.pipeline is None:
            # Start the single inference worker (latest-wins queue=1) so the
            # web path drops stale frames under load instead of backlogging.
            state.pipeline = build_pipeline(state.config)
        # start() is a no-op while running and revives a worker that died on an error.
        return state.pipeline.start()


def make_frame_service(state: AppState, user: User, pipeline: Any) -> FrameService:
    inference_cfg = state.config.get("inference", {}) or {}
    thresholds = state.config.get("thresholds", {}) or {}
    recording_cfg = state.config.get("recording", {}) or {}
    event_writer = (
        PostgresEventWriter(
            state.database_url,
            username=user.username,
            storage_owner=state.owner_output_dir.name,
        )
        if state.database_url
        else None
    )
    storage_queue = (
        StorageUploadQueue(
            SupabaseStorageUploader(
                state.supabase_url, state.service_role_key, state.storage_bucket
            ),
            delete_after_upload=True,
        )
        if state.supabase_url and state.service_role_key
        else None
    )
    return FrameService(
        pipeline,
        thresholds=thresholds,
        kpt_conf=float(inference_cfg.get("kpt_conf", 0.5)),
        beh_kpt_conf=float(thresholds.get("kpt_conf", inference_cfg.get("kpt_conf", 0.5))),
        record_enabled=(user.role == "owner"),
        output_dir=str(state.owner_output_dir),
        events_cfg=state.config.get("events", {}) or {},
        recording_cfg=recording_cfg,
        alerts_cfg=state.config.get("alerts", {}) or {},
        track_cfg=state.config.get("tracking", {}) or {},
        save_snapshots=bool(recording_cfg.get("save_snapshots", True)),
        save_clips=bool(recording_cfg.get("save_clips", True)),
        event_db_writer=event_writer,
        storage_queue=storage_queue,
    )


def _public_job(job: dict, include_events: bool = True) -> dict:
    out = {k: v for k, v in job.items() if not str(k).startswith("_")}
    if not include_events:
        out.pop("events", None)
    return out


class LoginRequest(BaseModel):
    username: str
    password: str


class QuickLoginRequest(BaseModel):
    account: str  # "owner" | "showcase"


class FeedbackIn(BaseModel):
    verdict: Literal["correct", "wrong", "missed", "none"]  # none: take the answer back
    index: Optional[int] = Field(None, ge=0)  # which event (all but missed)
    time_s: Optional[float] = Field(None, ge=0, le=1e6, allow_inf_nan=False)  # missed
    note: str = Field("", max_length=300)


def _user_payload(user: User) -> dict:
    return {"username": user.username, "role": user.role}


def create_app(
    config: Optional[dict] = None,
    auth: Optional[UserStore] = None,
    service_factory: Optional[Callable[[User], Any]] = None,
    analysis_pipeline: Any = None,
) -> FastAPI:
    """Build the FastAPI app. `service_factory` injects a fake frame service
    for tests (skips real model loading)."""
    if config is None:
        config = load_config("config.yaml")
    web_cfg = config.get("web", {}) or {}
    database_url = os.environ.get("SUPABASE_DATABASE_URL", "").strip() or None
    if auth is None:
        auth = make_user_store(
            Path(str(web_cfg.get("data_dir", "data"))) / "auth.db",
            database_url,
        )

    cookie_samesite = os.environ.get("LCV_COOKIE_SAMESITE", "lax").strip().lower() or "lax"
    cookie_secure = _env_bool("LCV_COOKIE_SECURE", False) or cookie_samesite == "none"
    cors_origins = [
        origin.strip()
        for origin in os.environ.get("LCV_CORS_ORIGINS", "").split(",")
        if origin.strip()
    ] or [str(o) for o in (web_cfg.get("cors_origins") or [])]

    state = AppState(
        config=config,
        auth=auth,
        cookie_secure=cookie_secure,
        cookie_samesite=cookie_samesite,
        session_days=float(web_cfg.get("session_days", 7)),
        showcase_max_s=float(web_cfg.get("showcase_session_max_s", 300)),
        cors_origins=cors_origins,
        quick_login_enabled=_env_bool("LCV_ALLOW_QUICK_LOGIN", False),
        database_url=database_url,
        supabase_url=os.environ.get("SUPABASE_URL", "").strip().rstrip("/"),
        service_role_key=os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip(),
        storage_bucket=os.environ.get("SUPABASE_STORAGE_BUCKET", "event-media").strip()
        or "event-media",
        analysis_pipeline=analysis_pipeline,
        analysis_max_bytes=int(float(web_cfg.get("analysis_max_mb", 500)) * 1024 * 1024),
        analysis_max_duration_s=float(web_cfg.get("analysis_max_duration_s", 600)),
        analysis_target_fps=float(web_cfg.get("analysis_target_fps", 10)),
        analysis_max_queued=int(web_cfg.get("analysis_max_queued", 10)),
    )
    try:
        _restore_analysis_jobs(state)
    except Exception as exc:
        print(f"[analysis] could not restore jobs from database: {exc}", file=sys.stderr, flush=True)

    app = FastAPI(title="LiveComputerVision Web")
    app.state.lcv = state

    # FastAPI reads the whole multipart body before the handler runs, so refuse
    # strangers and oversized uploads from the headers alone. Added before CORS
    # so these responses still carry CORS headers.
    @app.middleware("http")
    async def guard_upload(request: Request, call_next):
        limits = {"/api/analysis": state.analysis_max_bytes, "/api/seats/detect": MAX_FRAME_BYTES}
        if request.method == "POST" and request.url.path in limits:
            token = request.cookies.get(COOKIE_NAME, "")
            if await asyncio.to_thread(auth.user_for_token, token) is None:
                return JSONResponse({"detail": "not logged in"}, status_code=401)
            length = request.headers.get("content-length", "")
            if not length.isdigit():
                return JSONResponse({"detail": "content length required"}, status_code=411)
            # 1 MB of slack for the multipart wrapping around the file.
            if int(length) > limits[request.url.path] + 1_000_000:
                return JSONResponse({"detail": "file too large"}, status_code=413)
        return await call_next(request)

    if cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    def current_user(request: Request) -> User:
        token = request.cookies.get(COOKIE_NAME, "")
        user = auth.user_for_token(token)
        if user is None:
            raise HTTPException(status_code=401, detail="not logged in")
        return user

    def set_session_cookie(response: JSONResponse, token: str) -> None:
        response.set_cookie(
            COOKIE_NAME,
            token,
            httponly=True,
            secure=state.cookie_secure,
            samesite=state.cookie_samesite,  # type: ignore[arg-type]
            max_age=int(state.session_days * 86400),
            path="/",
        )

    @app.get("/api/health")
    def health() -> dict:
        models_loaded = state.pipeline is not None or service_factory is not None
        return {
            "ok": True,
            "models_loaded": models_loaded,
            "session_active": state.session_lock.locked(),
            "quick_login_enabled": state.quick_login_enabled,
        }

    @app.post("/api/login")
    def login(payload: LoginRequest, request: Request) -> JSONResponse:
        client = request.client.host if request.client else "unknown"
        key = f"{client}:{payload.username.strip().lower()}"
        if not state.limiter.allowed(key):
            raise HTTPException(status_code=429, detail="too many failed attempts; try again later")
        user = auth.verify_login(payload.username.strip(), payload.password)
        if user is None:
            state.limiter.record_failure(key)
            raise HTTPException(status_code=401, detail="invalid username or password")
        state.limiter.record_success(key)
        token = auth.create_session(user.username, days=state.session_days)
        response = JSONResponse({"user": _user_payload(user)})
        set_session_cookie(response, token)
        return response

    @app.post("/api/quick-login")
    def quick_login(payload: QuickLoginRequest, request: Request) -> JSONResponse:
        """One-click local-test login buttons. Disabled unless the server was
        started with LCV_ALLOW_QUICK_LOGIN=true -- never enable this on an
        internet-exposed server (it bypasses passwords entirely)."""
        if not state.quick_login_enabled:
            raise HTTPException(status_code=403, detail="quick login is disabled on this server")
        account = payload.account.strip().lower()
        if account not in ("owner", "showcase"):
            raise HTTPException(status_code=400, detail="account must be 'owner' or 'showcase'")
        client = request.client.host if request.client else "unknown"
        key = f"quick:{client}:{account}"
        if not state.limiter.allowed(key):
            raise HTTPException(status_code=429, detail="too many attempts; try again later")
        user = auth.get_by_role(account)
        if user is None:
            state.limiter.record_failure(key)
            raise HTTPException(status_code=404, detail="that account is not available")
        state.limiter.record_success(key)
        token = auth.create_session(user.username, days=state.session_days)
        response = JSONResponse({"user": _user_payload(user)})
        set_session_cookie(response, token)
        return response

    @app.post("/api/logout")
    def logout(request: Request) -> JSONResponse:
        auth.delete_session(request.cookies.get(COOKIE_NAME, ""))
        response = JSONResponse({"ok": True})
        response.delete_cookie(
            COOKIE_NAME,
            path="/",
            secure=state.cookie_secure,
            samesite=state.cookie_samesite,  # type: ignore[arg-type]
        )
        return response

    @app.get("/api/me")
    def me(request: Request) -> dict:
        return {"user": _user_payload(current_user(request))}

    def _file_url(raw_path: str) -> Optional[str]:
        if not raw_path:
            return None
        try:
            rel = Path(raw_path).relative_to(state.owner_output_dir)
        except ValueError:
            return None
        return f"/api/files/{rel.as_posix()}"

    def _events_from_database(usr: User, limit: int) -> list[dict]:
        import psycopg

        with closing(psycopg.connect(state.database_url)) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT e.id, e.behavior, e.track_id, e.confidence, e.duration_s, e.bbox,
                           e.started_at, e.ended_at, e.snapshot_path, e.clip_path,
                           e.snapshot_storage_path, e.clip_storage_path, e.suspicious_score,
                           -- NULL (not an error) until the meta column exists
                           to_jsonb(e) -> 'meta'
                    FROM events e JOIN users u ON u.id = e.user_id
                    WHERE u.username = %s
                      AND COALESCE(e.source, 'live') <> 'upload'
                    ORDER BY e.started_at DESC
                    LIMIT %s
                    """,
                    (usr.username, int(limit)),
                )
                rows = cur.fetchall()
        events: list[dict] = []
        for r in rows:
            started = r[6]
            ended = r[7]
            events.append(
                {
                    "id": str(r[0]),
                    "timestamp": started.isoformat(timespec="seconds") if started else "",
                    "ended_at": ended.isoformat(timespec="seconds") if ended else None,
                    "track_id": int(r[2]),
                    "behavior": str(r[1]),
                    "confidence": float(r[3] or 0.0),
                    "duration_s": float(r[4] or 0.0),
                    "bbox": [int(v) for v in (r[5] or [])],
                    "snapshot_path": str(r[8] or ""),
                    "clip_path": str(r[9] or ""),
                    "snapshot_storage_path": str(r[10] or ""),
                    "clip_storage_path": str(r[11] or ""),
                    "snapshot_url": _file_url(str(r[8] or "")),
                    "clip_url": _file_url(str(r[9] or "")),
                    "suspicious_score": int(r[12] or 0),
                    "meta": dict(r[13] or {}),
                }
            )
        return events

    @app.get("/api/events")
    def list_events(request: Request, limit: int = Query(50, ge=1, le=500)) -> dict:
        user = current_user(request)
        if user.role != "owner":
            raise HTTPException(status_code=403, detail="events are owner-only")
        events = _live_events(user, limit)
        given = feedback.verdicts(state.owner_output_dir / "feedback", "live")
        for row in events:
            if row["id"] in given:
                row["feedback"] = given[row["id"]]
        return {"events": events}

    @app.post("/api/events/{event_id}/feedback")
    def event_feedback(event_id: str, body: FeedbackIn, request: Request) -> dict:
        user = current_user(request)
        if user.role != "owner":
            raise HTTPException(status_code=403, detail="feedback is owner-only")
        if body.verdict == "missed":
            raise HTTPException(status_code=422, detail="use /api/feedback/live for missed events")
        row = next((r for r in _live_events(user, 500) if r["id"] == event_id), None)
        if row is None:
            raise HTTPException(status_code=404, detail="event not found")
        if body.verdict == "none":
            feedback.clear(state.owner_output_dir / "feedback", "live", event_id, _now_iso())
            return {"frame": False}
        import cv2

        name = Path(str(row.get("snapshot_path") or "")).name
        clean = state.owner_output_dir / "clean" / name
        frame = cv2.imread(str(clean)) if name and clean.is_file() else None
        entry = {
            "index": event_id, "verdict": body.verdict, "behavior": row.get("behavior"),
            "track_id": row.get("track_id"), "at": _now_iso(),
        }
        return {"frame": feedback.save(state.owner_output_dir / "feedback", "live", entry, frame)}

    @app.post("/api/feedback/live")
    def live_missed(
        request: Request, file: UploadFile = File(...), note: str = Form(..., max_length=300)
    ) -> dict:
        """Something the live analysis missed, with the camera frame the browser took."""
        user = current_user(request)
        if user.role != "owner":
            raise HTTPException(status_code=403, detail="feedback is owner-only")
        try:
            data = file.file.read(MAX_FRAME_BYTES + 1)
        finally:
            file.file.close()
        if len(data) > MAX_FRAME_BYTES:
            raise HTTPException(status_code=413, detail="image too large")
        frame = decode_jpeg(data)
        if frame is None:
            raise HTTPException(status_code=422, detail="could not read the image")
        entry = {"verdict": "missed", "note": note, "at": _now_iso()}
        return {"frame": feedback.save(state.owner_output_dir / "feedback", "live", entry, frame)}

    def _live_events(user: User, limit: int) -> list[dict]:
        if state.database_url:
            try:
                return _events_from_database(user, limit)
            except Exception as exc:
                print(f"[web] events DB read failed, falling back to files: {exc}", file=sys.stderr, flush=True)
        jsonl_path = state.owner_output_dir / "events.jsonl"
        events: list[dict] = []
        if jsonl_path.exists():
            rows: list[dict] = []
            for line in jsonl_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
            for row in reversed(rows[-limit:]):
                row = dict(row)
                row["id"] = _event_row_id(row)
                row["snapshot_url"] = _file_url(str(row.get("snapshot_path", "")))
                row["clip_url"] = _file_url(str(row.get("clip_path", "")))
                events.append(row)
        return events

    @app.delete("/api/events")
    def clear_events(request: Request) -> dict:
        """Permanently delete the owner's logs everywhere: DB event rows,
        their Storage objects, the local snapshot/clip files they reference,
        and the local jsonl/csv (truncated, header rewritten). Irreversible."""
        user = current_user(request)
        if user.role != "owner":
            raise HTTPException(status_code=403, detail="events are owner-only")
        owner_dir = state.owner_output_dir
        storage_keys: list[str] = []
        local_targets: list[Path] = []

        def collect_local(raw_path) -> None:
            _collect_local_target(raw_path, owner_dir, local_targets)

        # Local log rows (covers pre-database history too) reference files.
        jsonl_path = owner_dir / "events.jsonl"
        if jsonl_path.is_file():
            for line in jsonl_path.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                except (json.JSONDecodeError, TypeError):
                    continue
                if isinstance(row, dict):
                    collect_local(row.get("snapshot_path", ""))
                    collect_local(row.get("clip_path", ""))

        if state.database_url:
            try:
                import psycopg

                with closing(psycopg.connect(state.database_url)) as conn:
                    with conn:
                        with conn.cursor() as cur:
                            cur.execute(
                                "SELECT snapshot_path, clip_path, "
                                "snapshot_storage_path, clip_storage_path "
                                "FROM events e JOIN users u ON u.id = e.user_id "
                                "WHERE u.username = %s "
                                "AND COALESCE(e.source, 'live') <> 'upload'",
                                (user.username,),
                            )
                            for snap_path, clip_path, snap_key, clip_key in cur.fetchall():
                                collect_local(snap_path)
                                collect_local(clip_path)
                                if snap_key:
                                    storage_keys.append(str(snap_key))
                                if clip_key:
                                    storage_keys.append(str(clip_key))
                            cur.execute(
                                "DELETE FROM events WHERE user_id = "
                                "(SELECT id FROM users WHERE username = %s) "
                                "AND COALESCE(source, 'live') <> 'upload'",
                                (user.username,),
                            )
            except Exception as exc:
                print(f"[web] events DB clear failed: {exc}", file=sys.stderr, flush=True)
                raise HTTPException(status_code=502, detail="database clear failed; log kept")

        owner_dir.mkdir(parents=True, exist_ok=True)
        with LOG_FILE_LOCK:
            if state.database_url:
                # Database-primary mode: local log files should not exist; remove
                # any legacy copies instead of recreating empty ones.
                (owner_dir / "events.jsonl").unlink(missing_ok=True)
                (owner_dir / "events.csv").unlink(missing_ok=True)
            else:
                (owner_dir / "events.jsonl").write_text("", encoding="utf-8")
                with open(owner_dir / "events.csv", "w", newline="", encoding="utf-8") as handle:
                    csv.DictWriter(handle, fieldnames=CSV_FIELDS).writeheader()

        deleted_files = _delete_local(local_targets, owner_dir)

        if storage_keys and state.supabase_url and state.service_role_key:
            SupabaseStorageUploader(
                state.supabase_url, state.service_role_key, state.storage_bucket
            ).delete_objects(storage_keys)
        return {
            "ok": True,
            "deleted_local_files": deleted_files,
            "deleted_storage_objects": len(storage_keys),
        }

    @app.delete("/api/events/{event_id}")
    def delete_event(event_id: str, request: Request) -> dict:
        """Permanently delete ONE owner event: its DB row (or local log line),
        Storage objects, and local snapshot/clip files."""
        user = current_user(request)
        if user.role != "owner":
            raise HTTPException(status_code=403, detail="events are owner-only")
        owner_dir = state.owner_output_dir
        storage_keys: list[str] = []
        local_targets: list[Path] = []

        def collect_local(raw_path) -> None:
            _collect_local_target(raw_path, owner_dir, local_targets)

        def remove_local_entries(snap_path: str, clip_path: str, track_id, behavior: str) -> None:
            jsonl_path = owner_dir / "events.jsonl"
            if jsonl_path.is_file():
                kept: list[str] = []
                removed = False
                for line in jsonl_path.read_text(encoding="utf-8").splitlines():
                    if not removed and line.strip():
                        try:
                            parsed = json.loads(line)
                        except json.JSONDecodeError:
                            parsed = None
                        if (
                            isinstance(parsed, dict)
                            and str(parsed.get("snapshot_path", "")) == snap_path
                            and str(parsed.get("clip_path", "")) == clip_path
                            and str(parsed.get("track_id", "")) == str(track_id)
                            and str(parsed.get("behavior", "")) == behavior
                        ):
                            removed = True
                            continue
                    kept.append(line)
                if removed:
                    jsonl_path.write_text(
                        ("\n".join(kept) + "\n") if kept else "", encoding="utf-8"
                    )
            csv_path = owner_dir / "events.csv"
            if csv_path.is_file():
                columns: list[str] = []
                try:
                    with open(csv_path, newline="", encoding="utf-8") as handle:
                        reader = csv.DictReader(handle)
                        csv_rows = list(reader)
                        columns = list(reader.fieldnames or [])
                except Exception:
                    csv_rows = []
                for idx, csv_row in enumerate(csv_rows):
                    if (
                        str(csv_row.get("snapshot_path", "") or "") == snap_path
                        and str(csv_row.get("clip_path", "") or "") == clip_path
                        and str(csv_row.get("track_id", "")) == str(track_id)
                        and str(csv_row.get("behavior", "") or "") == behavior
                    ):
                        del csv_rows[idx]
                        try:
                            with open(csv_path, "w", newline="", encoding="utf-8") as handle:
                                # Keep this file's own columns (older logs differ).
                                writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
                                writer.writeheader()
                                writer.writerows(csv_rows)
                        except Exception as exc:
                            print(f"[web] csv rewrite after delete failed: {exc}", file=sys.stderr, flush=True)
                        break

        deleted = False
        if state.database_url:
            try:
                uuid.UUID(event_id)
                is_uuid = True
            except ValueError:
                is_uuid = False
            if is_uuid:
                db_row = None
                try:
                    import psycopg

                    with closing(psycopg.connect(state.database_url)) as conn:
                        with conn:
                            with conn.cursor() as cur:
                                cur.execute(
                                    "SELECT e.track_id, e.behavior, e.snapshot_path, e.clip_path, "
                                    "e.snapshot_storage_path, e.clip_storage_path "
                                    "FROM events e JOIN users u ON u.id = e.user_id "
                                    "WHERE e.id = %s AND u.username = %s "
                                    "AND COALESCE(e.source, 'live') <> 'upload'",
                                    (event_id, user.username),
                                )
                                db_row = cur.fetchone()
                                if db_row is not None:
                                    cur.execute(
                                        "DELETE FROM events WHERE id = %s AND user_id = "
                                        "(SELECT id FROM users WHERE username = %s) "
                                        "AND COALESCE(source, 'live') <> 'upload'",
                                        (event_id, user.username),
                                    )
                except Exception as exc:
                    print(f"[web] events DB delete failed: {exc}", file=sys.stderr, flush=True)
                    raise HTTPException(status_code=502, detail="database delete failed; log kept")
                if db_row is not None:
                    track_id, behavior, snap_path, clip_path, snap_key, clip_key = db_row
                    collect_local(snap_path)
                    collect_local(clip_path)
                    if snap_key:
                        storage_keys.append(str(snap_key))
                    if clip_key:
                        storage_keys.append(str(clip_key))
                    with LOG_FILE_LOCK:
                        remove_local_entries(str(snap_path or ""), str(clip_path or ""), track_id, str(behavior or ""))
                    deleted = True

        if not deleted:
            jsonl_path = owner_dir / "events.jsonl"
            matched = None
            if jsonl_path.is_file():
                for line in jsonl_path.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    try:
                        parsed = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(parsed, dict) and _event_row_id(parsed) == event_id:
                        matched = parsed
                        break
            if matched is None:
                raise HTTPException(status_code=404, detail="event not found")
            snap_path = str(matched.get("snapshot_path", "") or "")
            clip_path = str(matched.get("clip_path", "") or "")
            collect_local(snap_path)
            collect_local(clip_path)
            if state.supabase_url and state.service_role_key:
                for raw in (snap_path, clip_path):
                    if raw:
                        storage_keys.append(
                            storage_key_for_local_path(raw, owner_dir.name or "owner")
                        )
            with LOG_FILE_LOCK:
                remove_local_entries(
                    snap_path, clip_path, matched.get("track_id", 0), str(matched.get("behavior", ""))
                )
            deleted = True

        # Simultaneous alerts share snapshots/clips: keep whatever another row
        # still points to.
        kept_paths: list[str] = []
        kept_keys: set[str] = set()
        jsonl_path = owner_dir / "events.jsonl"
        if jsonl_path.is_file():
            for line in jsonl_path.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict):
                    kept_paths += [row.get("snapshot_path", ""), row.get("clip_path", "")]
        if state.database_url:
            try:
                import psycopg

                with closing(psycopg.connect(state.database_url)) as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT snapshot_path, clip_path, "
                            "snapshot_storage_path, clip_storage_path "
                            "FROM events e JOIN users u ON u.id = e.user_id "
                            "WHERE u.username = %s "
                            "AND COALESCE(e.source, 'live') <> 'upload'",
                            (user.username,),
                        )
                        for snap, clip, snap_key, clip_key in cur.fetchall():
                            kept_paths += [snap, clip]
                            kept_keys.update(str(k) for k in (snap_key, clip_key) if k)
            except Exception as exc:
                # Cannot tell what is shared: an orphan file beats a lost one.
                print(f"[web] shared-media check failed, keeping files: {exc}", file=sys.stderr, flush=True)
                local_targets.clear()
                storage_keys.clear()
        kept_targets: list[Path] = []
        for raw in kept_paths:
            if raw:
                _collect_local_target(raw, owner_dir, kept_targets)
                kept_keys.add(storage_key_for_local_path(str(raw), owner_dir.name or "owner"))
        local_targets = [t for t in local_targets if t not in kept_targets]
        storage_keys = [k for k in storage_keys if k not in kept_keys]

        deleted_files = _delete_local(local_targets, owner_dir)
        if storage_keys and state.supabase_url and state.service_role_key:
            SupabaseStorageUploader(
                state.supabase_url, state.service_role_key, state.storage_bucket
            ).delete_objects(storage_keys)
        return {"ok": True, "id": event_id, "deleted_local_files": deleted_files}

    # Plain `def`: FastAPI runs it in a worker thread, so the file write, video
    # probe and database insert do not stall the live stream's event loop.
    @app.post("/api/analysis")
    def upload_analysis(
        request: Request,
        file: UploadFile = File(...),
        seats: str = Form("", max_length=MAX_CONTROL_BYTES),
    ) -> JSONResponse:
        """Upload a video for offline behavior analysis (results only: the
        temporary file is deleted after processing, nothing is kept)."""
        user = current_user(request)
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in (".mp4", ".webm", ".mov", ".mkv", ".avi"):
            raise HTTPException(status_code=415, detail="unsupported video type")
        try:
            seat_list = parse_seats(json.loads(seats)) if seats else []
        except ValueError as exc:  # includes bad JSON
            raise HTTPException(status_code=422, detail=f"invalid seats: {exc}") from None
        if state.analysis_max_queued > 0 and state.job_queue.qsize() >= state.analysis_max_queued:
            raise HTTPException(status_code=429, detail="analysis queue is full; try again later")
        # Analysis blocks the live stream's inference worker, so the public
        # account may hold only one job at a time.
        if user.role != "owner":
            with state.jobs_lock:
                busy = any(
                    j["username"] == user.username and j["status"] in ("queued", "processing")
                    for j in state.jobs.values()
                )
            if busy:
                raise HTTPException(status_code=429, detail="one analysis at a time for this account")
        job_id = str(uuid.uuid4())
        temp_dir = Path(tempfile.gettempdir()) / "lcv-analysis"
        temp_dir.mkdir(parents=True, exist_ok=True)
        temp_path = temp_dir / f"{job_id}{suffix}"
        size = 0
        try:
            with temp_path.open("wb") as out:
                while True:
                    chunk = file.file.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > state.analysis_max_bytes:
                        raise HTTPException(status_code=413, detail="file too large")
                    out.write(chunk)
        except BaseException:
            temp_path.unlink(missing_ok=True)
            raise
        finally:
            file.file.close()

        # Probe duration/codec before queueing.
        import cv2

        capture = cv2.VideoCapture(str(temp_path))
        try:
            if not capture.isOpened():
                temp_path.unlink(missing_ok=True)
                raise HTTPException(status_code=422, detail="could not decode video file")
            fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
            frame_count = float(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
            if fps > 0 and frame_count > 0 and frame_count / fps > state.analysis_max_duration_s:
                temp_path.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="video too long")
        finally:
            capture.release()

        job = {
            "id": job_id,
            "username": user.username,
            "filename": Path(file.filename or "video").name,
            "status": "queued",
            "progress": 0,
            "error": "",
            "summary": None,
            "events": [],
            "created_at": _now_iso(),
            "started_at": None,
            "finished_at": None,
            "_temp_path": str(temp_path),
            "seats": seat_list,
            "_keep_source": user.role == "owner",
        }
        with state.jobs_lock:
            state.jobs[job_id] = job
        try:
            _db_create_job(state, job)
        except Exception as exc:
            print(f"[analysis] job DB record failed (memory only): {exc}", file=sys.stderr, flush=True)
        _ensure_analysis_worker(state, lambda: get_pipeline(state))
        state.job_queue.put(job_id)
        return JSONResponse(_public_job(job), status_code=202)

    @app.post("/api/seats/detect")
    def detect_seats(request: Request, file: UploadFile = File(...)) -> dict:
        """Find seat boxes (people + empty chairs) in one JPEG frame. Nothing is stored."""
        current_user(request)
        try:
            data = file.file.read(MAX_FRAME_BYTES + 1)
        finally:
            file.file.close()
        if len(data) > MAX_FRAME_BYTES:
            raise HTTPException(status_code=413, detail="image too large")
        frame = decode_jpeg(data)
        if frame is None:
            raise HTTPException(status_code=422, detail="could not read the image")
        try:
            pipeline = state.analysis_pipeline or get_pipeline(state)
            found = pipeline.detect_seats(frame)
        except RuntimeError as exc:
            raise HTTPException(
                status_code=503,
                detail=f"Seat detection is unavailable ({exc}). Draw the seats by hand.",
            ) from None
        return {"rects": seat_rects(found, int(frame.shape[1]), int(frame.shape[0]))}

    @app.get("/api/analysis")
    def list_analysis_jobs(request: Request) -> dict:
        user = current_user(request)
        with state.jobs_lock:
            mine = [j for j in state.jobs.values() if j["username"] == user.username]
        mine.sort(key=lambda j: j.get("created_at") or "", reverse=True)
        jobs = [_public_job(j, include_events=False) for j in mine]
        if user.role == "owner":
            given = feedback.verdicts_by_job(state.owner_output_dir / "feedback")
            for job, out in zip(mine, jobs):
                if out["status"] == "done":  # detections still without a correct/wrong answer
                    total = len(job.get("events") or [])
                    out["detections"] = total
                    out["unchecked"] = total - len(given.get(out["id"], {}))
        return {"jobs": jobs}

    @app.get("/api/analysis/{job_id}")
    def get_analysis_job(job_id: str, request: Request) -> dict:
        user = current_user(request)
        with state.jobs_lock:
            job = state.jobs.get(job_id)
            snapshot = dict(job) if job is not None else None
            if snapshot is not None:
                snapshot["events"] = list(job.get("events") or [])
        if snapshot is None or snapshot["username"] != user.username:
            raise HTTPException(status_code=404, detail="job not found")
        out = _public_job(snapshot, include_events=True)
        if user.role == "owner":  # its presence shows the feedback buttons
            out["feedback"] = feedback.verdicts(state.owner_output_dir / "feedback", job_id)
        return out

    @app.post("/api/analysis/{job_id}/feedback")
    def analysis_feedback(job_id: str, body: FeedbackIn, request: Request) -> dict:
        user = current_user(request)
        # Answers become training data, so the public account cannot write them.
        if user.role != "owner":
            raise HTTPException(status_code=403, detail="feedback is owner-only")
        with state.jobs_lock:
            job = state.jobs.get(job_id)
            if job is None or job["username"] != user.username:
                raise HTTPException(status_code=404, detail="job not found")
            if job["status"] != "done":
                raise HTTPException(status_code=409, detail="the analysis is not finished")
            events = list(job.get("events") or [])
        entry = {"verdict": body.verdict, "note": body.note, "filename": job["filename"], "at": _now_iso()}
        if body.verdict == "missed":
            if body.time_s is None:
                raise HTTPException(status_code=422, detail="time_s is required")
            entry["video_s"] = body.time_s
        else:
            if body.index is None or body.index >= len(events):
                raise HTTPException(status_code=422, detail="no such event")
            if body.verdict == "none":
                feedback.clear(state.owner_output_dir / "feedback", job_id, body.index, _now_iso())
                return {"frame": False}
            event = events[body.index]
            entry.update(
                index=body.index,
                behavior=event["behavior"],
                track_id=event["track_id"],
                video_s=(event.get("meta") or {}).get("video_s"),
            )
        return {"frame": feedback.save(state.owner_output_dir / "feedback", job_id, entry)}

    @app.post("/api/analysis/{job_id}/cancel")
    def cancel_analysis_job(job_id: str, request: Request) -> dict:
        user = current_user(request)
        with state.jobs_lock:
            job = state.jobs.get(job_id)
            if job is None or job["username"] != user.username:
                raise HTTPException(status_code=404, detail="job not found")
            if job["status"] not in ("queued", "processing"):
                raise HTTPException(status_code=409, detail="job already finished")
            job["_cancel_requested"] = True
            return _public_job(job, include_events=False)

    @app.delete("/api/analysis/{job_id}")
    def delete_analysis_job(job_id: str, request: Request) -> dict:
        """Permanently delete one finished analysis: its event rows, the job
        row, and the stored videos. A running job must be cancelled first."""
        user = current_user(request)
        with state.jobs_lock:
            job = state.jobs.get(job_id)
            if job is None or job["username"] != user.username:
                raise HTTPException(status_code=404, detail="job not found")
            if job["status"] in ("queued", "processing"):
                raise HTTPException(status_code=409, detail="cancel the analysis before deleting it")
            storage_keys = [k for k in (job.get("output_storage_path"), job.get("storage_path")) if k]
        if state.database_url:
            try:
                _db_delete_job_events(state, job_id, user.username)
                _db_delete_job(state, job_id, user.username)
            except Exception as exc:
                # Keep the job listed so the user can retry; nothing half-deleted is hidden.
                print(f"[analysis] delete failed for {job_id}: {exc}", file=sys.stderr, flush=True)
                raise HTTPException(status_code=502, detail="could not delete from the database") from None
        if storage_keys and state.supabase_url and state.service_role_key:
            try:
                SupabaseStorageUploader(
                    state.supabase_url, state.service_role_key, state.storage_bucket
                ).delete_objects(storage_keys)
            except Exception as exc:
                print(f"[analysis] storage cleanup failed for {job_id}: {exc}", file=sys.stderr, flush=True)
        # Saved feedback frames stay: they are the training data.
        feedback.delete_source(state.owner_output_dir / "feedback", job_id)
        with state.jobs_lock:
            state.jobs.pop(job_id, None)
        return {"ok": True, "id": job_id}

    @app.get("/api/analysis/{job_id}/video")
    def analysis_video(job_id: str, request: Request):
        user = current_user(request)
        with state.jobs_lock:
            job = state.jobs.get(job_id)
            storage_path = job.get("output_storage_path", "") if job else ""
            username = job["username"] if job else None
        if job is None or username != user.username:
            raise HTTPException(status_code=404, detail="job not found")
        if not storage_path or not (state.supabase_url and state.service_role_key):
            raise HTTPException(
                status_code=404, detail="annotated output video is not available for this job"
            )
        signed = SupabaseStorageUploader(
            state.supabase_url, state.service_role_key, state.storage_bucket
        ).signed_url(storage_path)
        if not signed:
            raise HTTPException(status_code=404, detail="video object not found in storage")
        if request.query_params.get("stream") == "1":
            key = f"storage:{storage_path}"
            if _video_codec(signed, key) not in _BROWSER_CODECS:
                cached = _cached_browser_clip(signed, key)
                if cached is not None:
                    return FileResponse(cached, media_type="video/mp4", filename=Path(storage_path).name,
                                        content_disposition_type="inline")
        return RedirectResponse(signed, status_code=307)

    @app.get("/api/files/{file_path:path}")
    def serve_file(file_path: str, request: Request):
        user = current_user(request)
        if user.role != "owner":
            raise HTTPException(status_code=403, detail="files are owner-only")
        owner_dir = state.owner_output_dir.resolve()
        target = (owner_dir / file_path).resolve()
        if not target.is_relative_to(owner_dir):
            raise HTTPException(status_code=404, detail="file not found")

        want_stream = (
            target.suffix.lower() == ".mp4" and request.query_params.get("stream") == "1"
        )

        if target.is_file():
            # Browser playback (?stream=1): H.264 clips (new recordings) are
            # served as-is; older mp4v clips are transcoded once and cached.
            # Both go out as plain files, so the browser gets Range support.
            if want_stream:
                stat = target.stat()
                key = f"local:{target}:{stat.st_mtime_ns}:{stat.st_size}"
                if _video_codec(str(target), key) not in _BROWSER_CODECS:
                    cached = _cached_browser_clip(str(target), key)
                    if cached is not None:
                        return FileResponse(cached, media_type="video/mp4", filename=target.name,
                                            content_disposition_type="inline")
            return FileResponse(target)

        # Storage-only mode: the local staging file was deleted after upload,
        # so serve the cloud copy (signed redirect, or a cached transcode of
        # it when streaming was requested and the codec isn't browser-safe).
        if state.supabase_url and state.service_role_key:
            storage_key = f"{state.owner_output_dir.name}/{Path(file_path).as_posix()}"
            signed = SupabaseStorageUploader(
                state.supabase_url, state.service_role_key, state.storage_bucket
            ).signed_url(storage_key)
            if signed:
                if want_stream:
                    key = f"storage:{storage_key}"
                    if _video_codec(signed, key) not in _BROWSER_CODECS:
                        cached = _cached_browser_clip(signed, key)
                        if cached is not None:
                            return FileResponse(cached, media_type="video/mp4", filename=target.name,
                                                content_disposition_type="inline")
                return RedirectResponse(signed, status_code=307)
        raise HTTPException(status_code=404, detail="file not found")

    @app.websocket("/ws/stream")
    async def stream(websocket: WebSocket) -> None:
        # CORS does not cover WebSockets: with SameSite=None cookies any site
        # could open this as the owner. Browsers always send Origin; allow our
        # own host or a configured frontend origin.
        origin = websocket.headers.get("origin")
        if (
            origin
            and origin not in state.cors_origins
            and urlparse(origin).netloc != websocket.headers.get("host")
        ):
            await websocket.close(code=4403)
            return
        token = websocket.cookies.get(COOKIE_NAME, "")
        user = auth.user_for_token(token)
        if user is None:
            await websocket.close(code=4401)
            return
        if not state.session_lock.acquire(blocking=False):
            await websocket.accept()
            await websocket.send_json({"type": "error", "error": "session_busy"})
            await websocket.close(code=1013)
            return

        service = None
        try:
            await websocket.accept()
            if service_factory is not None:
                service = service_factory(user)
            else:
                await websocket.send_json({"type": "status", "status": "loading_models"})
                pipeline = await asyncio.to_thread(get_pipeline, state)
                service = make_frame_service(state, user, pipeline)
            await websocket.send_json(
                {"type": "status", "status": "ready", "record_enabled": service.record_enabled}
            )

            # Latest-wins streaming: a receiver task only decodes + submits
            # frames to the pipeline worker (queue=1, stale queued frames are
            # overwritten), while this loop polls for completed results and
            # sends them. If inference is slower than the frame rate, frames
            # are dropped -- never queued into an ever-growing backlog, which
            # is what made the analysis drift further and further behind.
            started_at = time.monotonic()
            expired = False

            async def receive_loop() -> None:
                nonlocal expired
                while True:
                    try:
                        message = await asyncio.wait_for(websocket.receive(), timeout=15.0)
                    except asyncio.TimeoutError:
                        # No frames for a while (tab lost / stale socket): free the session.
                        break
                    if message.get("type") == "websocket.disconnect":
                        break
                    if message.get("text"):
                        _apply_control_message(service, message["text"])
                        continue
                    data = message.get("bytes")
                    if not data or len(data) > MAX_FRAME_BYTES:
                        continue
                    if (
                        user.role != "owner"
                        and state.showcase_max_s > 0
                        and time.monotonic() - started_at > state.showcase_max_s
                    ):
                        expired = True
                        break
                    frame = await asyncio.to_thread(decode_jpeg, data)
                    if frame is None:
                        continue
                    service.submit(frame)

            receiver = asyncio.create_task(receive_loop())
            last_seq = -1
            try:
                while not receiver.done():
                    if getattr(getattr(service, "pipeline", None), "error", None) is not None:
                        # The worker died: without this the view just freezes.
                        # The next session restarts it (get_pipeline).
                        await websocket.send_json({"type": "error", "error": "inference_failed"})
                        break
                    result = service.poll_result(last_seq)
                    if result is not None:
                        last_seq = int(result.seq)
                        payload = await asyncio.to_thread(service.apply_result, result)
                        await websocket.send_json(payload)
                    else:
                        await asyncio.sleep(0.02)
            finally:
                receiver.cancel()
                try:
                    await receiver
                except asyncio.CancelledError:
                    pass
            if expired:
                await websocket.send_json({"type": "error", "error": "session_expired"})
        except WebSocketDisconnect:
            pass
        finally:
            if service is not None:
                try:
                    await asyncio.to_thread(service.close)
                except Exception:
                    pass
            state.session_lock.release()

    # Serve the built frontend from the same origin when present (production
    # on the home PC / behind the tunnel). Mounted last so /api wins.
    dist_dir = Path(__file__).resolve().parent.parent / "frontend" / "dist"
    if (dist_dir / "index.html").exists():
        app.mount("/", StaticFiles(directory=dist_dir, html=True), name="frontend")
    else:

        @app.get("/")
        def root_hint() -> dict:
            return {
                "service": "LiveComputerVision API",
                "frontend": (
                    "not served here yet -- run 'npm run dev' in frontend/ and open "
                    "http://localhost:5173, or 'npm run build' in frontend/ for single-origin serving"
                ),
            }

    return app


_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
_DEV_OWNER_PASSWORD = "owner-dev-password-change-me"
_DEV_SHOWCASE_PASSWORD = "showcase-dev-password"


def _default_password_account(auth: UserStore, host: str) -> str:
    """Name of an account still on a published password while serving beyond
    this machine, else "". Checks the stored hash, not just the env vars."""
    if host in _LOOPBACK_HOSTS:
        return ""
    for env, fallback, password in (
        ("LCV_OWNER_USERNAME", "owner", _DEV_OWNER_PASSWORD),
        ("LCV_SHOWCASE_USERNAME", "showcase", _DEV_SHOWCASE_PASSWORD),
    ):
        name = os.environ.get(env, fallback).strip() or fallback
        if auth.verify_login(name, password) is not None:
            return name
    return ""


def _seed_users(auth: UserStore) -> None:
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except Exception:
        pass
    owner_name = os.environ.get("LCV_OWNER_USERNAME", "owner").strip() or "owner"
    owner_pw = os.environ.get("LCV_OWNER_PASSWORD", "")
    if not owner_pw:
        owner_pw = _DEV_OWNER_PASSWORD
        print(
            "[web] WARNING: LCV_OWNER_PASSWORD not set; using a dev default password. "
            "Set real passwords in .env before exposing the server.",
            file=sys.stderr,
            flush=True,
        )
    showcase_name = os.environ.get("LCV_SHOWCASE_USERNAME", "showcase").strip() or "showcase"
    showcase_pw = os.environ.get("LCV_SHOWCASE_PASSWORD", "")
    if not showcase_pw:
        showcase_pw = _DEV_SHOWCASE_PASSWORD
        print(
            "[web] WARNING: LCV_SHOWCASE_PASSWORD not set; using a dev default password.",
            file=sys.stderr,
            flush=True,
        )
    if auth.ensure_user(owner_name, owner_pw, "owner"):
        print(f"[web] seeded owner account '{owner_name}'", flush=True)
    if auth.ensure_user(showcase_name, showcase_pw, "showcase"):
        print(f"[web] seeded showcase account '{showcase_name}'", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LiveComputerVision web server")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    import uvicorn

    try:
        from dotenv import load_dotenv

        load_dotenv()
    except Exception:
        pass
    config = load_config(args.config)
    web_cfg = config.get("web", {}) or {}
    database_url = os.environ.get("SUPABASE_DATABASE_URL", "").strip() or None
    sqlite_path = Path(str(web_cfg.get("data_dir", "data"))) / "auth.db"
    auth = make_user_store(sqlite_path, database_url)
    try:
        _seed_users(auth)
    except Exception as exc:
        if not database_url:
            raise
        # Unreachable database (e.g. the IPv6-only direct host on an IPv4
        # network) must not kill the local server: fall back to SQLite and
        # local files for this run, with a loud warning.
        print(
            f"[web] WARNING: Supabase database unreachable ({exc}); "
            "falling back to SQLite auth + local event files for this run. "
            "Check SUPABASE_DATABASE_URL (use the Session pooler URI).",
            file=sys.stderr,
            flush=True,
        )
        os.environ["SUPABASE_DATABASE_URL"] = ""
        auth = make_user_store(sqlite_path, None)
        _seed_users(auth)
    exposed = _default_password_account(auth, args.host)
    if exposed:
        print(
            f"[web] ERROR: account '{exposed}' still has the default password; refusing to "
            f"listen on {args.host}. Change it, or use --host 127.0.0.1.",
            file=sys.stderr,
            flush=True,
        )
        return 1
    app = create_app(config, auth)
    # Loading takes about a minute. Done on the first Start it holds the single
    # live slot, so a retry or page refresh gets "session busy".
    threading.Thread(target=get_pipeline, args=(app.state.lcv,), daemon=True).start()
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
