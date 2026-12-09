# LiveComputerVision

Webcam pose estimation with **YOLO26n-pose**, built milestone by milestone from
[`live-computer-vision-yolo26n-pose-plan.md`](https://github.com/ultralytics/ultralytics).

**Current status: M0–M4 complete and user-verified on live camera.** M1 pose
overlay + HUD (FP16 `quantize=16`, async inference); **M2 done** (head/body
motion, hand-to-body — sustained-motion rules); **M3 done** — phone-use (`P`,
detector box associated to head/torso/wrist), talking (`T`, adaptive
mouth-cycle heuristic on face landmarks), and two-person interaction (`I`)
tags; **M4 done** — event state machine (onset/release/cooldown), CSV/JSONL
event log, snapshots + pre/post-roll clips, `REC`/`ALERT` HUD, beep/webhook
alerts. Simultaneous alerts for one track share one snapshot/clip and merge
into a single log row (e.g. `hand_to_body+phone_use`) instead of duplicating
files. Performance optimization is deferred by decision — the current version
is frozen and [`OPTIMIZATION_PLAN.md`](OPTIMIZATION_PLAN.md) is kept as
documentation only (a single inference worker handles pose + phone detector +
face per frame, with fast-start defaults so the window opens immediately
("warming up..." until the first pose result)).

---

## Requirements

- Windows, Python 3.13
- Project virtual environment in `venv\` (created from standalone Python 3.13.3;
  Anaconda/site packages are **not** visible inside it)
- Webcam
- NVIDIA GPU optional; CUDA is used automatically when available, otherwise CPU

## M0 — install

Activate the venv in every new PowerShell session (or call
`.\venv\Scripts\python.exe` directly instead of `python`):

```powershell
cd "C:\Users\VICTUS\Documents\Main\Learning AI\LiveComputerVision"
.\venv\Scripts\Activate.ps1
python --version   # should print Python 3.13.3 from .\venv\Scripts\python.exe

python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
python -m pip install ultralytics mediapipe opencv-contrib-python pyyaml python-dotenv

python -c "import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0))"

# record exact versions used by this project
python -m pip freeze > requirements.txt
```

> Tip: `where python` should list `...\LiveComputerVision\venv\Scripts\python.exe`
> first after activation. If it shows `anaconda3\python.exe`, the venv is not
> active and installs/imports will go to the wrong environment.

Weights download automatically into `models/` on first run:

- `yolo26n-pose.pt` (pose, used now)
- `yolo26n.pt` (cell-phone detection, used in M3)
- `face_landmarker.task` (MediaPipe face landmarks, used in M3)

## M1 — run

```powershell
python app.py                    # webcam 0, CUDA if available
python app.py --device cpu       # force CPU
python app.py --source clip.mp4  # run on a recorded video instead
python app.py --max-frames 100 --headless   # smoke test without a window
```

Controls: **Q** or **Esc** quits. Clicking the window's close button also exits.

What you should see:

- green bounding boxes with `#<track_id> <confidence>` labels
- a 17-keypoint skeleton (blue = left side, red = right side)
- a yellow `cell phone 0.xx` box whenever the phone detector sees a phone
  (M3; shown even before/without the `PHONE` behavior tag firing)
- behavior tags next to each track: `HEAD`/`BODY` motion (M2), `HAND` to body
  (M2), `PHONE`/`TALK` (M3), `INTERACT` pairs (M3)
- `REC` and `ALERT` indicators plus a red/orange ring when an event is being
  recorded or raised (M4)
- a HUD with FPS, inference time, active device and person count

### Useful flags

| Flag | Meaning |
|---|---|
| `--config PATH` | Use a different config file |
| `--source 0` / `--source file.mp4` | Camera index or video file |
| `--device auto\|cuda\|cpu` | Override device selection |
| `--imgsz 480` | Lower = faster, higher = more accurate |
| `--width/--height` | Requested capture resolution |
| `--max-frames N` | Stop after N frames (0 = unlimited) |
| `--headless` | No preview window |
| `--profile` | Extra timing info in the HUD |

## Configuration

Everything in `config.yaml`. All milestone sections are active; edit and
restart the app (config is loaded at startup).

Performance toggles (under `inference:`):

- `quantize: 16` — FP16 inference on CUDA (auto-disabled on CPU). Use `32` or
  `null` for full FP32 precision at lower speed. (Legacy `half: true/false`
  config keys are still accepted.)
- `async: true` — pose inference runs on a worker thread (latest-wins queue of
  1); the display loop never waits for inference and draws the most recent
  completed detections. The HUD shows the pose sequence number it is drawing
  and how many frames stale it is. Set `false` to run inference synchronously
  in the main loop (useful for A/B timing).
- `cudnn_benchmark: false` (default) — fast startup, slower steady inference.
  Set `true` for a ~1 min autotune on first use in exchange for faster steady
  state (useful for long sessions). Upfront `warmup` is also off by default so
  the camera window opens immediately ("warming up..." in the HUD until the
  first pose result lands).

### Optional future: TensorRT engines (deferred — not built in the frozen version)

These engines are intentionally **not** built in the current version (the build
downloads `tensorrt`/`onnx` into `venv\` and adds ~20–30 MB of `.engine` files).
If revisited later, the one-time build (a few minutes per model) is:

```powershell
python tools/export_engines.py
```

This writes `models/yolo26n-pose-640.engine` and `models/yolo26n-960.engine`.
`app.py` uses them automatically on CUDA when the size matches `imgsz` /
`detect_imgsz`, and falls back to `.pt` if an engine fails to load. Delete
the `.engine` files to go back. Rebuild after changing those sizes or
updating the GPU driver/TensorRT.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `ModuleNotFoundError: No module named 'cv2'` (or `torch`/`ultralytics`) | The venv is not active — run `.\venv\Scripts\Activate.ps1`, verify with `where python`, or use `.\venv\Scripts\python.exe app.py` |
| `OMP: Error #15 ... libiomp5md.dll already initialized` | Duplicate OpenMP runtime (seen under Anaconda Python, not expected in `venv\`). Workaround for that shell only: `$env:KMP_DUPLICATE_LIB_OK="TRUE"` before running Python |
| `Could not open camera index 0` | Close Zoom/Teams/browser tabs using the camera; check Windows Settings → Privacy → Camera; or try `--source 1` |
| Preview stuck at ~1 FPS, `people 0`, frames black | Camera is delivering black frames (`mean 0`): remove the privacy cover/shutter, allow camera access in Windows Settings → Privacy → Camera, close other camera apps, and add light — auto-exposure in darkness can also drop a webcam to very low FPS |
| First launch takes minutes before the first frame | CUDA/cuDNN autotuning on first inference in a new process. Default `inference.cudnn_benchmark: false` avoids the long autotune (steady inference is a bit slower); set it to `true` for a ~1 min autotune and faster steady state on long sessions. Exporting ONNX weights avoids autotune entirely (see `OPTIMIZATION_PLAN.md` O3) |
| Slow on CPU / low FPS | `python app.py --device cpu --imgsz 480`; close other GPU apps |
| `CUDA out of memory` | `--imgsz 480` or `--device cpu` (nano models need little VRAM) |
| Weights download fails | Check internet; ultralytics fetches from GitHub releases |
| Wrong camera rotation/mirror | The preview is unmirrored by design; mirroring is a display option for later |

## Layout

```
app.py            CLI + main loop (pipeline results, M2–M4 behaviors, events/recording)
src/device.py     CUDA/CPU selection
src/capture.py    threaded latest-frame reader
src/models.py     YOLO pose/detect wrappers, MediaPipe face engine
src/pipeline.py   single inference worker: pose + phone + face per frame (O2)
src/tracking.py   per-track timestamped pose/face/phone history (M2–M3)
src/geometry.py   pure keypoint geometry helpers, MAR, head crop (M2–M3)
src/behaviors/    rules: head/body motion, hand-to-body (M2); phone, talking, interaction (M3)
src/events.py     onset/release/cooldown event state machine (M4)
src/logger.py     events.csv + events.jsonl logging (M4)
src/recorder.py   snapshots + pre/post-roll clips, background writer (M4)
src/alerts.py     beep + optional Telegram/Discord webhooks (.env) (M4)
src/overlay.py    skeleton, boxes, behavior tags, HUD, FPS meter
config.yaml       thresholds and toggles
requirements.txt  frozen venv versions (pip freeze)
venv/             project virtual environment (gitignored)
tests/            synthetic-keypoint unit tests (unittest, stdlib only)
tools/benchmark.py  O0 capture/infer/app benchmarks (see OPTIMIZATION_PLAN.md)
models/           downloaded weights (gitignored)
events/           logs, snapshots, clips (created in M4)
```
