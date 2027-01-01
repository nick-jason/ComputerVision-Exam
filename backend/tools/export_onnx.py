"""One-time ONNX export of the pose and phone models.

Builds models/<stem>-<imgsz>-fp16.onnx (or -fp32.onnx with --fp32) for the
imgsz values in config.yaml; app.py picks them up automatically
(src/models.py onnx_path; delete an .onnx file to go back to .pt).
Export needs the `onnx` package; running FP16 ONNX on NVIDIA needs a
compatible `onnxruntime-gpu` (see README). Rerun after changing
imgsz/detect_imgsz.

Usage (in the venv):
    python tools/export_onnx.py
    python tools/export_onnx.py --only pose
    python tools/export_onnx.py --fp32          # CPU/compat fallback export
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import load_config  # noqa: E402
from src.models import ensure_weights, onnx_target  # noqa: E402


def export(weights: str, imgsz: int, half: bool = True) -> None:
    path = Path(weights)
    if path.suffix.lower() != ".pt":
        print(f"[export] skipping {weights}: ONNX export starts from .pt weights")
        return
    from ultralytics import YOLO

    weights = ensure_weights(weights)
    target = onnx_target(weights, imgsz, half=half)
    label = "FP16" if half else "FP32"
    print(f"[export] {weights} -> {target} (imgsz {imgsz}, {label})...", flush=True)
    started = time.perf_counter()
    built = YOLO(weights).export(
        format="onnx", imgsz=imgsz, half=half, dynamic=False, simplify=True
    )
    Path(built).replace(target)
    print(f"[export] done in {time.perf_counter() - started:.0f} s: {target}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=str(ROOT / "config.yaml"))
    parser.add_argument("--only", choices=("pose", "detect"), default=None)
    parser.add_argument("--fp32", action="store_true", help="export FP32 instead of FP16")
    args = parser.parse_args()

    half = not args.fp32
    if half:
        import torch

        if not torch.cuda.is_available():
            print(
                "[export] warning: no CUDA visible; FP16 ONNX export may fail "
                "or be slow. Rerun with --fp32 for a CPU/compat export.",
                file=sys.stderr,
            )

    inference = load_config(args.config)["inference"]
    if args.only in (None, "pose"):
        export(inference.get("model_pose", "models/yolo26n-pose.pt"), int(inference.get("imgsz", 640)), half=half)
    if args.only in (None, "detect"):
        export(inference.get("model_detect", "models/yolo26n.pt"), int(inference.get("detect_imgsz", 960)), half=half)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
