"""Run the app's pose + object detectors over still images and report how they do.

Meant for datasets without boxes or keypoints (e.g. datasets/exam-dataset): the
result is judged by eye and by detection counts, not by mAP. It uses the same
models and thresholds as the web app, so what you see here is what the app sees.

Run from the project root:
    python backend/tools/test_exam_images.py
    python backend/tools/test_exam_images.py --max-per-folder 5      # quick check
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
PROJECT = BACKEND.parent
sys.path.insert(0, str(BACKEND))

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
# COCO keypoint indices (see src/geometry.py).
GROUPS = {
    "head": (0, 1, 2, 3, 4),
    "shoulders": (5, 6),
    "elbows": (7, 8),
    "wrists": (9, 10),
    "hips": (11, 12),
}
SMALL_BOX = 0.12  # box shorter than this share of the image height: keypoints are unreliable


def base_name(name: str) -> str:
    """Roboflow augmentations ("x_jpg.rf.<hash>.jpg") of one photo share the part before ".rf."."""
    return re.split(r"\.rf\.", name, maxsplit=1)[0]


def pick_samples(files: list[Path], limit: int) -> list[Path]:
    """One file per source photo, spread evenly, at most ``limit`` (0 = all)."""
    seen: set[str] = set()
    unique = []
    for f in sorted(files):
        key = base_name(f.name)
        if key not in seen:
            seen.add(key)
            unique.append(f)
    if limit <= 0 or len(unique) <= limit:
        return unique
    step = len(unique) / limit
    return [unique[int(i * step)] for i in range(limit)]


def keypoint_stats(keypoints: np.ndarray, kpt_conf: float) -> dict[str, bool | int]:
    """Which joint groups of one person are visible (every joint of the group above ``kpt_conf``)."""
    visible = keypoints[:, 2] >= kpt_conf
    stats: dict[str, bool | int] = {name: bool(visible[list(idx)].all()) for name, idx in GROUPS.items()}
    stats["visible"] = int(visible.sum())
    stats["no_wrists"] = not bool(visible[[9, 10]].any())
    return stats


def folders(root: Path) -> dict[str, list[Path]]:
    """Image files per folder that directly holds images (class folders or test/images)."""
    found: dict[str, list[Path]] = defaultdict(list)
    for f in root.rglob("*"):
        if f.is_file() and f.suffix.lower() in IMAGE_EXT:
            found[f.parent.relative_to(root).as_posix()].append(f)
    return dict(sorted(found.items()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=str(PROJECT / "datasets" / "exam-dataset" / "ExamCheatingDataset"))
    parser.add_argument("--max-per-folder", type=int, default=40)
    parser.add_argument("--out", default=str(PROJECT / "runs" / "exam_test"))
    parser.add_argument("--config", default=str(BACKEND / "config.yaml"))
    args = parser.parse_args(argv)

    root, out = Path(args.root), Path(args.out)
    if not root.is_dir():
        print(f"folder not found: {root}", file=sys.stderr)
        return 1

    import os

    os.chdir(BACKEND)  # config paths such as models/... are relative to backend/
    from app import load_config
    from server import build_pipeline
    from src.overlay import draw_phone_boxes, draw_pose

    config = load_config(args.config)
    kpt_conf = float((config.get("thresholds", {}) or {}).get("kpt_conf", 0.5))
    pipeline = build_pipeline(config)
    pipeline.detect_every_n = 1  # stills: run the object detector on every image

    rows: list[dict] = []
    seq = 0
    for folder, files in folders(root).items():
        samples = pick_samples(files, args.max_per_folder)
        (out / folder).mkdir(parents=True, exist_ok=True)
        for path in samples:
            frame = cv2.imread(str(path))
            if frame is None:
                continue
            seq += 1
            result = pipeline.process_frame(seq, frame)
            height = frame.shape[0]
            people = []
            for det in result.poses:
                stats = keypoint_stats(det.keypoints, kpt_conf)
                stats["small"] = (float(det.bbox[3] - det.bbox[1]) / height) < SMALL_BOX
                people.append(stats)
            objects = [(b.label, float(b.conf)) for b in result.phones]
            rows.append({"folder": folder, "file": path.name, "people": people, "objects": objects})
            draw_pose(frame, result.poses, kpt_conf=kpt_conf)
            draw_phone_boxes(frame, result.phones)
            cv2.imwrite(str(out / folder / path.name), frame)

    out.mkdir(parents=True, exist_ok=True)
    with open(out / "summary.csv", "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["folder", "file", "people", "avg_visible_joints", "objects"])
        for r in rows:
            visible = [p["visible"] for p in r["people"]]
            writer.writerow([
                r["folder"], r["file"], len(r["people"]),
                round(sum(visible) / len(visible), 1) if visible else "",
                "; ".join(f"{label} {conf:.2f}" for label, conf in r["objects"]),
            ])

    report(rows)
    print(f"\nannotated images and summary.csv: {out}")
    return 0


def pct(count: int, total: int) -> str:
    return f"{100 * count / total:.0f}%" if total else "-"


def report(rows: list[dict]) -> None:
    by_folder: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_folder[r["folder"]].append(r)
    for folder, items in by_folder.items():
        people = [p for r in items for p in r["people"]]
        n_img, n_ppl = len(items), len(people)
        print(f"\n== {folder}  ({n_img} images, {n_ppl} people)")
        print(f"  images with a person: {pct(sum(1 for r in items if r['people']), n_img)}"
              f"   people per image: {n_ppl / n_img:.1f}")
        if people:
            joints = "  ".join(f"{g} {pct(sum(1 for p in people if p[g]), n_ppl)}" for g in GROUPS)
            print(f"  joints visible: {joints}")
            print(f"  avg joints of 17: {sum(p['visible'] for p in people) / n_ppl:.1f}"
                  f"   no wrist visible: {pct(sum(1 for p in people if p['no_wrists']), n_ppl)}"
                  f"   small boxes: {pct(sum(1 for p in people if p['small']), n_ppl)}")
        labels = sorted({label for r in items for label, _ in r["objects"]})
        for label in labels:
            confs = [c for r in items for lb, c in r["objects"] if lb == label]
            with_obj = sum(1 for r in items if any(lb == label for lb, _ in r["objects"]))
            print(f"  {label}: in {pct(with_obj, n_img)} of images, conf {min(confs):.2f}-{max(confs):.2f}")
        weak = sorted(
            ((c, lb, r["file"]) for r in items for lb, c in r["objects"] if c < 0.25),
        )[:5]
        if weak:
            print("  weakest object detections (these flicker in video):")
            for c, lb, name in weak:
                print(f"    {lb} {c:.2f}  {name}")
        sparse = sorted(
            ((p["visible"], r["file"]) for r in items for p in r["people"]),
        )[:3]
        if sparse:
            print("  fewest visible joints: " + ", ".join(f"{n} in {name}" for n, name in sparse))


if __name__ == "__main__":
    sys.exit(main())
