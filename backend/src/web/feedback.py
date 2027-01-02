"""Owner feedback on analysis results, kept as training material.

``<root>/feedback.jsonl``       one line per answer (the last one per event wins,
                                and "none" takes the answer back)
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
    with _lock:
        _append(root, {"job_id": job_id, **entry, "image": image})
    return bool(image)


def clear(root: Path, job_id: str, index: int | str, at: str) -> None:
    """Take back the answer on one event, with the frames saved for it.

    A frame stays if another answer uses it, or if it already has labels.
    """
    mine = (job_id, str(index))
    with _lock:
        images: dict[object, set[str]] = {}  # frames per answer that still counts
        for number, row in enumerate(_rows(root)):
            # Missed reports have no index: each line is an answer of its own.
            key = number if row.get("index") is None else (row.get("job_id"), str(row["index"]))
            if row.get("verdict") == "none":
                images.pop(key, None)
            else:
                images.setdefault(key, set()).add(Path(str(row.get("image") or "")).name)
        unused = images.pop(mine, None)
        if unused is None:
            return  # nothing to take back
        _append(root, {"job_id": job_id, "index": index, "verdict": "none", "at": at, "image": ""})
        for name in unused.difference({""}, *images.values()):
            path = root / "images" / name
            if (root / "labels" / f"{path.stem}.txt").exists():
                continue
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                print(f"[feedback] could not delete {path}: {exc}", file=sys.stderr, flush=True)


def _append(root: Path, row: dict) -> None:
    root.mkdir(parents=True, exist_ok=True)
    with (root / "feedback.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")


def _rows(root: Path) -> list[dict]:
    try:
        lines = (root / "feedback.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    rows = []
    for line in lines:
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue  # a half-written line from a killed server
    return rows


def verdicts(root: Path, job_id: str) -> dict[str, str]:
    """``{event index: verdict}`` already given for this job."""
    return verdicts_by_job(root).get(job_id, {})


def verdicts_by_job(root: Path) -> dict[str, dict[str, str]]:
    """``{job id: {event index: verdict}}`` for every job with an answer."""
    out: dict[str, dict[str, str]] = {}
    for row in _rows(root):
        if row.get("index") is None:
            continue
        given = out.setdefault(str(row.get("job_id")), {})
        if row["verdict"] == "none":
            given.pop(str(row["index"]), None)
        else:
            given[str(row["index"])] = row["verdict"]
    return out
