"""One-time TensorRT FP16 export of the pose and phone models (O3).

Builds models/<stem>-<imgsz>.engine for the imgsz values in config.yaml;
app.py picks them up automatically on CUDA (delete an engine to go back
to .pt). Building takes a few minutes per model; rerun after changing
imgsz/detect_imgsz, or after a GPU driver/TensorRT upgrade.

Usage (in the venv):
    python tools/export_engines.py
    python tools/export_engines.py --only pose
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import load_config  # noqa: E402
from src.models import ensure_weights  # noqa: E402


def export(weights: str, imgsz: int) -> None:
    from ultralytics import YOLO

    weights = ensure_weights(weights)
    target = Path(weights).with_name(f"{Path(weights).stem}-{imgsz}.engine")
    print(f"[export] {weights} -> {target} (imgsz {imgsz}, FP16)...", flush=True)
    started = time.perf_counter()
    built = YOLO(weights).export(format="engine", imgsz=imgsz, quantize=16, device=0)
    Path(built).replace(target)
    print(f"[export] done in {time.perf_counter() - started:.0f} s: {target}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=str(ROOT / "config.yaml"))
    parser.add_argument("--only", choices=("pose", "detect"), default=None)
    args = parser.parse_args()

    import torch

    if not torch.cuda.is_available():
        print("[export] CUDA not available; TensorRT engines need an NVIDIA GPU.", file=sys.stderr)
        return 1

    inference = load_config(args.config)["inference"]
    if args.only in (None, "pose"):
        export(inference.get("model_pose", "models/yolo26n-pose.pt"), int(inference.get("imgsz", 640)))
    if args.only in (None, "detect"):
        export(inference.get("model_detect", "models/yolo26n.pt"), int(inference.get("detect_imgsz", 960)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
