"""O0 baseline benchmarks for LiveComputerVision (see OPTIMIZATION_PLAN.md).

Run from the project root in the activated venv:
    python tools/benchmark.py capture
    python tools/benchmark.py infer
    python tools/benchmark.py infer --imgsz 480 --modes track,predict
    python tools/benchmark.py app --frames 120

Nothing here changes app behavior; it only measures.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _list(value: str) -> list[str]:
    return [item.strip().lower() for item in str(value).split(",") if item.strip()]


# --------------------------------------------------------------------- capture


def bench_capture(args: argparse.Namespace) -> int:
    import cv2

    modes = [
        ("DSHOW 1280x720 MJPG", 1280, 720, "MJPG"),
        ("DSHOW 640x480 MJPG", 640, 480, "MJPG"),
        ("DSHOW 1280x720 default-codec", 1280, 720, None),
        ("DSHOW 640x480 default-codec", 640, 480, None),
    ]
    print(f"capture benchmark: {args.seconds:g}s per mode, source={args.source}")
    for label, width, height, fourcc in modes:
        cap = cv2.VideoCapture(args.source, cv2.CAP_DSHOW)
        if not cap.isOpened():
            print(f"{label}: FAILED to open")
            cap.release()
            continue
        if fourcc:
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*fourcc))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        cap.set(cv2.CAP_PROP_FPS, 30)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        actual_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        actual_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        actual_fps = float(cap.get(cv2.CAP_PROP_FPS))
        code = int(cap.get(cv2.CAP_PROP_FOURCC))
        fourcc_str = "".join(chr((code >> (8 * i)) & 0xFF) for i in range(4))

        started = time.perf_counter()
        deadline = started + float(args.seconds)
        count = 0
        last_mean: float | None = None
        while time.perf_counter() < deadline:
            ok, frame = cap.read()
            if ok and frame is not None:
                count += 1
                last_mean = float(frame.mean())
        elapsed = time.perf_counter() - started
        mean_str = f"{last_mean:.1f}" if last_mean is not None else "n/a"
        print(
            f"{label}: actual {actual_w}x{actual_h}@{actual_fps:.1f} "
            f"fourcc={fourcc_str!r} frames={count} fps={count / elapsed:.1f} "
            f"last_frame_mean={mean_str}",
            flush=True,
        )
        cap.release()
        time.sleep(0.5)
    return 0


# ----------------------------------------------------------------------- infer


def bench_infer(args: argparse.Namespace) -> int:
    import torch

    from src.device import resolve_device
    from src.models import PoseEngine

    device = resolve_device(args.device)
    quantize_values = {
        "fp32": None,
        "fp16": 16,
        "16": 16,
        "32": None,
        "none": None,
    }
    benchmarks = _list(args.benchmark)
    quantizes = _list(args.quantize)
    imgszs = [int(v) for v in str(args.imgsz).split(",") if v.strip()]
    modes = _list(args.modes)

    for bench in benchmarks:
        if bench not in ("on", "off"):
            raise SystemExit(f"invalid --benchmark value: {bench} (use on/off)")
    for q in quantizes:
        if q not in quantize_values:
            raise SystemExit(f"invalid --quantize value: {q} (use fp32/fp16)")
    for mode in modes:
        if mode not in ("track", "predict"):
            raise SystemExit(f"invalid --modes value: {mode} (use track/predict)")

    print(f"infer benchmark: device={device} warmup={args.warmup} iters={args.iters}")
    print("loading pose engine once; settings are flipped between phases...")
    engine = PoseEngine(
        weights=args.weights, device=device, imgsz=imgszs[0], quantize=None
    )
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)

    def run_once(mode: str) -> int:
        if mode == "track":
            return len(engine.infer(frame))
        results = engine.model.predict(
            frame,
            imgsz=engine.imgsz,
            device=engine.device,
            quantize=engine.quantize,
            verbose=False,
        )
        return len(results[0].boxes) if results and results[0].boxes is not None else 0

    print("benchmark quantize imgsz mode | warmup_s first_ms median_ms p95_ms detections")
    for bench in benchmarks:
        torch.backends.cudnn.benchmark = bench == "on"
        for q_label in quantizes:
            engine.quantize = quantize_values[q_label]
            engine.half = engine.quantize in (16, "fp16")
            for imgsz in imgszs:
                engine.imgsz = int(imgsz)
                for mode in modes:
                    warm_started = time.perf_counter()
                    for _ in range(int(args.warmup)):
                        run_once(mode)
                    warmup_s = time.perf_counter() - warm_started

                    times: list[float] = []
                    detections = 0
                    for _ in range(int(args.iters)):
                        started = time.perf_counter()
                        detections = run_once(mode)
                        times.append((time.perf_counter() - started) * 1000.0)

                    print(
                        f"{bench:<9} {q_label:<8} {imgsz:<5} {mode:<7} | "
                        f"{warmup_s:8.1f} {times[0]:9.1f} {float(np.median(times)):9.1f} "
                        f"{float(np.percentile(times, 95)):8.1f} {detections}",
                        flush=True,
                    )
    return 0


# ------------------------------------------------------------------------- app


def bench_app(args: argparse.Namespace) -> int:
    cmd = [
        sys.executable,
        "-u",
        "app.py",
        "--max-frames",
        str(int(args.frames)),
        "--headless",
    ]
    if args.imgsz:
        cmd += ["--imgsz", str(int(args.imgsz))]
    if args.width:
        cmd += ["--width", str(int(args.width))]
    if args.height:
        cmd += ["--height", str(int(args.height))]
    if args.device != "auto":
        cmd += ["--device", args.device]

    print("+ " + " ".join(cmd), flush=True)
    started = time.perf_counter()
    returncode = subprocess.run(cmd).returncode
    elapsed = time.perf_counter() - started
    print(
        f"[benchmark] app exit={returncode} elapsed={elapsed:.1f}s "
        f"(read fps/infer/pose_seq lines above)",
        flush=True,
    )
    return int(returncode)


# ------------------------------------------------------------------------ main


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="LiveComputerVision O0 benchmarks")
    sub = parser.add_subparsers(dest="command", required=True)

    p_capture = sub.add_parser("capture", help="measure delivered camera FPS per mode")
    p_capture.add_argument("--source", type=int, default=0)
    p_capture.add_argument("--seconds", type=float, default=5.0)
    p_capture.set_defaults(func=bench_capture)

    p_infer = sub.add_parser("infer", help="measure static-frame pose inference")
    p_infer.add_argument("--device", default="auto")
    p_infer.add_argument("--weights", default="models/yolo26n-pose.pt")
    p_infer.add_argument("--imgsz", default="640", help="comma list, e.g. 640,480")
    p_infer.add_argument("--modes", default="track", help="comma list: track,predict")
    p_infer.add_argument("--quantize", default="fp32,fp16")
    p_infer.add_argument("--benchmark", default="off,on", help="cudnn benchmark: off,on")
    p_infer.add_argument("--warmup", type=int, default=3)
    p_infer.add_argument("--iters", type=int, default=15)
    p_infer.set_defaults(func=bench_infer)

    p_app = sub.add_parser("app", help="run app.py headless and time it")
    p_app.add_argument("--frames", type=int, default=120)
    p_app.add_argument("--imgsz", type=int, default=0)
    p_app.add_argument("--width", type=int, default=0)
    p_app.add_argument("--height", type=int, default=0)
    p_app.add_argument("--device", default="auto")
    p_app.set_defaults(func=bench_app)

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
