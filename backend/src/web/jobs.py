"""Offline video-analysis jobs: database mirror, restore and the worker thread.

`state` is the server's AppState; `load_pipeline()` returns the shared live
pipeline and is only called when no dedicated analysis pipeline was injected.
"""

from __future__ import annotations

import shutil
import sys
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import feedback
from .analysis import AnalysisCancelled, analyze_video_file
from .events_db import _CREATE_ANALYSIS_JOBS, PostgresEventWriter
from .storage import SupabaseStorageUploader


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# output_storage_path value for an annotated video that stayed on this PC.
LOCAL_OUTPUT = "local:"


def local_output_path(root: Path, job_id: str) -> Path:
    return root / "outputs" / f"{job_id}.mp4"


def _db_create_job(state: Any, job: dict) -> None:
    if not state.database_url:
        return
    import psycopg

    with closing(psycopg.connect(state.database_url)) as conn:
        with conn:
            with conn.cursor() as cur:
                cur.execute(_CREATE_ANALYSIS_JOBS)
                cur.execute(
                    "INSERT INTO analysis_jobs (id, user_id, filename, status) "
                    "SELECT %s, id, %s, %s FROM users WHERE username = %s "
                    "ON CONFLICT (id) DO NOTHING",
                    (job["id"], job["filename"], job["status"], job["username"]),
                )


def _db_update_job(state: Any, job_id: str, **fields) -> None:
    if not state.database_url or not fields:
        return
    allowed = {"status", "progress", "error", "summary", "started_at", "finished_at", "storage_path", "output_storage_path"}
    items = [(k, v) for k, v in fields.items() if k in allowed]
    if not items:
        return
    import psycopg
    from psycopg.types.json import Jsonb

    assignments = ", ".join(f"{key} = %s" for key, _ in items)
    params = [Jsonb(v) if key == "summary" else v for key, v in items]
    params.append(job_id)
    with closing(psycopg.connect(state.database_url)) as conn:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"UPDATE analysis_jobs SET {assignments} WHERE id = %s", params
                )


def _db_delete_job_events(state: Any, job_id: str, username: str) -> None:
    if not state.database_url:
        return
    import psycopg

    with closing(psycopg.connect(state.database_url)) as conn:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM events WHERE job_id = %s AND user_id = "
                    "(SELECT id FROM users WHERE username = %s)",
                    (job_id, username),
                )


def _db_delete_job(state: Any, job_id: str, username: str) -> None:
    if not state.database_url:
        return
    import psycopg

    with closing(psycopg.connect(state.database_url)) as conn:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM analysis_jobs WHERE id = %s AND user_id = "
                    "(SELECT id FROM users WHERE username = %s)",
                    (job_id, username),
                )


def _restore_analysis_jobs(state: Any) -> None:
    """Repopulate analysis jobs (plus their events) from Postgres.

    Jobs left queued/processing by a previous process can never finish (the
    worker is gone), so they are listed as failed. The database is not
    rewritten: another server on the same database may still be running them.
    """
    if not state.database_url:
        return
    import psycopg

    def iso(value) -> str:
        return value.isoformat(timespec="seconds") if hasattr(value, "isoformat") else str(value or "")

    with closing(psycopg.connect(state.database_url)) as conn:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT j.id, u.username, j.filename, j.status, j.progress,
                           j.error, j.summary, j.storage_path,
                           j.output_storage_path, j.created_at, j.started_at,
                           j.finished_at
                    FROM analysis_jobs j JOIN users u ON u.id = j.user_id
                    ORDER BY j.created_at DESC
                    """
                )
                job_rows = cur.fetchall()
                cur.execute(
                    """
                    SELECT e.job_id, e.behavior, e.track_id, e.confidence,
                           e.duration_s, e.bbox, e.started_at, e.ended_at, e.suspicious_score,
                           -- NULL (not an error) until the meta column exists
                           to_jsonb(e) -> 'meta'
                    FROM events e
                    WHERE COALESCE(e.source, 'live') = 'upload'
                      AND e.job_id IS NOT NULL
                    ORDER BY e.started_at ASC
                    """
                )
                event_rows = cur.fetchall()

    events_by_job: dict[str, list[dict]] = {}
    for r in event_rows:
        events_by_job.setdefault(str(r[0]), []).append(
            {
                "timestamp": iso(r[6]),
                "ended_at": iso(r[7]) or None,
                "track_id": int(r[2] or 0),
                "behavior": str(r[1]),
                "confidence": float(r[3] or 0.0),
                "duration_s": float(r[4] or 0.0),
                "bbox": [int(v) for v in (r[5] or [])],
                "suspicious_score": int(r[8] or 0),
                "meta": dict(r[9] or {}),
            }
        )

    restored: dict[str, dict] = {}
    for r in job_rows:
        status, error = str(r[3]), str(r[5] or "")
        if status not in ("done", "failed", "cancelled"):
            status, error = "failed", "Interrupted by a server restart. Upload the video again."
        job_id = str(r[0])
        restored[job_id] = {
            "id": job_id,
            "username": str(r[1]),
            "filename": str(r[2] or ""),
            "status": status,
            "progress": int(r[4] or 0),
            "error": error,
            "summary": r[6],
            "storage_path": str(r[7] or ""),
            "output_storage_path": str(r[8] or ""),
            "created_at": iso(r[9]),
            "started_at": iso(r[10]) or None,
            "finished_at": iso(r[11]) or None,
            "events": events_by_job.get(job_id, []),
        }
    with state.jobs_lock:
        state.jobs.update(restored)
    if restored:
        print(f"[analysis] restored {len(restored)} finished job(s) from database", flush=True)


def _run_analysis_job(state: Any, job: dict, load_pipeline: Callable[[], Any]) -> None:
    def update(**fields) -> None:
        with state.jobs_lock:
            job.update(fields)
        try:
            _db_update_job(state, job["id"], **fields)
        except Exception as exc:
            print(f"[analysis] job DB update failed: {exc}", file=sys.stderr, flush=True)

    update(status="processing", started_at=_now_iso(), progress=0, error="")

    writer = None
    if state.database_url:
        try:
            writer = PostgresEventWriter(
                state.database_url,
                username=job["username"],
                job_id=job["id"],
                source="upload",
            )
        except Exception as exc:
            print(f"[analysis] event writer unavailable: {exc}", file=sys.stderr, flush=True)

    def on_event(payload: dict) -> None:
        with state.jobs_lock:
            job.setdefault("events", []).append(payload)
        if writer is not None:
            try:
                writer(payload)
            except Exception as exc:
                print(f"[analysis] event DB insert failed: {exc}", file=sys.stderr, flush=True)

    last_progress = -1

    def on_progress(percent: int) -> None:
        nonlocal last_progress
        if percent != last_progress:
            last_progress = percent
            update(progress=int(percent))

    temp_path = job.get("_temp_path")
    output_path = (
        Path(temp_path).with_name(f"{job['id']}-out.mp4") if temp_path else None
    )
    output_storage_path = ""
    uploader = None
    lock_held = False
    try:
        if job.get("_cancel_requested"):
            raise AnalysisCancelled("cancelled by user")
        # One GPU pipeline: a live session and a video analysis never run at
        # the same time, so the shared YOLO tracker cannot mix track IDs
        # between the camera stream and the uploaded video.
        while not state.session_lock.acquire(timeout=0.5):
            if job.get("_cancel_requested"):
                raise AnalysisCancelled("cancelled by user")
        lock_held = True
        pipeline = state.analysis_pipeline or load_pipeline()
        inference_cfg = state.config.get("inference", {}) or {}
        thresholds = state.config.get("thresholds", {}) or {}
        summary, _payloads = analyze_video_file(
            temp_path,
            pipeline,
            thresholds=thresholds,
            kpt_conf=float(inference_cfg.get("kpt_conf", 0.5)),
            beh_kpt_conf=float(thresholds.get("kpt_conf", inference_cfg.get("kpt_conf", 0.5))),
            track_cfg=state.config.get("tracking", {}) or {},
            events_cfg=state.config.get("events", {}) or {},
            target_fps=state.analysis_target_fps,
            on_event=on_event,
            progress=on_progress,
            should_cancel=lambda: bool(job.get("_cancel_requested")),
            output_path=output_path,
            max_duration_s=state.analysis_max_duration_s,
            seats=job.get("seats") or None,
        )
        # Inference is done; the upload below does not need the GPU.
        state.session_lock.release()
        lock_held = False
        if job.get("_cancel_requested"):
            raise AnalysisCancelled("cancelled by user")
        # Retain the annotated output video (like live clips), uploaded after
        # processing completes. The raw upload stays on this machine only, and
        # only for the owner, so feedback can take clean frames from it.
        if (
            state.supabase_url
            and state.service_role_key
            and output_path is not None
            and Path(output_path).is_file()
        ):
            uploader = SupabaseStorageUploader(
                state.supabase_url, state.service_role_key, state.storage_bucket
            )
            stem = Path(job.get("filename") or "video").stem or "video"
            output_storage_path = f"{job['username']}/outputs/{job['id']}/{stem}-annotated.mp4"
            if uploader.upload_file(output_path, output_storage_path):
                update(output_storage_path=output_storage_path)
            else:
                # The only copy: keep it here instead of deleting it with the staging files.
                print(f"[analysis] upload failed, keeping the annotated video locally: {output_storage_path}", file=sys.stderr, flush=True)
                kept = local_output_path(state.owner_output_dir, job["id"])
                try:
                    kept.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(output_path), str(kept))
                    output_storage_path = LOCAL_OUTPUT + job["id"]
                    update(output_storage_path=output_storage_path)
                except OSError as exc:
                    print(f"[analysis] annotated video not kept: {exc}", file=sys.stderr, flush=True)
                    output_storage_path = ""
            if job.get("_cancel_requested"):
                raise AnalysisCancelled("cancelled by user")
        if job.get("_keep_source"):
            try:
                feedback.keep_source(state.owner_output_dir / "feedback", job["id"], temp_path)
            except OSError as exc:
                print(f"[analysis] source video not kept: {exc}", file=sys.stderr, flush=True)
        update(status="done", progress=100, summary=summary, finished_at=_now_iso())
    except AnalysisCancelled:
        # Discard partial results (DB rows + retained output) on cancel.
        with state.jobs_lock:
            job["events"] = []
        try:
            _db_delete_job_events(state, job["id"], job["username"])
        except Exception as exc:
            print(f"[analysis] job-event cleanup failed: {exc}", file=sys.stderr, flush=True)
        if output_storage_path.startswith(LOCAL_OUTPUT):
            local_output_path(state.owner_output_dir, job["id"]).unlink(missing_ok=True)
            update(output_storage_path="")
        elif output_storage_path and uploader is not None:
            try:
                uploader.delete_objects([output_storage_path])
            except Exception as exc:
                print(f"[analysis] retained-output cleanup failed: {exc}", file=sys.stderr, flush=True)
        update(status="cancelled", summary=None, error="", finished_at=_now_iso())
    except Exception as exc:
        import traceback

        traceback.print_exc()
        update(status="failed", error=str(exc), finished_at=_now_iso())
    finally:
        if lock_held:
            state.session_lock.release()
        for staged in (temp_path, output_path):
            if staged:
                try:
                    Path(staged).unlink(missing_ok=True)
                except OSError:
                    pass


def _analysis_worker_loop(state: Any, load_pipeline: Callable[[], Any]) -> None:
    while True:
        job_id = state.job_queue.get()
        if job_id is None:
            break
        with state.jobs_lock:
            job = state.jobs.get(job_id)
        if job is not None:
            _run_analysis_job(state, job, load_pipeline)


def _ensure_analysis_worker(state: Any, load_pipeline: Callable[[], Any]) -> None:
    with state.jobs_lock:
        if state._analysis_thread is not None and state._analysis_thread.is_alive():
            return
        thread = threading.Thread(
            target=_analysis_worker_loop,
            args=(state, load_pipeline),
            name="video-analysis",
            daemon=True,
        )
        state._analysis_thread = thread
        thread.start()
