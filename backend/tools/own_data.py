"""Turn your own webcam videos into labelled training data (cell phone / earbuds / smartwatch).

  extract  : save one frame every N seconds from a video
  pick     : copy one image per source photo from a folder of images (e.g. exam-dataset)
  prelabel : run the current model on those frames and write YOLO label files,
             to be corrected in CVAT / Label Studio / Roboflow

Run from the project root, for example:
    python backend/tools/own_data.py extract datasets/own_raw/session1.mp4 --every 0.5
    python backend/tools/own_data.py prelabel datasets/own/session1

Folders of a video that should be validation data must end in _val
(e.g. session2_val); merge_datasets.py reads datasets/own/*.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT / "backend"))  # so "tools.*" imports work when run as a script
NAMES = ("cell phone", "earbuds", "smartwatch")  # class ids 0, 1, 2 of datasets/devices
DEFAULT_MODEL = PROJECT / "runs" / "detect" / "devices_960b" / "weights" / "best.pt"


def frame_indices(fps: float, total: int, every_s: float) -> list[int]:
    """Frame numbers to keep: one every ``every_s`` seconds."""
    step = max(1, int(round(fps * every_s)))
    return list(range(0, max(0, total), step))


def to_yolo_line(cls: int, xyxy, width: int, height: int) -> str:
    """Pixel box -> "class cx cy w h" (0-1), clipped to the image."""
    x1, y1, x2, y2 = (float(v) for v in xyxy)
    x1, x2 = max(0.0, min(x1, width)), max(0.0, min(x2, width))
    y1, y2 = max(0.0, min(y1, height)), max(0.0, min(y2, height))
    return (
        f"{cls} {(x1 + x2) / 2 / width:.6f} {(y1 + y2) / 2 / height:.6f} "
        f"{(x2 - x1) / width:.6f} {(y2 - y1) / height:.6f}"
    )


def extract(args: argparse.Namespace) -> int:
    import cv2

    video = Path(args.video)
    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        print(f"could not open video: {video}", file=sys.stderr)
        return 1
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0) or 30.0
    total = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    out = Path(args.out) if args.out else PROJECT / "datasets" / "own" / video.stem
    (out / "images").mkdir(parents=True, exist_ok=True)
    keep = set(frame_indices(fps, total, args.every))
    saved = index = 0
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        if index in keep:
            cv2.imwrite(str(out / "images" / f"{video.stem}_{index:06d}.jpg"), frame)
            saved += 1
        index += 1
    capture.release()
    print(f"saved {saved} frames to {out / 'images'}")
    return 0


def pick(args: argparse.Namespace) -> int:
    import shutil

    from tools.test_exam_images import IMAGE_EXT, pick_samples

    src = Path(args.src)
    files = [f for f in src.rglob("*") if f.is_file() and f.suffix.lower() in IMAGE_EXT]
    chosen = pick_samples(files, args.limit)
    if not chosen:
        print(f"no images in {src}", file=sys.stderr)
        return 1
    out = Path(args.out) / "images"
    out.mkdir(parents=True, exist_ok=True)
    for f in chosen:
        # the parent folder name keeps files of different class folders apart
        shutil.copy2(f, out / f"{f.parent.name}_{f.name}")
    print(f"copied {len(chosen)} images (one per source photo) to {out}")
    return 0


def prelabel(args: argparse.Namespace) -> int:
    import cv2
    from ultralytics import YOLO

    folder = Path(args.dir)
    images = sorted(p for p in (folder / "images").glob("*") if p.suffix.lower() in {".jpg", ".jpeg", ".png"})
    if not images:
        print(f"no images in {folder / 'images'}", file=sys.stderr)
        return 1
    model = YOLO(args.model)
    ids = {int(i): NAMES.index(str(n)) for i, n in model.names.items() if str(n) in NAMES}
    (folder / "labels").mkdir(exist_ok=True)
    (folder / "classes.txt").write_text("\n".join(NAMES) + "\n", encoding="utf-8")
    boxes = empty = 0
    for image in images:
        frame = cv2.imread(str(image))
        if frame is None:
            continue
        height, width = frame.shape[:2]
        result = model.predict(frame, imgsz=args.imgsz, conf=args.conf, verbose=False)[0]
        lines = [
            to_yolo_line(ids[int(c)], xyxy, width, height)
            for c, xyxy in zip(result.boxes.cls.tolist(), result.boxes.xyxy.tolist())
            if int(c) in ids
        ]
        (folder / "labels" / (image.stem + ".txt")).write_text(
            "\n".join(lines) + ("\n" if lines else ""), encoding="utf-8"
        )
        boxes += len(lines)
        empty += not lines
    print(f"{len(images)} images, {boxes} boxes, {empty} images with no box (check these: negatives or misses?)")
    print(f"labels written to {folder / 'labels'}; fix them in CVAT / Label Studio / Roboflow")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("extract", help="save frames from a video")
    p.add_argument("video")
    p.add_argument("--every", type=float, default=0.5, help="seconds between frames")
    p.add_argument("--out", default="", help="default: datasets/own/<video name>")
    p.set_defaults(func=extract)
    p = sub.add_parser("pick", help="copy one image per source photo from a folder of images")
    p.add_argument("src")
    p.add_argument("--out", default=str(PROJECT / "datasets" / "own" / "exam"))
    p.add_argument("--limit", type=int, default=150)
    p.set_defaults(func=pick)
    p = sub.add_parser("prelabel", help="write YOLO labels from the current model")
    p.add_argument("dir", help="datasets/own/<name> (holds images/)")
    p.add_argument("--model", default=str(DEFAULT_MODEL))
    p.add_argument("--conf", type=float, default=0.15)
    p.add_argument("--imgsz", type=int, default=960)
    p.set_defaults(func=prelabel)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
