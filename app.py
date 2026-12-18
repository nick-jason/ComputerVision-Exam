"""LiveComputerVision -- M1 entry point.

Live webcam (or video file) pose estimation with YOLO26n-pose: skeleton
overlay, tracking IDs and an on-screen HUD.

Usage:
    python app.py
    python app.py --device cuda
    python app.py --source clip.mp4 --imgsz 480
    python app.py --max-frames 60 --headless
"""

from __future__ import annotations

import argparse
import copy
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import yaml

from src.behaviors import (
    body_motion,
    hand_raise,
    hand_to_body,
    hands_hidden,
    head_motion,
    head_turn,
    interaction_pairs,
    lean,
    phone_near_person,
    phone_use,
    sleeping,
    stand_up,
    talking,
    walking,
)
from src.alerts import Alerter
from src.capture import FrameSource
from src.device import configure_torch, describe, resolve_device
from src.events import EventManager
from src.logger import EventLogger
from src.models import FaceEngine, ObjectEngine, PoseEngine, engine_path, onnx_path
from src.pipeline import PipelineEngine, PipelineResult
from src.overlay import FpsMeter, draw_hud, draw_phone_boxes, draw_pose
from src.recorder import Recorder
from src.suspicion import SuspicionGate, SuspicionScorer
from src.tracking import TrackManager

DEFAULTS: dict[str, Any] = {
    "camera": {"index": 0, "width": 1280, "height": 720, "fps": 30},
    "inference": {
        "device": "auto",
        "imgsz": 640,
        "model_pose": "models/yolo26n-pose.pt",
        "model_detect": "models/yolo26n.pt",
        "face_task": "models/face_landmarker.task",
        "conf": 0.25,
        "detect_conf": 0.10,
        "iou": 0.7,
        "kpt_conf": 0.5,
        "warmup": False,
        "quantize": 16,
        "async": True,
        "cudnn_benchmark": False,
        "max_face_tracks": 2,
    },
    "tracking": {"tracker": "bytetrack.yaml", "window_s": 10.0, "stale_s": 2.0},
    "thresholds": {
        "kpt_conf": 0.5,
        "head_motion": 0.10,
        "body_motion": 0.30,
        "hand_to_body": 0.35,
        "head_window_s": 0.5,
        "body_window_s": 0.5,
        "head_min_duration_s": 0.8,
        "body_min_duration_s": 1.5,
        "hand_hold_s": 1.0,
        "yaw_proxy": 0.25,
        "phone_near": 0.6,
        "phone_hold_s": 1.5,
        "talking_cycles": 2,
        "talking_std": 0.02,
        "talking_peak": 0.22,
        "interaction_gap": 0.5,
        "interaction_hold_s": 1.0,
        "sleeping_window_s": 5.0,
        "sleep_min_duration_s": 4.0,
        "sleep_still_threshold": 0.10,
        "sleep_posture_fraction": 0.8,
        "walking_window_s": 1.2,
        "walking_min_duration_s": 1.2,
        "walking_speed": 0.12,
        "walking_gait": 0.6,
        "head_turn": 0.35,
        "head_turn_hold_s": 0.8,
        "lean": 0.35,
        "lean_hold_s": 1.5,
        "hands_hidden_hold_s": 2.0,
        "stand_rise": 0.6,
        "hand_raise_hold_s": 1.0,
        "rules": [
            "head_motion", "body_motion", "hand_to_body", "phone_use",
            "talking", "interaction", "sleeping", "walking",
            "stand_up", "hand_raise", "head_turn", "lean", "hands_hidden",
        ],
    },
    "events": {
        "onset_s": {
            "head_motion": 0.5,
            "body_motion": 0.5,
            "hand_to_body": 1.0,
            "phone_use": 1.5,
            "talking": 1.0,
            "interaction": 1.0,
            "sleeping": 0.5,
            "walking": 0.5,
            "stand_up": 0.3,
            "hand_raise": 0.5,
            "head_turn": 0.5,
            "lean": 0.5,
            "hands_hidden": 0.5,
        },
        "release_s": 0.5,
        "cooldown_s": 4.0,
    },
    "recording": {
        "output_dir": "events",
        "pre_roll_s": 5.0,
        "post_roll_s": 3.0,
        "save_clips": True,
        "save_snapshots": True,
        "max_clip_s": 15.0,
        "snapshot_coalesce_s": 2.0,
    },
    "suspicion": {
        # Points per second while the behavior is active; others add nothing.
        "rates": {
            "phone_use": 1.0, "talking": 0.5, "interaction": 0.5,
            "hands_hidden": 0.4, "head_turn": 0.4, "lean": 0.3, "sleeping": 0.2,
        },
        "threshold": 3.0,
        "half_life_s": 60,
    },
    "alerts": {"beep": True, "telegram": False, "discord": False},
    "display": {
        "window_name": "LiveComputerVision",
        "show_track_ids": True,
        "show_keypoints": True,
        "hud": True,
    },
}


def _deep_update(base: dict, extra: dict) -> dict:
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_update(base[key], value)
        else:
            base[key] = value
    return base


def load_config(path: str) -> dict[str, Any]:
    """Load config.yaml on top of the built-in defaults."""
    config = copy.deepcopy(DEFAULTS)
    file = Path(path)
    if file.exists():
        with open(file, "r", encoding="utf-8") as handle:
            user = yaml.safe_load(handle) or {}
        _deep_update(config, user)
    elif path != "config.yaml":
        print(f"[m1] config not found: {path} (using defaults)")
    return config


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Live webcam pose detection with YOLO26n-pose (M1)"
    )
    parser.add_argument("--config", default="config.yaml", help="Path to config.yaml")
    parser.add_argument("--source", default=None, help="Camera index (e.g. 0) or video file path")
    parser.add_argument("--device", default=None, help="auto | cuda | cpu")
    parser.add_argument("--imgsz", type=int, default=None, help="Inference size (multiple of 32)")
    parser.add_argument("--width", type=int, default=None, help="Requested capture width")
    parser.add_argument("--height", type=int, default=None, help="Requested capture height")
    parser.add_argument("--max-frames", type=int, default=0, help="Stop after N frames (0 = unlimited)")
    parser.add_argument("--headless", action="store_true", help="Run without the preview window")
    parser.add_argument("--profile", action="store_true", help="Print extra timing info")
    return parser.parse_args(argv)


def _as_source(value: Any) -> Any:
    if isinstance(value, str) and value.strip().isdigit():
        return int(value)
    return value


def evaluate_behaviors(
    tracker: TrackManager, thresholds: dict, kpt_conf: float
) -> tuple[dict[int, str], dict[str, int], dict[int, dict[str, float]]]:
    """Evaluate M2+M3 rules for every tracked person.

    Returns (per-track overlay tags, active counts, active behavior map for
    the event manager). Tags look like ``"HEAD HAND PHONE"`` and are drawn
    next to the track ID; the map uses canonical names (``head_motion``…)
    with the person's pose confidence as the value.
    """
    counts = {
        "head": 0, "body": 0, "hand": 0, "phone": 0, "talk": 0,
        "interact": 0, "sleep": 0, "walk": 0,
        "turn": 0, "lean": 0, "hidden": 0, "stand": 0, "raise": 0,
    }
    rules = thresholds.get("rules")
    # No `rules` key at all keeps the core rules on.
    enabled_rules = set(
        rules if rules is not None else (
            "head_motion", "body_motion", "hand_to_body", "phone_use",
            "talking", "interaction", "sleeping", "walking",
        )
    )
    tags_by_track: dict[int, list[str]] = {}
    for track_id, state in tracker.tracks.items():
        tags: list[str] = []
        if "head_motion" in enabled_rules and head_motion(
            state,
            kpt_conf=kpt_conf,
            threshold=float(thresholds.get("head_motion", 0.10)),
            window_s=float(thresholds.get("head_window_s", 0.5)),
            yaw_threshold=float(thresholds.get("yaw_proxy", 0.25)),
            min_duration_s=float(thresholds.get("head_min_duration_s", 0.8)),
        ).active:
            tags.append("HEAD")
            counts["head"] += 1
        if "body_motion" in enabled_rules and body_motion(
            state,
            kpt_conf=kpt_conf,
            threshold=float(thresholds.get("body_motion", 0.15)),
            window_s=float(thresholds.get("body_window_s", 0.5)),
            min_duration_s=float(thresholds.get("body_min_duration_s", 0.8)),
        ).active:
            tags.append("BODY")
            counts["body"] += 1
        if "hand_to_body" in enabled_rules and hand_to_body(
            state,
            kpt_conf=kpt_conf,
            threshold=float(thresholds.get("hand_to_body", 0.35)),
            hold_s=float(thresholds.get("hand_hold_s", 1.0)),
        ).active:
            tags.append("HAND")
            counts["hand"] += 1
        if "phone_use" in enabled_rules and phone_use(
            state, hold_s=float(thresholds.get("phone_hold_s", 1.5))
        ).active:
            tags.append("PHONE")
            counts["phone"] += 1
        if "talking" in enabled_rules and talking(
            state,
            cycles_threshold=int(thresholds.get("talking_cycles", 3)),
            std_threshold=float(thresholds.get("talking_std", 0.03)),
            open_peak=float(thresholds.get("talking_peak", 0.22)),
        ).active:
            tags.append("TALK")
            counts["talk"] += 1
        if "sleeping" in enabled_rules and sleeping(
            state,
            kpt_conf=kpt_conf,
            window_s=float(thresholds.get("sleeping_window_s", 5.0)),
            min_duration_s=float(thresholds.get("sleep_min_duration_s", 4.0)),
            still_threshold=float(thresholds.get("sleep_still_threshold", 0.10)),
            posture_fraction=float(thresholds.get("sleep_posture_fraction", 0.8)),
        ).active:
            tags.append("SLEEP")
            counts["sleep"] += 1
        if "walking" in enabled_rules and walking(
            state,
            kpt_conf=kpt_conf,
            window_s=float(thresholds.get("walking_window_s", 1.2)),
            min_duration_s=float(thresholds.get("walking_min_duration_s", 1.2)),
            speed_threshold=float(thresholds.get("walking_speed", 0.12)),
            gait_threshold=float(thresholds.get("walking_gait", 0.6)),
        ).active:
            tags.append("WALK")
            counts["walk"] += 1
        if "head_turn" in enabled_rules and head_turn(
            state,
            kpt_conf=kpt_conf,
            threshold=float(thresholds.get("head_turn", 0.35)),
            hold_s=float(thresholds.get("head_turn_hold_s", 1.0)),
        ).active:
            tags.append("TURN")
            counts["turn"] += 1
        if "lean" in enabled_rules and lean(
            state,
            kpt_conf=kpt_conf,
            threshold=float(thresholds.get("lean", 0.35)),
            hold_s=float(thresholds.get("lean_hold_s", 1.5)),
        ).active:
            tags.append("LEAN")
            counts["lean"] += 1
        if "hands_hidden" in enabled_rules and hands_hidden(
            state,
            kpt_conf=min(kpt_conf, 0.3),
            hold_s=float(thresholds.get("hands_hidden_hold_s", 3.0)),
        ).active:
            tags.append("HIDDEN")
            counts["hidden"] += 1
        if "stand_up" in enabled_rules and stand_up(
            state,
            kpt_conf=kpt_conf,
            rise_threshold=float(thresholds.get("stand_rise", 0.6)),
        ).active:
            tags.append("STAND")
            counts["stand"] += 1
        if "hand_raise" in enabled_rules and hand_raise(
            state,
            kpt_conf=min(kpt_conf, 0.3),
            hold_s=float(thresholds.get("hand_raise_hold_s", 1.0)),
        ).active:
            tags.append("RAISE")
            counts["raise"] += 1
        if tags:
            tags_by_track[int(track_id)] = tags

    for pair_result in interaction_pairs(
        tracker.tracks,
        kpt_conf=kpt_conf,
        gap_threshold=float(thresholds.get("interaction_gap", 0.5)),
        hold_s=float(thresholds.get("interaction_hold_s", 1.0)),
    ):
        if "interaction" not in enabled_rules or not pair_result.result.active:
            continue
        counts["interact"] += 1
        for pid in pair_result.pair:
            person_tags = tags_by_track.setdefault(int(pid), [])
            if "INTERACT" not in person_tags:
                person_tags.append("INTERACT")

    annotations = {
        track_id: " ".join(tags) for track_id, tags in tags_by_track.items() if tags
    }

    behavior_by_tag = {
        "HEAD": "head_motion",
        "BODY": "body_motion",
        "HAND": "hand_to_body",
        "PHONE": "phone_use",
        "TALK": "talking",
        "INTERACT": "interaction",
        "SLEEP": "sleeping",
        "WALK": "walking",
        "TURN": "head_turn",
        "LEAN": "lean",
        "HIDDEN": "hands_hidden",
        "STAND": "stand_up",
        "RAISE": "hand_raise",
    }
    active_map: dict[int, dict[str, float]] = {}
    for track_id, tags in tags_by_track.items():
        state = tracker.get(int(track_id))
        confidence = float(state.latest.conf) if state is not None and state.latest else 0.0
        for tag in tags:
            behavior = behavior_by_tag.get(tag)
            if behavior:
                active_map.setdefault(int(track_id), {})[behavior] = confidence
    return annotations, counts, active_map


def _load_model(cls, weights: str, device: str, imgsz: int, **kwargs):
    """Build a Pose/ObjectEngine, preferring a prebuilt optimized artifact.

    Order: TensorRT engine (CUDA only, fastest locally), then ONNX
    (portable, tools/export_onnx.py), then the configured weights (.pt).
    Artifacts skip per-launch kernel search, so each is warmed up here;
    a broken one falls back at startup instead of killing the worker."""
    candidates = []
    engine = engine_path(weights, imgsz, device)
    if engine:
        candidates.append((engine, "TensorRT"))
    onnx = onnx_path(weights, imgsz)
    if onnx:
        candidates.append((onnx, "ONNX"))
    for path, label in candidates:
        try:
            model = cls(weights=path, device=device, imgsz=imgsz, **kwargs)
            started = time.perf_counter()
            model.warmup()
            print(f"[m1] {label} {path} ready ({1000 * (time.perf_counter() - started):.0f} ms warmup)")
            return model
        except Exception as exc:
            print(f"[m1] {label} {path} failed, using {weights}: {exc}", file=sys.stderr, flush=True)
    return cls(weights=weights, device=device, imgsz=imgsz, **kwargs)


def _apply_pipeline_result(
    tracks: TrackManager,
    result: PipelineResult,
    thresholds: dict,
    kpt_conf: float,
):
    """Record phone/face samples from one pipeline result into the tracker.

    Returns the new phone-box list when the detector ran this frame
    (possibly empty), or None when it did not run (keep showing the last
    detector output)."""
    updated_boxes = None
    if result.detector_ran:
        updated_boxes = result.phones
        for det in result.poses:
            if det.track_id is None:
                continue
            near, score = phone_near_person(
                det.keypoints,
                det.bbox,
                result.phones,
                kpt_conf=kpt_conf,
                near_threshold=float(thresholds.get("phone_near", 0.6)),
            )
            tracks.add_phone(int(det.track_id), result.submitted_at, near, score)
    for track_id, mar in result.faces.items():
        tracks.add_face(int(track_id), result.submitted_at, mar)
    return updated_boxes


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config = load_config(args.config)
    camera_cfg = config["camera"]
    inference_cfg = config["inference"]
    display_cfg = config.get("display", {})
    thresholds = config.get("thresholds", {})

    source = _as_source(args.source if args.source is not None else camera_cfg["index"])
    window = str(display_cfg.get("window_name", "LiveComputerVision"))
    device = resolve_device(args.device or inference_cfg.get("device", "auto"))
    configure_torch(
        device, benchmark=bool(inference_cfg.get("cudnn_benchmark", True))
    )
    imgsz = int(args.imgsz or inference_cfg.get("imgsz", 640))
    kpt_conf = float(inference_cfg.get("kpt_conf", 0.5))
    # Current key is `quantize: 16`; legacy `half: true/false` configs still work.
    if "quantize" in inference_cfg:
        quantize_cfg = inference_cfg.get("quantize")
    else:
        quantize_cfg = 16 if inference_cfg.get("half", True) else None
    quantize_effective = quantize_cfg if device.startswith("cuda") else None
    use_async = bool(inference_cfg.get("async", True))

    print(
        f"[m1] device={describe(device)} imgsz={imgsz} source={source!r} "
        f"quantize={quantize_effective} async={use_async}"
    )

    pose = _load_model(
        PoseEngine,
        weights=inference_cfg.get("model_pose", "models/yolo26n-pose.pt"),
        device=device,
        imgsz=imgsz,
        conf=float(inference_cfg.get("conf", 0.25)),
        iou=float(inference_cfg.get("iou", 0.7)),
        tracker=config.get("tracking", {}).get("tracker", "bytetrack.yaml"),
        kpt_conf=kpt_conf,
        quantize=quantize_cfg,
    )

    if inference_cfg.get("warmup", True):
        started = time.perf_counter()
        pose.warmup()
        print(f"[m1] warmup {1000 * (time.perf_counter() - started):.0f} ms")

    beh_kpt_conf = float(thresholds.get("kpt_conf", kpt_conf))
    track_cfg = config.get("tracking", {})
    tracks = TrackManager(
        window_s=float(track_cfg.get("window_s", 10.0)),
        stale_s=float(track_cfg.get("stale_s", 2.0)),
    )

    # M3 engines are optional: a missing/broken one disables only its feature.
    detect_every_n = max(1, int(inference_cfg.get("detect_every_n", 2)))
    face_hz = float(inference_cfg.get("face_hz", 15))
    phone_engine: ObjectEngine | None = None
    try:
        phone_engine = _load_model(
            ObjectEngine,
            weights=inference_cfg.get("model_detect", "models/yolo26n.pt"),
            device=device,
            # Phones are small: detect at a larger size than pose (configurable).
            imgsz=int(inference_cfg.get("detect_imgsz", 960)),
            conf=float(inference_cfg.get("detect_conf", 0.10)),
            iou=float(inference_cfg.get("iou", 0.7)),
            quantize=quantize_cfg,
        )
        if inference_cfg.get("warmup", True):
            # Pay the 960px FP16 autotune here, not on the worker's first frames.
            warm_started = time.perf_counter()
            phone_engine.warmup()
            print(
                f"[m1] phone detector warmup {1000 * (time.perf_counter() - warm_started):.0f} ms"
            )
        print(f"[m1] phone detector ready (cell phone, every {detect_every_n} frames)")
    except Exception as exc:
        print(f"[m1] phone detector disabled: {exc}", file=sys.stderr, flush=True)
        phone_engine = None

    face_engine: FaceEngine | None = None
    try:
        face_engine = FaceEngine(
            model_path=inference_cfg.get("face_task", "models/face_landmarker.task")
        )
        print(f"[m1] face landmarks ready (capped at {face_hz:g} Hz)")
    except Exception as exc:
        print(f"[m1] face landmarks disabled: {exc}", file=sys.stderr, flush=True)
        face_engine = None

    # O2: one worker owns pose + detector + face (see src/pipeline.py).
    pipeline = PipelineEngine(
        pose,
        phone_engine,
        face_engine,
        detect_every_n=detect_every_n,
        face_hz=face_hz,
        max_face_tracks=int(inference_cfg.get("max_face_tracks", 2)),
        kpt_conf=beh_kpt_conf,
    )

    # M4: events, logging, recording, alerts (all optional-safe).
    events_cfg = config.get("events", {})
    recording_cfg = config.get("recording", {})
    alerts_cfg = config.get("alerts", {})
    event_manager = EventManager(
        onset_s=events_cfg.get("onset_s", {}),
        release_s=float(events_cfg.get("release_s", 0.5)),
        cooldown_s=float(events_cfg.get("cooldown_s", 4.0)),
    )
    rec_output_dir = str(recording_cfg.get("output_dir", "events"))
    save_snapshots = bool(recording_cfg.get("save_snapshots", True))
    save_clips = bool(recording_cfg.get("save_clips", True))
    recorder = Recorder(
        output_dir=rec_output_dir,
        pre_roll_s=float(recording_cfg.get("pre_roll_s", 5.0)),
        post_roll_s=float(recording_cfg.get("post_roll_s", 3.0)),
        enabled=save_snapshots or save_clips,
        max_clip_s=float(recording_cfg.get("max_clip_s", 15.0)),
        snapshot_coalesce_s=float(recording_cfg.get("snapshot_coalesce_s", 2.0)),
    )
    gate = SuspicionGate(
        SuspicionScorer(**config["suspicion"]),
        hold_s=float(recording_cfg.get("pre_roll_s", 5.0)),
    )
    event_logger: EventLogger | None = None
    try:
        event_logger = EventLogger(output_dir=rec_output_dir)
        print(f"[m1] event log ready ({rec_output_dir}/events.csv)")
    except Exception as exc:
        print(f"[m1] event logger disabled: {exc}", file=sys.stderr, flush=True)
    alerter = Alerter(
        beep_enabled=bool(alerts_cfg.get("beep", True)),
        telegram_enabled=bool(alerts_cfg.get("telegram", False)),
        discord_enabled=bool(alerts_cfg.get("discord", False)),
    )

    try:
        frame_source = FrameSource(
            source,
            width=int(args.width or camera_cfg.get("width", 1280)),
            height=int(args.height or camera_cfg.get("height", 720)),
            fps=int(camera_cfg.get("fps", 30)),
        ).start()
    except (RuntimeError, FileNotFoundError, OSError) as exc:
        print(f"[m1] capture failed: {exc}", file=sys.stderr)
        return 1

    print(f"[m1] capture: {frame_source.backend_name} {frame_source.width}x{frame_source.height}@{frame_source.fps}")

    if not args.headless:
        cv2.namedWindow(window, cv2.WINDOW_NORMAL)

    async_pose: PipelineEngine | None = None
    if use_async:
        async_pose = pipeline.start()
        print("[m1] async pipeline enabled (pose+phone+face worker, latest-wins)")

    fps = FpsMeter()
    last_seq = -1
    submitted_seq = -1
    result_seq = -1
    processed_result_seq = -1
    annotations: dict[int, str] = {}
    active_map: dict[int, dict[str, float]] = {}
    phone_boxes: list = []  # most recent detector output, drawn every frame
    behavior_counts = {
        "head": 0,
        "body": 0,
        "hand": 0,
        "phone": 0,
        "talk": 0,
        "interact": 0,
        "sleep": 0,
        "walk": 0,
    }
    frames = 0
    infer_ms = 0.0
    last_report = time.perf_counter()

    try:
        while True:
            frame, seq = frame_source.read(last_seq)
            if frame is None:
                print("[m1] source ended")
                break
            if seq == last_seq:
                continue  # no new frame arrived within the read timeout
            last_seq = seq
            frame_time = time.perf_counter()

            if async_pose is not None:
                # Worker owns the copy; this frame stays free for drawing.
                async_pose.submit(seq, frame.copy(), submitted_at=frame_time)
                submitted_seq = seq
                latest = async_pose.latest()
                if latest is not None:
                    detections = latest.poses
                    infer_ms = latest.pose_ms
                    result_seq = latest.seq
                    if latest.seq != processed_result_seq:
                        processed_result_seq = latest.seq
                        tracks.update(
                            latest.poses,
                            now=latest.submitted_at,
                            kpt_conf=beh_kpt_conf,
                        )
                        updated_boxes = _apply_pipeline_result(
                            tracks, latest, thresholds, beh_kpt_conf
                        )
                        if updated_boxes is not None:
                            phone_boxes = updated_boxes
                else:
                    detections = []
                t1 = time.perf_counter()
            else:
                result = pipeline.process_frame(seq, frame, submitted_at=frame_time)
                detections = result.poses
                infer_ms = result.pose_ms
                result_seq = seq
                t1 = time.perf_counter()
                tracks.update(detections, now=frame_time, kpt_conf=beh_kpt_conf)
                updated_boxes = _apply_pipeline_result(
                    tracks, result, thresholds, beh_kpt_conf
                )
                if updated_boxes is not None:
                    phone_boxes = updated_boxes

            # Phone/face cadence now runs inside the pipeline worker
            # (src/pipeline.py); results are applied above per pose result.

            # Evaluate once per processed frame, after cadence samples land.
            annotations, behavior_counts, active_map = evaluate_behaviors(
                tracks, thresholds, beh_kpt_conf
            )

            bbox_by_track = {
                tid: state.latest.bbox
                for tid, state in tracks.tracks.items()
                if state.latest is not None
            }
            started_events, finished_events = event_manager.update(
                active_map,
                now_perf=frame_time,
                wall_now=datetime.now(),
                bbox_by_track=bbox_by_track,
            )

            for tid, value in gate.scorer.points.items():
                annotations[tid] = f"{annotations.get(tid, '')} S:{value:.1f}".strip()

            draw_pose(
                frame,
                detections,
                kpt_conf=kpt_conf,
                show_ids=bool(display_cfg.get("show_track_ids", True)),
                show_keypoints=bool(display_cfg.get("show_keypoints", True)),
                annotations=annotations,
            )
            draw_phone_boxes(frame, phone_boxes)
            fps.tick(t1)
            frames += 1

            if display_cfg.get("hud", True):
                infer_line = (
                    f"infer {infer_ms:5.1f} ms"
                    if async_pose is None or result_seq >= 0
                    else "infer pending"
                )
                hud = [
                    f"FPS   {fps.value:5.1f}",
                    infer_line,
                    f"{describe(device)}",
                    f"people {len(detections)}",
                    f'motion head {behavior_counts["head"]} '
                    f'body {behavior_counts["body"]} hand {behavior_counts["hand"]}',
                    f'phone {behavior_counts["phone"]} talk {behavior_counts["talk"]} '
                    f'interact {behavior_counts["interact"]} sleep {behavior_counts["sleep"]} '
                    f'walk {behavior_counts["walk"]}',
                ]
                if async_pose is not None:
                    stale = f"{seq - result_seq}f" if result_seq >= 0 else "-"
                    shown_seq = result_seq if result_seq >= 0 else "-"
                    hud.append(f"pose seq {shown_seq} stale {stale}")
                if result_seq < 0:
                    hud.append("warming up...")
                if started_events:
                    first_event = started_events[0]
                    hud.append(f"ALERT {first_event.behavior} #{first_event.track_id}")
                elif recorder.is_recording:
                    hud.append("REC")
                if args.profile:
                    hud.append(f"frame {seq}  {frame_source.backend_name}")
                draw_hud(frame, hud)

            # Frame is fully drawn now; the recorder keeps it without copying.
            recorder.add_frame(frame, frame_time)

            def capture(event) -> None:
                if save_snapshots:
                    event.snapshot_path = recorder.save_snapshot(
                        frame,
                        event.behavior,
                        event.track_id,
                        event.started_wall,
                        start_perf=frame_time,
                    )
                if save_clips:
                    # Timed from now: the person may cross the threshold late.
                    event.clip_path = recorder.start_clip(
                        event.behavior, event.track_id, frame_time, event.started_wall
                    )

            ready = gate.step(event_manager.active_events, finished_events, frame_time, capture)
            for event in started_events:
                alerter.notify(event)
            if event_logger is not None:
                for finished in ready:
                    event_logger.log(finished)
                if not recorder.is_recording:
                    # No clip in progress: write any buffered simultaneous
                    # alerts as one merged log row per recording.
                    event_logger.flush_pending_groups()

            if not args.headless:
                cv2.imshow(window, frame)
                key = cv2.waitKey(1) & 0xFF
                if key in (27, ord("q"), ord("Q")):
                    break
                try:
                    if cv2.getWindowProperty(window, cv2.WND_PROP_VISIBLE) < 1:
                        break
                except cv2.error:
                    break

            if args.max_frames and frames >= args.max_frames:
                print(f"[m1] reached --max-frames {args.max_frames}")
                break

            now = time.perf_counter()
            if now - last_report >= 2.0:
                extra = ""
                if async_pose is not None:
                    extra = f" pose_seq={result_seq} dropped={async_pose.dropped}"
                counts_str = (
                    f"H{behavior_counts['head']} B{behavior_counts['body']} "
                    f"HAND{behavior_counts['hand']} "
                    f"P{behavior_counts['phone']} T{behavior_counts['talk']} "
                    f"I{behavior_counts['interact']} "
                    f"SL{behavior_counts['sleep']} WK{behavior_counts['walk']}"
                )
                debug = ""
                if args.profile and detections and detections[0].track_id is not None:
                    state0 = tracks.get(int(detections[0].track_id))
                    if state0 is not None:
                        mar_str = "none"
                        if state0.face_samples:
                            mar_latest = state0.face_samples[-1].mar
                            mar_str = (
                                f"{mar_latest:.3f}" if mar_latest is not None else "none"
                            )
                        phone_latest = state0.phone_samples[-1] if state0.phone_samples else None
                        phone_near_count = sum(
                            1 for s in state0.phone_window(1.5) if s.near
                        )
                        phone_score = (
                            f"{phone_latest.score:.2f}"
                            if phone_latest is not None and phone_latest.score != float("inf")
                            else "inf"
                        )
                        talk_result = talking(
                            state0,
                            cycles_threshold=int(thresholds.get("talking_cycles", 3)),
                            std_threshold=float(thresholds.get("talking_std", 0.02)),
                            open_peak=float(thresholds.get("talking_peak", 0.22)),
                        )
                        hand_result = hand_to_body(
                            state0,
                            kpt_conf=beh_kpt_conf,
                            threshold=float(thresholds.get("hand_to_body", 0.35)),
                            hold_s=float(thresholds.get("hand_hold_s", 1.0)),
                        )
                        sleep_result = sleeping(
                            state0,
                            kpt_conf=beh_kpt_conf,
                            window_s=float(thresholds.get("sleeping_window_s", 5.0)),
                            min_duration_s=float(thresholds.get("sleep_min_duration_s", 4.0)),
                            still_threshold=float(thresholds.get("sleep_still_threshold", 0.10)),
                            posture_fraction=float(thresholds.get("sleep_posture_fraction", 0.8)),
                        )
                        walk_result = walking(
                            state0,
                            kpt_conf=beh_kpt_conf,
                            window_s=float(thresholds.get("walking_window_s", 1.2)),
                            min_duration_s=float(thresholds.get("walking_min_duration_s", 1.2)),
                            speed_threshold=float(thresholds.get("walking_speed", 0.12)),
                            gait_threshold=float(thresholds.get("walking_gait", 0.6)),
                        )
                        debug = (
                            f" mar={mar_str}"
                            f" face_n={len(state0.face_window(3.0))}"
                            f' talk="{talk_result.detail}"'
                            f' hand_score={hand_result.score:.2f} hand="{hand_result.detail}"'
                            f' sleep="{sleep_result.detail}" walk="{walk_result.detail}"'
                            f" phone_n={len(state0.phone_window(1.5))}"
                            f" phone_near_n={phone_near_count}"
                            f" phone_latest={phone_latest.near if phone_latest else '-'}"
                            f" phone_score={phone_score}"
                        )
                print(
                    f"[m1] fps={fps.value:5.1f} infer={infer_ms:5.1f}ms "
                    f"people={len(detections)} behaviors={counts_str}{extra}{debug}"
                )
                last_report = now
    except KeyboardInterrupt:
        print("\n[m1] interrupted")
    finally:
        if async_pose is not None and not async_pose.stop(timeout=10.0):
            print(
                "[m1] warning: inference worker still running (daemon thread)",
                file=sys.stderr,
            )
        finished_on_shutdown = event_manager.flush_all(
            time.perf_counter(), datetime.now()
        )
        if event_logger is not None:
            for finished in gate.flush() + finished_on_shutdown:
                event_logger.log(finished)
        if not recorder.stop():
            print(
                "[m1] warning: clip writer still running (daemon thread)",
                file=sys.stderr,
            )
        if event_logger is not None:
            event_logger.flush_pending_groups()
        if face_engine is not None:
            face_engine.close()
        frame_source.stop()
        if not args.headless:
            cv2.destroyAllWindows()

    if async_pose is not None and async_pose.error is not None:
        print(f"[m1] async inference failed: {async_pose.error}", file=sys.stderr)
        return 1

    print(f"[m1] processed {frames} frames")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
