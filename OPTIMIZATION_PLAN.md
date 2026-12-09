# Optimization Plan — LiveComputerVision

Date: 2026-12-08 · Status: **O1/O2 implemented; O3+ deferred by user decision (2026-12-09) — current version frozen, this plan kept as documentation**
Rule for execution: the assistant edits code and hands over terminal commands;
the user runs them in the venv and pastes results back. No change is kept
unless its benchmark row improves without breaking the behavior checklist.

## 1. Measured baseline (from this machine, RTX 3050 Laptop 4 GB)

| Bottleneck | Measured evidence |
|---|---|
| Camera delivery | 720p DSHOW delivered ~1 FPS black frames in the early test (privacy/darkness). Capture resolution/format was never re-benchmarked with a working feed. |
| cuDNN autotune | `cudnn.benchmark=True` (`src/device.py`): warmup 116–137 s per process launch; first `track()` inference took another ~30–150 s before the first result. |
| Steady inference, benchmark OFF | Static 720p frame, imgsz 640: FP32 median **424 ms** → FP16 (`quantize=16`) **102 ms** (~4.2×). |
| Steady inference, benchmark ON | FP32 in-app: ~70–110 ms/frame. FP16 steady-state was never sampled (first-inference autotune outlasted the test window). |
| Threading | Pose runs on the async worker, but the **phone detector (960px) and face landmarks run synchronously on the main/display thread** — concurrent CUDA calls from 2 threads, and display hitches on detector frames. |
| Capture/preprocess | Camera 1280×720 is letterboxed down to 640×640 by the predictor every frame; frame copies at capture-read and async-submit. |
| Redundant work | `evaluate_behaviors` runs after the pose update **and again** after cadence passes; shoulder-width/centers are recomputed per rule per sample; `_parse_pose` does separate GPU→CPU copies for boxes/conf/ids/keypoints; HUD copies the full frame to draw a small panel. |

Target (end-to-end, working camera): **display 30 FPS, pose inference ≤33 ms
median, pose-result age ≤2 frames, startup-to-first-result ≤15 s** (warm),
with M2/M3 tags still firing on the live checklist (§6).

## 2. Phase O0 — Measure first (no behavior changes)

Add `tools/benchmark.py` (assistant-written, user-run) with subcommands:

1. `capture` — delivered FPS for: 1280×720 MJPG, 640×480 MJPG, 640×480 default
   codec (DSHOW). Pick the capture mode in §3 from this table.
2. `infer` — static-frame pose inference matrix: {FP32, FP16} × {benchmark
   on/off} × {imgsz 640, 480}, `predict` vs `track`, 15 iterations after
   warmup; report first-inference time and median/p95 steady times.
3. `app` — runs the existing app headless for N frames and prints the HUD
   counters already logged (`infer`, `pose_seq`, `dropped`).

Gate: baseline table filled in `OPTIMIZATION_PLAN.md` results section before
any optimization lands. Estimated effort: S.

## 3. Phase O1 — Quick wins (low risk, config + small edits)

| # | Change | Where | Expected effect |
|---|---|---|---|
| 1 | Capture 640×480 (from O0 capture winner) instead of 1280×720 | `config.yaml` camera | Less decode + letterbox cost; camera more likely true 30 FPS |
| 2 | Pose imgsz 480 if O0 shows ≥1.5× gain with acceptable keypoint quality | `config.yaml` | ~1.5–1.8× inference |
| 3 | Move phone detector **and** face passes onto the inference worker (see O2) — interim: cap face to 1 track (`max_face_tracks: 1`) and detector cadence from O0 timings | `app.py`, config | Removes display-thread hitches |
| 4 | Evaluate behaviors **once** per processed result (after cadence samples are added), not twice | `app.py` | Halves rule-evaluation CPU |
| 5 | Cache per-sample features (scale, head/torso centers, yaw) computed once in `TrackManager.update`; behaviors/pairs read the cache | `src/tracking.py`, `src/geometry.py`, behaviors | Removes repeated geometry recomputation |
| 6 | `_parse_pose`: single stacked GPU→CPU transfer, then split | `src/models.py` | Fewer sync/copy stalls |
| 7 | HUD draws only the panel ROI instead of copying the full frame | `src/overlay.py` | A few ms/frame at 720p |
| 8 | Config toggle `inference.cudnn_benchmark` (default on) so short sessions can trade steady speed for fast startup | `src/device.py`, config | Startup-time control; decision from O0 numbers |

Gate: unit tests pass; live checklist (§6) unchanged; startup + steady numbers
recorded vs baseline.

## 4. Phase O2 — Single inference pipeline worker (structural)

One worker thread owns **all** models (pose, detector, face) — no concurrent
CUDA calls from the main thread. Per submitted (latest) frame it runs, in order:

1. Pose tracking (every processed frame).
2. Phone detection every `detect_every_n` **processed** frames.
3. Face landmarks round-robin over tracks, capped at `face_hz`, only for the
   largest `max_face_tracks` persons.

It publishes one timestamped bundle per processed frame
`(seq, submitted_at, finished_at, poses, phones, faces)`; the main thread
only associates, updates tracks, evaluates rules, and renders. Latest-wins
queue of 1 stays. Add **adaptive load-shedding**: if EMA inference time
exceeds budget, the worker automatically drops pose to every 2nd/3rd frame,
then lowers detector/face cadence — but never below the M3 minimum sample
needs (face ≥6 scored samples/3 s for talking; phone ≥3 near/1.5 s).

Gate: HUD `stale` frames and `dropped` counts stable; display FPS = camera
FPS even while inference runs; checklist (§6) still fires.

## 5. Phase O3 — Runtime/export optimization (biggest gain)

1. Export pose + detector to **TensorRT FP16** (`format="engine"`, warmed with
   the production imgsz); keep `.pt` as fallback via config
   (`inference.model_pose_engine`, `model_detect_engine` auto-detected by
   suffix). ONNX FP16 is the fallback if engine build/load misbehaves.
   Expected: inference ~100 ms → ~10–20 ms end-to-end; **eliminates the
   per-launch cuDNN autotune** (engines are prebuilt), solving the 2-minute
   startup as a side effect.
2. Investigate persistent-predictor reuse vs `model.track()` per call
   (measure predictor-construction overhead in O0 `track` vs `predict` rows);
   adopt only if O0 shows it matters.
3. Re-tune detector imgsz under the engine (960 FP16 may now be affordable;
   verify phone recall on the checklist).

Gate: ≥2× steady-inference gain vs O1, startup-to-first-result ≤15 s warm,
checklist accuracy visually unchanged. Rollback = config points back to `.pt`.

## 6. Phase O4 — Behavior-path tuning (only if still short)

- Face: default `face_hz` 15 → 10 if talking still fires reliably (checklist);
  `max_face_tracks: 1`.
- HAND false-positives from relaxed arms: `hand_to_body` threshold
  0.35 → 0.20, or exclude same-side hip target (decide from live false-tag rate).
- Interaction/phone thresholds re-tuned only from recorded live failures,
  one variable at a time, recorded in the results table.

## 7. Verification checklist (every phase)

Unit: `python -m unittest discover -s tests -v` (40 tests, last verified passing).
Live (working camera): head shake → `HEAD`; walk/move → `BODY`; hand to chest
1 s → `HAND`; phone in hand near face 2 s → `PHONE`; talk to camera → `TALK`;
two people side-on facing each other → `INTERACT`. Plus the phase's benchmark
row: startup-to-first-result, inference median/p95, display FPS, stale frames.

## 8. Risks

- FP16/TensorRT can shave keypoint/phone accuracy — checklist gates every step.
- 4 GB VRAM: two FP16 engines + MediaPipe must fit alongside the CUDA context;
  measure with `nvidia-smi` if OOM appears (fallback: ONNX, or detector CPU).
- Adaptive dropping can starve talking/phone sustain windows — minimum sample
  rates in O2 are hard floors, not targets.
- Engine build is a one-time multi-minute cost on first export; do it as a
  user-run command with output pasted back, not inside the live app.

## 9. Order of work

O0 measure → O1 quick wins → re-measure → O2 pipeline worker → re-measure →
O3 TensorRT → re-measure → O4 tuning only if targets (§1) still unmet.
Stop as soon as targets are met; remove/skip later phases.

## 10. Results (fill from `tools/benchmark.py` runs)

Baseline already measured before this plan existed:

| Measurement | Value |
|---|---|
| Static-frame infer, benchmark OFF, FP32, imgsz 640 | median 423.8 ms (first 44.5 s) |
| Static-frame infer, benchmark OFF, FP16, imgsz 640 | median 101.9 ms (first 25.7 s) |
| In-app FP32, benchmark ON, imgsz 640, 720p capture | ~70–110 ms/frame steady; warmup 116–137 s/launch |
| Camera, black frames | DSHOW 720p/480p ≈ 1 FPS; MSMF/default 0 FPS |

To fill (run in venv, paste output back):

| Benchmark | Result |
|---|---|
| `capture` (per-mode delivered FPS + frame mean) | TBD |
| `infer` default (640, track, FP32/FP16 × benchmark off/on) | TBD |
| `infer --imgsz 480 --modes track,predict` | TBD |
| `app --profile` live run (2026-12-08 log) | warmup 57 s (FP16, benchmark on); display ~15 FPS (camera seq ~15/s at 720p); pose infer mostly 30–60 ms; dropped frames only during startup |
| O1 quick wins (single evaluate/frame, HUD ROI blend, single-sync parse, `cudnn_benchmark` toggle) | Implemented; awaiting user re-run to compare vs the row above |
| O2 pipeline worker live run (2026-12-08 log) | Display steady ~15 FPS (no detector-induced drops), pose infer mostly 21–72 ms after catch-up; **but first pipeline result took ~92 s** (unwarmed `track()` + 960px detector autotune inside the worker). Fix attempted: warm up everything upfront — **rejected by user**: serial warmups made launch-to-detection several minutes. |
| Startup mitigation (default now) | `cudnn_benchmark: false` + `warmup: false`: window opens after model load (~15 s), HUD shows `warming up...`, first pose result pays heuristic kernel load in the worker (expected tens of seconds, not minutes). Steady inference slower (~100 ms FP16 static) — async display stays at camera rate regardless. |
| O3 fast path | Export pose+detector to ONNX FP16 (no cuDNN autotune; precision baked into artifact, `quantize` auto-disabled for `.onnx/.engine` weights in code). TensorRT remains the later alternative. |
| Decision (2026-12-09) | User chose to stay on the current version (.pt FP16, `cudnn_benchmark: false`, `warmup: false`, single pipeline worker). TensorRT engines not built (extra venv/download storage); O3/O4 and the remaining O0 benchmarks are deferred until revisited. This plan is kept for documentation only — no further optimisation work planned. |
