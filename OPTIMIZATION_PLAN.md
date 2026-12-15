# Optimization Plan — ONNX Runtime Path (public-friendly)

Date: 2026-12-15  
Status: **Implemented and validated on target hardware** (2026-12-15): ONNX FP16 on GPU, pose infer ~41 ms live on RTX 3050 Laptop. Startup/benchmark-suite numbers still TBD (results table below).

## Decision
- **Default/fallback:** `.pt` FP16 (most compatible).
- **Recommended optimization (public):** ONNX FP16 (`.onnx`) for pose + phone detector — portable, opt-in.
- **Advanced/local only:** TensorRT FP16 engine (`.engine`) on a controlled NVIDIA machine (`tools/export_engines.py`). Fastest locally, but machine/driver-specific; not the public default.

Rationale: ONNX is portable and easier for public users to run; TensorRT usually wins on speed but must be built per GPU/driver/TensorRT stack.

## What ONNX gives / does not give
- **Gives:** portable optimized artifact; potentially lower inference overhead; fixed export settings (imgsz/FP16) baked in; rollback = delete the `.onnx` files.
- **Does not give:** no behavior-rule accuracy improvement (rules are Python); no capture/overlay/logging/network gains; no guaranteed speedup over tuned `.pt` FP16 on every machine; FP16 can slightly change detections (validate PHONE/TALK).

## Selection order (implemented)
1. Explicit non-`.pt` config path (used as-is).
2. TensorRT `<stem>-<imgsz>.engine` on CUDA (existing).
3. ONNX (portable): `<stem>-<imgsz>-fp16.onnx`, else `<stem>-<imgsz>-fp32.onnx` (`src/models.py: onnx_path/onnx_target`, used by `app.py: _load_model`, which also serves `server.py`).
4. Configured `.pt` fallback.
Each artifact is warmed up at load; a broken one falls back instead of killing the worker. Wrong `imgsz` → ignored (falls through).

## Implemented
- `src/models.py`: `onnx_target(weights, imgsz, half=True)`, `onnx_path(weights, imgsz)` (FP16 preferred, FP32 fallback, `.pt` inputs only). Exported artifacts already skip `quantize` in the engine wrappers.
- `app.py`: `_load_model` tries TensorRT → ONNX → `.pt` with per-artifact fallback + warmup.
- `tools/export_onnx.py`: exports pose (`inference.imgsz`) and detector (`inference.detect_imgsz`) via Ultralytics `format="onnx"`, `dynamic=False`, `simplify=True`; `--fp32` for CPU/compat; `--only pose|detect`; skips non-`.pt` config weights.
- `config.yaml` / `README.md`: documented auto-detect names, opt-in story, and rollback.
- Tests: `tests/test_pipeline.py` — `TestOnnxPath` (imgsz match, FP16>FP32, naming) and `TestLoadModelOptimization` (ONNX preferred, broken ONNX → `.pt`, engine > ONNX on CUDA).

Not added to `requirements.txt` on purpose: GPU runtime (`onnxruntime-gpu`) is machine-specific. Install manually (see commands).

## Commands to finish on target hardware (venv, not conda)

```powershell
.\venv\Scripts\Activate.ps1
python -m unittest discover -s tests -v
python tools/benchmark.py infer --imgsz 640 --modes track --quantize fp16,fp32 --benchmark off --warmup 1 --iters 15

python -m pip install onnx onnxruntime-gpu
python tools/export_onnx.py
python tools/benchmark.py infer --imgsz 640 --modes track --quantize fp16 --benchmark off --warmup 1 --iters 15
python tools/benchmark.py app --frames 120 --profile
python app.py --profile
```

## Validation checklist
- [ ] `python -m unittest discover -s tests -v` green.
- [ ] Infer median/p95 and first-result time recorded below (before/after).
- [ ] Live tags still fire: HEAD, BODY, HAND, PHONE, TALK, INTERACT, SLEEP, WALK + enabled movement rules (STAND/RAISE by default).
- [ ] No dropped-frame/staleness regression; VRAM stable on 4 GB (`nvidia-smi`).
- [ ] `.pt` fallback works with no `.onnx` files present.

## Risks
- ONNX slower than `.pt` on some setups → keep opt-in; measure first.
- `onnxruntime-gpu`/CUDA version mismatch on Windows → documented manual install; CPU `onnxruntime` fallback. (Observed 2026-12-15: latest 1.32 needs CUDA 13 and silently falls back to CPU on a CUDA 12.8 setup — `pip install "onnxruntime-gpu[cuda]<1.27"` fixed it.)
- FP16 drift on small phones/keypoints → FP32 export option; re-check PHONE.

## Rollback
Delete the `.onnx` files (or just never export). No config/data migration.

## Results (fill from benchmark runs)

| Measurement | `.pt` baseline | ONNX |
|---|---|---|
| Pose infer, imgsz 640, FP16 | ~102 ms median (static-frame, benchmark off) | ~41 ms (single live reading, 2026-12-15) |
| First result / startup | TBD | TBD |
| Live dropped frames / staleness | TBD | TBD |

Historical baseline (pre-ONNX, this machine, RTX 3050 Laptop 4 GB): FP16 median ~102 ms static-frame (benchmark off); FP32 ~424 ms. See git history for the previous (deferred TensorRT-first) version of this plan.

## Out of scope
- "Smarter detection" rule work (smoothing/quality gates) — separate follow-up after the runtime path is measured.
- TensorRT as default; model retraining/architecture changes.
