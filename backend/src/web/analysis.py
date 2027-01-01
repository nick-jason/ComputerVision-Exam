"""Offline video analysis: run the live behavior pipeline over a file.

Frames are sampled to about ``target_fps`` (tracking/behavior windows use
real video timestamps, so they behave exactly as in live mode), finished
events are handed to ``on_event`` as logger-style payload dicts, and a
summary is returned. When ``output_path`` is given, an annotated copy
(skeleton/phone boxes/tags drawn like live clips) is written alongside;
on cancel/failure the partial output is deleted.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np

from ..events import merge_overlapping
from ..models import DetectionBox, PoseDetection
from ..overlay import LEVEL_COLORS, draw_phone_boxes, draw_pose, score_level
from ..recorder import Recorder
from .service import FrameService

# Last output codec that produced a validated annotated video (some OpenCV
# builds fake-open H.264 then write nothing; fall back to mp4v next job).
_OUTPUT_CODEC: Optional[str] = None


class AnalysisCancelled(Exception):
    """Raised when a running analysis is cancelled by the user."""


def _event_payload(record) -> dict:
    return {
        "timestamp": record.started_wall.isoformat(timespec="seconds"),
        "ended_at": record.ended_wall.isoformat(timespec="seconds"),
        "track_id": int(record.track_id),
        "behavior": record.behavior,
        "confidence": round(float(record.confidence), 4),
        "duration_s": round(float(record.duration_s), 3),
        "bbox": [round(float(v)) for v in record.bbox[:4]],
        "snapshot_path": "",
        "clip_path": "",
        "suspicious_score": int(getattr(record, "suspicious_score", 0)),
        "meta": dict(record.meta),
    }


def analyze_video_file(
    path: str | Path,
    pipeline,
    *,
    thresholds: Optional[dict] = None,
    kpt_conf: float = 0.5,
    beh_kpt_conf: Optional[float] = None,
    track_cfg: Optional[dict] = None,
    events_cfg: Optional[dict] = None,
    target_fps: float = 10.0,
    on_event: Optional[Callable[[dict], None]] = None,
    progress: Optional[Callable[[int], None]] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
    output_path: Optional[str | Path] = None,
    max_duration_s: float = 0.0,
    seats: Optional[list] = None,
) -> tuple[dict, list[dict]]:
    """Analyze one video file. Returns (summary, event_payloads)."""
    global _OUTPUT_CODEC
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        capture.release()
        raise ValueError(f"could not open video file: {path}")
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
    if fps <= 0:
        fps = 30.0
    total_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    step = max(1, int(round(fps / float(target_fps)))) if target_fps and target_fps > 0 else 1

    records: list = []

    def collect(record) -> None:
        records.append(record)  # reported once at the end, merged per person

    service = FrameService(
        pipeline,
        thresholds=thresholds,
        kpt_conf=kpt_conf,
        beh_kpt_conf=beh_kpt_conf,
        record_enabled=False,
        track_cfg=track_cfg,
        events_cfg=events_cfg,
        on_finished_event=collect,
    )
    if seats:
        service.set_seats(seats)  # frame-fraction boxes drawn on this video

    start_wall = datetime.now()
    processed = 0
    grabbed = 0
    last_t = 0.0
    completed = False
    draw_conf = float(beh_kpt_conf if beh_kpt_conf is not None else kpt_conf)
    writer = None
    writer_codec: Optional[str] = None
    writer_failed = False

    def open_writer(frame) -> None:
        nonlocal writer, writer_codec, writer_failed
        global _OUTPUT_CODEC
        if writer is not None or output_path is None or writer_failed:
            return
        codecs = ["avc1", "H264", "mp4v"]
        if _OUTPUT_CODEC in codecs:
            codecs.remove(_OUTPUT_CODEC)
            codecs.insert(0, _OUTPUT_CODEC)
        height, width = frame.shape[:2]
        out_fps = max(1.0, fps / step)
        probe_path = Path(output_path).with_name(Path(output_path).stem + ".probe.mp4")
        for code in codecs:
            # Probe with a tiny encode first: some builds fake-open avc1
            # (isOpened) yet write no readable file -- only trust a codec
            # whose probe clip validates, then cache it for later jobs.
            try:
                probe = cv2.VideoWriter(
                    str(probe_path), cv2.VideoWriter_fourcc(*code), out_fps,
                    (int(width), int(height)),
                )
                if probe.isOpened():
                    for _ in range(3):
                        probe.write(frame)
                    probe.release()
                    if Recorder._clip_is_valid(probe_path):
                        _OUTPUT_CODEC = code
                        probe_path.unlink(missing_ok=True)
                        candidate = cv2.VideoWriter(
                            str(output_path), cv2.VideoWriter_fourcc(*code), out_fps,
                            (int(width), int(height)),
                        )
                        if candidate.isOpened():
                            writer = candidate
                            writer_codec = code
                            return
                        candidate.release()
                else:
                    probe.release()
            except Exception:
                pass
            probe_path.unlink(missing_ok=True)
        writer_failed = True

    try:
        while True:
            if should_cancel is not None and should_cancel():
                raise AnalysisCancelled("cancelled by user")
            if not capture.grab():
                break
            index = grabbed
            grabbed += 1
            if index % step != 0:
                continue
            ok, frame = capture.retrieve()
            if not ok or frame is None:
                continue
            t = index / fps
            # The upload check trusts the container's frame count, which
            # browser WebM files often leave at 0; enforce the limit here too.
            if max_duration_s > 0 and t > max_duration_s:
                raise ValueError("video too long")
            last_t = t
            payload = service.process(
                frame,
                seq=processed + 1,
                now_perf=t,
                wall_now=start_wall + timedelta(seconds=t),
            )
            if output_path is not None:
                open_writer(frame)
                if writer is not None:
                    annotated = frame.copy()
                    people = []
                    labels: dict[int, str] = {}
                    box_colors: dict[int, tuple[int, int, int]] = {}
                    thick: set[int] = set()
                    limit = float(service.scorer.on_score)
                    for person in payload.get("people", []):
                        det = PoseDetection(
                            track_id=person.get("track_id"),
                            bbox=np.array(person["bbox"], dtype=np.float32),
                            conf=float(person["conf"]),
                            keypoints=np.array(person["keypoints"], dtype=np.float32),
                        )
                        people.append(det)
                        if det.track_id is None:
                            continue
                        tid = int(det.track_id)
                        score = int(person.get("score", 0))
                        level = score_level(score, limit)
                        who = person.get("seat") or f"#{tid}"
                        labels[tid] = " · ".join(
                            part for part in (who, str(score), person.get("activity")) if part
                        )
                        box_colors[tid] = LEVEL_COLORS[level]
                        if level == "high":
                            thick.add(tid)
                    draw_pose(
                        annotated,
                        people,
                        kpt_conf=draw_conf,
                        labels=labels,
                        box_colors=box_colors,
                        thick_ids=thick,
                    )
                    draw_phone_boxes(
                        annotated,
                        [
                            DetectionBox(
                                bbox=np.array(phone["bbox"], dtype=np.float32),
                                conf=float(phone["conf"]),
                                label=str(phone.get("label", "cell phone")),
                                class_id=67,
                            )
                            for phone in payload.get("phones", [])
                        ],
                    )
                    writer.write(annotated)
            processed += 1
            if progress is not None and total_frames > 0 and processed % 10 == 0:
                progress(min(99, int(100 * grabbed / total_frames)))
        completed = True
        # Flush still-active events at the video timeline's end (not wall
        # perf_counter, which would corrupt durations for offline files).
        for record in service.event_manager.flush_all(
            last_t, start_wall + timedelta(seconds=last_t)
        ):
            collect(record)
    finally:
        capture.release()
        if writer is not None:
            writer.release()
        if output_path is not None:
            if completed and Recorder._clip_is_valid(Path(output_path)):
                if writer_codec:
                    _OUTPUT_CODEC = writer_codec
            else:
                # Cancelled/failed/invalid encode: no partial output survives.
                if writer_codec and writer_codec != "mp4v":
                    _OUTPUT_CODEC = "mp4v"
                try:
                    Path(output_path).unlink(missing_ok=True)
                except OSError:
                    pass
        if not completed:
            # Failed mid-file: clear active events silently so close()
            # cannot emit them with wall-clock-corrupted durations.
            try:
                service.event_manager.flush_all(
                    last_t, start_wall + timedelta(seconds=last_t)
                )
            except Exception:
                pass
        service.close()

    # One row per person per moment: a phone event and the suspicious episode it
    # caused overlap, so they are reported together as "phone_use+suspicious".
    payloads = []
    for record in merge_overlapping(records):
        payload = _event_payload(record)
        # Middle of the event in the video, where feedback takes its frame.
        middle = record.started_wall + (record.ended_wall - record.started_wall) / 2
        payload["meta"]["video_s"] = round((middle - start_wall).total_seconds(), 2)
        payloads.append(payload)
    if on_event is not None:
        for payload in payloads:
            on_event(payload)

    # The summary still counts each behavior on its own.
    by_behavior: dict[str, dict] = {}
    for record in records:
        bucket = by_behavior.setdefault(
            record.behavior, {"count": 0, "duration_s": 0.0}
        )
        bucket["count"] += 1
        bucket["duration_s"] = round(bucket["duration_s"] + float(record.duration_s), 3)
    summary = {
        "frames_processed": processed,
        "duration_s": round(float(last_t), 3),
        "by_behavior": by_behavior,
    }
    return summary, payloads
