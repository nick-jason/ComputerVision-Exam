"""Merge the three Roboflow exports in datasets/ into datasets/devices/.

Classes: 0 cell phone, 1 earbuds, 2 smartwatch (see PANDUAN_TRAINING.md).
Source folders are only read, never changed. datasets/devices/images and
labels are emptied first, so rerunning gives the same result.

Run from the project root:
    python backend/tools/merge_datasets.py
"""

from __future__ import annotations

import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[2]
DATASETS = ROOT / "datasets"
OUT = DATASETS / "devices"
NAMES = {0: "cell phone", 1: "earbuds", 2: "smartwatch"}

# folder -> (file prefix, {source class id: new class id}); other classes are dropped.
SOURCES = {
    "phone.v1i.yolo26": ("phone_", {0: 0}),
    # 3 Left_Earbud, 4 Right_Earbud. Case, empty slot and hand are not labelled.
    "earbud detect.v1i.yolo26": ("earbuds_", {3: 1, 4: 1}),
    "smartwatch detection.v1i.yolo26": ("watch_", {0: 2}),
}
SPLITS = {"train": "train", "valid": "val", "test": "test"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def remap_line(line: str, mapping: dict[int, int]) -> Optional[str]:
    """One YOLO label line -> a box line with the new class id, or None to drop it.

    A polygon line (class + more than 4 coordinates) becomes its bounding box.
    """
    parts = line.split()
    if len(parts) < 5:
        return None
    new_class = mapping.get(int(float(parts[0])))
    if new_class is None:
        return None
    nums = [float(v) for v in parts[1:]]
    if len(nums) == 4:
        cx, cy, w, h = nums
    else:
        xs, ys = nums[0::2], nums[1::2]
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        w, h = max(xs) - min(xs), max(ys) - min(ys)
    return f"{new_class} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}"


def own_split(folder_name: str) -> str:
    """Own webcam recordings are split per video: names ending in _val are validation."""
    return "val" if folder_name.endswith("_val") else "train"


def _copy(image: Path, label: Path, prefix: str, mapping: dict[int, int], split: str, stats: Counter) -> None:
    (OUT / "images" / split).mkdir(parents=True, exist_ok=True)
    (OUT / "labels" / split).mkdir(parents=True, exist_ok=True)
    lines = label.read_text(encoding="utf-8").splitlines() if label.exists() else []
    kept = [r for r in (remap_line(ln, mapping) for ln in lines) if r]
    name = prefix + image.name
    shutil.copy2(image, OUT / "images" / split / name)
    (OUT / "labels" / split / (Path(name).stem + ".txt")).write_text(
        "\n".join(kept) + ("\n" if kept else ""), encoding="utf-8"
    )
    stats[(split, "images")] += 1
    for row in kept:
        stats[(split, NAMES[int(row.split()[0])])] += 1


def merge() -> Counter:
    for sub in ("images", "labels"):
        shutil.rmtree(OUT / sub, ignore_errors=True)
    stats: Counter = Counter()
    for folder, (prefix, mapping) in SOURCES.items():
        src = DATASETS / folder
        if not src.is_dir():
            print(f"skip (not found): {folder}")
            continue
        for src_split, split in SPLITS.items():
            image_dir = src / src_split / "images"
            if not image_dir.is_dir():
                continue
            for image in sorted(image_dir.iterdir()):
                if image.suffix.lower() in IMAGE_EXT:
                    label = src / src_split / "labels" / (image.stem + ".txt")
                    _copy(image, label, prefix, mapping, split, stats)
    # Own webcam recordings (tools/own_data.py): datasets/own/<video>/{images,labels}, class ids already final.
    identity = {i: i for i in NAMES}
    own_root = DATASETS / "own"
    for video in sorted(p for p in own_root.iterdir() if p.is_dir()) if own_root.is_dir() else []:
        for image in sorted((video / "images").glob("*")):
            if image.suffix.lower() in IMAGE_EXT:
                label = video / "labels" / (image.stem + ".txt")
                _copy(image, label, f"own_{video.name}_", identity, own_split(video.name), stats)
    names = "\n".join(f"  {i}: {n}" for i, n in NAMES.items())
    (OUT / "data.yaml").write_text(
        f"path: {OUT.as_posix()}\ntrain: images/train\nval: images/val\ntest: images/test\n\nnames:\n{names}\n",
        encoding="utf-8",
    )
    return stats


def main() -> int:
    stats = merge()
    for split in SPLITS.values():
        row = ", ".join(f"{n}={stats[(split, n)]}" for n in NAMES.values())
        print(f"{split:5} images={stats[(split, 'images')]}  boxes: {row}")
    print(f"written to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
