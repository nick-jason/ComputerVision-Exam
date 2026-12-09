"""Hosted web version -- FastAPI server (see the saved website plan).

Run (in the venv, after `pip install -r requirements-web.txt`):

    python server.py                      # http://127.0.0.1:8000
    python server.py --host 0.0.0.0 --port 8000

Two seeded accounts only (`owner` / `showcase`, passwords from .env -- see
.env.example). The browser sends JPEG frames over an authenticated
WebSocket; this server runs the existing pipeline/behaviors and returns
JSON per frame. The owner account records events/clips under
``events/owner/``; showcase is live-only.

If ``web/dist`` exists (after `npm run build` in web/), it is served from
the same origin; otherwise use the Vite dev server (`npm run dev` in web/),
which proxies /api and /ws to this server.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import _load_model, load_config
from src.device import configure_torch, describe, resolve_device
from src.logger import CSV_FIELDS
from src.models import FaceEngine, ObjectEngine, PoseEngine
from src.pipeline import PipelineEngine
from src.web.auth import LoginLimiter, User, UserStore
from src.web.service import FrameService, decode_jpeg

COOKIE_NAME = "lcv_session"
MAX_FRAME_BYTES = 2_000_000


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

    @property
    def web_cfg(self) -> dict:
        return self.config.get("web", {}) or {}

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
            state.pipeline = build_pipeline(state.config).start()
        return state.pipeline


def make_frame_service(state: AppState, user: User, pipeline: Any) -> FrameService:
    inference_cfg = state.config.get("inference", {}) or {}
    thresholds = state.config.get("thresholds", {}) or {}
    recording_cfg = state.config.get("recording", {}) or {}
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
    )


class LoginRequest(BaseModel):
    username: str
    password: str


class QuickLoginRequest(BaseModel):
    account: str  # "owner" | "showcase"


def _user_payload(user: User) -> dict:
    return {"username": user.username, "role": user.role}


def create_app(
    config: Optional[dict] = None,
    auth: Optional[UserStore] = None,
    service_factory: Optional[Callable[[User], Any]] = None,
) -> FastAPI:
    """Build the FastAPI app. `service_factory` injects a fake frame service
    for tests (skips real model loading)."""
    if config is None:
        config = load_config("config.yaml")
    web_cfg = config.get("web", {}) or {}
    if auth is None:
        auth = UserStore(Path(str(web_cfg.get("data_dir", "data"))) / "auth.db")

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
    )

    app = FastAPI(title="LiveComputerVision Web")
    app.state.lcv = state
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

    @app.get("/api/events")
    def list_events(request: Request, limit: int = Query(50, ge=1, le=500)) -> dict:
        user = current_user(request)
        if user.role != "owner":
            raise HTTPException(status_code=403, detail="events are owner-only")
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
                row["snapshot_url"] = _file_url(str(row.get("snapshot_path", "")))
                row["clip_url"] = _file_url(str(row.get("clip_path", "")))
                events.append(row)
        return {"events": events}

    @app.delete("/api/events")
    def clear_events(request: Request) -> dict:
        """Truncate the owner's saved event log (jsonl cleared, csv header
        rewritten). Snapshot/clip files on disk are kept."""
        user = current_user(request)
        if user.role != "owner":
            raise HTTPException(status_code=403, detail="events are owner-only")
        owner_dir = state.owner_output_dir
        owner_dir.mkdir(parents=True, exist_ok=True)
        (owner_dir / "events.jsonl").write_text("", encoding="utf-8")
        with open(owner_dir / "events.csv", "w", newline="", encoding="utf-8") as handle:
            csv.DictWriter(handle, fieldnames=CSV_FIELDS).writeheader()
        return {"ok": True}

    @app.get("/api/files/{file_path:path}")
    def serve_file(file_path: str, request: Request) -> FileResponse:
        user = current_user(request)
        if user.role != "owner":
            raise HTTPException(status_code=403, detail="files are owner-only")
        owner_dir = state.owner_output_dir.resolve()
        target = (owner_dir / file_path).resolve()
        if not target.is_relative_to(owner_dir) or not target.is_file():
            raise HTTPException(status_code=404, detail="file not found")
        return FileResponse(target)

    @app.websocket("/ws/stream")
    async def stream(websocket: WebSocket) -> None:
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
                seq = 0
                while True:
                    message = await websocket.receive()
                    if message.get("type") == "websocket.disconnect":
                        break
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
                    seq += 1
                    service.submit(frame, seq)

            receiver = asyncio.create_task(receive_loop())
            last_seq = -1
            try:
                while not receiver.done():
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
    dist_dir = Path("web/dist")
    if (dist_dir / "index.html").exists():
        app.mount("/", StaticFiles(directory=dist_dir, html=True), name="frontend")
    else:

        @app.get("/")
        def root_hint() -> dict:
            return {
                "service": "LiveComputerVision API",
                "frontend": (
                    "not served here yet -- run 'npm run dev' in web/ and open "
                    "http://localhost:5173, or 'npm run build' in web/ for single-origin serving"
                ),
            }

    return app


def _seed_users(auth: UserStore) -> None:
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except Exception:
        pass
    owner_name = os.environ.get("LCV_OWNER_USERNAME", "owner").strip() or "owner"
    owner_pw = os.environ.get("LCV_OWNER_PASSWORD", "")
    if not owner_pw:
        owner_pw = "owner-dev-password-change-me"
        print(
            "[web] WARNING: LCV_OWNER_PASSWORD not set; using a dev default password. "
            "Set real passwords in .env before exposing the server.",
            file=sys.stderr,
            flush=True,
        )
    showcase_name = os.environ.get("LCV_SHOWCASE_USERNAME", "showcase").strip() or "showcase"
    showcase_pw = os.environ.get("LCV_SHOWCASE_PASSWORD", "")
    if not showcase_pw:
        showcase_pw = "showcase-dev-password"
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

    config = load_config(args.config)
    web_cfg = config.get("web", {}) or {}
    auth = UserStore(Path(str(web_cfg.get("data_dir", "data"))) / "auth.db")
    _seed_users(auth)
    uvicorn.run(create_app(config, auth), host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
