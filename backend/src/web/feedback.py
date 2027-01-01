"""Owner feedback on analysis results, kept as training material.

``<root>/feedback.jsonl``       one line per answer (the last one per event wins)
``<root>/images/*.jpg``         a clean frame per answer, ready for
                                ``tools/own_data.py prelabel <root>``
``<root>/sources/<job>.<ext>``  the uploaded video, until its analysis is deleted
"""

from __future__ import annotations

import json
import shutil
import sys
import threading
import uuid
from pathlib import Path

_lock = threading.Lock()


def keep_source(root: Path, job_id: str, temp_path: str | Path) -> None:
    (root / "sources").mkdir(parents=True, exist_ok=True)
    shutil.move(str(temp_path), str(root / "sources" / f"{job_id}{Path(temp_path).suffix}"))


def delete_source(root: Path, job_id: str) -> None:
    for path in (root / "sources").glob(f"{job_id}.*"):
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            print(f"[feedback] could not delete {path}: {exc}", file=sys.stderr, flush=True)


def _save_frame(root: Path, job_id: str, video_s: float) -> str:
    """Write the frame at ``video_s`` and return its file name, "" if unavailable."""
    import cv2

    source = next((root / "sources").glob(f"{job_id}.*"), None)
    if source is None:
        return ""
    capture = cv2.VideoCapture(str(source))
    try:
        capture.set(cv2.CAP_PROP_POS_MSEC, video_s * 1000.0)
        ok, frame = capture.read()
    finally:
        capture.release()
    return _write_image(root, f"{job_id}-{int(video_s * 1000)}.jpg", frame) if ok else ""


def _write_image(root: Path, name: str, frame) -> str:
    import cv2

    (root / "images").mkdir(parents=True, exist_ok=True)
    return name if cv2.imwrite(str(root / "images" / name), frame) else ""


def save(root: Path, job_id: str, entry: dict, frame=None) -> bool:
    """Record one answer. True if a clean frame was saved with it.

    Uploads take the frame from their video at ``video_s``; live answers pass
    the ``frame`` itself, under ``job_id="live"``.
    """
    video_s = entry.get("video_s")
    image = ""
    if frame is not None:
        image = _write_image(root, f"{job_id}-{uuid.uuid4().hex}.jpg", frame)
    elif video_s is not None:
        image = _save_frame(root, job_id, float(video_s))
    line = json.dumps({"job_id": job_id, **entry, "image": image})
    with _lock:
        root.mkdir(parents=True, exist_ok=True)
        with (root / "feedback.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    return bool(image)


def verdicts(root: Path, job_id: str) -> dict[str, str]:
    """``{event index: verdict}`` already given for this job."""
    out: dict[str, str] = {}
    try:
        lines = (root / "feedback.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue  # a half-written line from a killed server
        if row.get("job_id") == job_id and row.get("index") is not None:
            out[str(row["index"])] = row["verdict"]
    return out
