# LiveComputerVision

Webcam pose estimation with **YOLO26n-pose**, built milestone by milestone from
[`live-computer-vision-yolo26n-pose-plan.md`](https://github.com/ultralytics/ultralytics).

**Current status: M0–M4 complete and user-verified on live camera.** M1 pose
overlay + HUD (FP16 `quantize=16`, async inference); **M2 done** (head/body
motion, hand-to-body — sustained-motion rules; **sleeping/walking done**
(`SLEEP` = sustained lying/head-down stillness heuristic, `WALK` = sustained
translation+gait); **M3 done** — phone-use (`P`,
detector box associated to head/torso/wrist), talking (`T`, adaptive
mouth-cycle heuristic on face landmarks), and two-person interaction (`I`)
tags; **M4 done** — event state machine (onset/release/cooldown), CSV/JSONL
event log, snapshots + pre/post-roll clips, `REC`/`ALERT` HUD, beep/webhook
alerts. Simultaneous alerts for one track share one snapshot/clip and merge
into a single log row (e.g. `hand_to_body+phone_use`) instead of duplicating
files. A hosted web version (FastAPI + React, two accounts) also works locally
— see **Web version** below. Performance optimization is deferred by decision — the current version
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
  (M2), `PHONE`/`TALK` (M3), `INTERACT` pairs (M3), `SLEEP`/`WALK` posture
  rules (sustained lying/head-down stillness; sustained translation+gait)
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

## Web version (hosted)

The same pipeline/behaviors/events run behind a website: the browser captures
the webcam, sends JPEG frames (~10 fps) over an authenticated WebSocket to
`server.py` (FastAPI), and draws the returned skeleton/tags on a canvas
overlay. Exactly **two accounts** exist (no sign-up): `owner` (full access;
events/clips saved under `events/owner/`) and `showcase` (live-only demo —
nothing persisted, session time-capped by `web.showcase_session_max_s`).
Frames are processed in memory and discarded; only owner event recordings
are kept. One live session at a time (single GPU pipeline). The server uses
the same latest-wins worker policy as the desktop app: under load, stale
queued frames are dropped rather than processed late. A sticky header holds
the title, page tabs and **Log out**. The **Live** page shows the camera
with a status pill (Idle / Connecting… / Live), REC/ALERT badges and
stat chips, plus controls (Start/Stop analysis, **Turn off camera** — stops
the camera tracks themselves, Mirror view, Beep on alert). On the right:
owner **Recent events** (last 8 saved events, auto-updates every 3s,
snapshot/clip viewer, **View all →**) or, for showcase, an in-browser live
session log with **Clear** (nothing saved server-side). Owners also get an
**Event log** page (`#/logs`; tabs are URL hashes, so back/forward and
refresh keep the page): a searchable/filterable, paginated table with
snapshot thumbnails, an in-page viewer for snapshots/clips (clips are
transcoded to browser-playable H.264 on serve when `ffmpeg` is available on
the server, and new clips are recorded H.264-first), per-row **Delete**, and
**Delete all…**, which irreversibly deletes the DB rows, Storage objects and
the local snapshot/clip files they reference after a type-`DELETE`
confirmation. Showcase has no saved-log page. Inactive pages stay mounted
(hidden), so analysis keeps running while you view logs. The desktop
`app.py` is unchanged.

### Supabase (optional cloud database + storage)

With Supabase configured, the same server uses Postgres for accounts/sessions
and event log rows (database-only; no local CSV/JSONL), and snapshot/clip
files are transient local staging only — uploaded asynchronously to a private
Storage bucket and deleted locally after a successful upload, with playback
served from the bucket (signed redirect / transcoded stream). Uploads never
block analysis, and a failed upload leaves the local file in place. Without
Supabase, everything falls back to SQLite + local files.

1. Create a Supabase project and a **private** bucket named `event-media`.
2. In the dashboard **SQL Editor**, run [`supabase/schema.sql`](supabase/schema.sql)
   (tables, indexes, RLS locked down, bucket).
3. Set in the server `.env` (see `.env.example`): `SUPABASE_DATABASE_URL`
   (Session pooler URI), `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` (the
   **secret/service-role** key, never the publishable/anon key),
   `SUPABASE_STORAGE_BUCKET=event-media`. Restart the backend — accounts
   re-seed from `LCV_*` env vars on first Postgres start, so log in with your
   `.env` passwords afterwards.
4. Optional history import: `python tools/backfill_supabase.py --upload`
   (imports `events/owner/events.jsonl`; safely re-runnable, duplicates skipped).
5. Rollback anytime: unset `SUPABASE_DATABASE_URL` (and restart) → SQLite auth
   + local files again.

**Delete all…** (owner, all rows; type-`DELETE` confirmed) — or the
per-row **Delete** buttons — deletes DB event rows, their Storage objects,
and the referenced local snapshot/clip files.
The browser never talks to
Supabase directly — no Supabase keys in frontend code.

Local development (two terminals; needs Node 18+ for the frontend):

```powershell
# terminal 1 — backend (venv active)
python -m pip install -r requirements-web.txt
Copy-Item .env.example .env   # then set LCV_OWNER_PASSWORD / LCV_SHOWCASE_PASSWORD in .env
python server.py              # http://127.0.0.1:8000

# terminal 2 — frontend
cd web
npm install
npm run dev                   # http://localhost:5173 (proxies /api + /ws to :8000)
```

Open `http://localhost:5173` and log in as `owner` or `showcase`
(dev-default passwords are used with a warning if the `.env` values are unset).
For local testing only, `LCV_ALLOW_QUICK_LOGIN=true` in `.env` (then restart
the backend) enables one-click **Login as owner** / **Login as showcase**
buttons; leave it off before any tunnel/internet exposure.

Single-origin production on your own PC (free hosting):

```powershell
cd web
npm run build                 # writes web/dist
cd ..
python server.py              # backend now serves web/dist itself
cloudflared tunnel --url http://127.0.0.1:8000   # free HTTPS/WSS exposure, keep the PC awake
```

Hosting the frontend separately (e.g. Cloudflare Pages) also works: set
`VITE_API_BASE_URL` (backend HTTPS URL) and `VITE_WS_URL` (`wss://.../ws/stream`)
at frontend build time, plus `LCV_CORS_ORIGINS=<frontend origin>`,
`LCV_COOKIE_SAMESITE=None`, `LCV_COOKIE_SECURE=true` on the backend.
Camera access requires HTTPS (or `localhost`).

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
| Web page at `http://127.0.0.1:8000` is 404 / a JSON hint | In dev the backend on `:8000` is API-only — open the frontend at `http://localhost:5173` (`npm run dev` in `web/`). For single-origin serving, `npm run build` in `web/`, then restart `python server.py` |
| Web analysis delayed/lagging | First connection per server run shows "Loading models…" (model load + first inference). After that, latest-wins dropping keeps analysis current instead of backlogging; check the HUD `infer` (pose) vs `total` (pose+detector+face). If steady `total` is high, restart the backend after changing one of: `cudnn_benchmark: true` (slower startup, faster steady), higher `detect_every_n`, or `--imgsz`/config `imgsz: 480` |
| Web event log empty or not updating | Only the **owner** account has a saved server log; rows are written when events finish/coalesce and the panel polls every 3s. Showcase shows a browser-only live log and saves nothing. **Delete all…** on the Event log page (all rows) or per-row **Delete** (owner) irreversibly deletes saved row(s) plus their Storage copies and local snapshot/clip files |
| Clip opens in the viewer but shows a black player | The clip is an older MPEG-4 (mp4v) recording, which browsers can't decode. Install `ffmpeg` on the server PC so clips transcode to H.264 on serve (restart backend), or use **Download original** in the viewer and play it in VLC. New recordings prefer H.264 automatically |
| Quick-login buttons missing | They're only shown when the backend was started with `LCV_ALLOW_QUICK_LOGIN=true` in `.env` (restart backend after changing it). Never enable it on an internet-exposed server |
| Supabase: login/events fall back to local files, uploads fail | Check the backend terminal logs (`[events-db]` / `[storage]` lines). Usual causes: `SUPABASE_DATABASE_URL` unreachable (use the Session pooler URI; URL-encode special password chars), `supabase/schema.sql` not run yet, or the **publishable/anon** key used instead of the secret/service-role key. Local SQLite/files keep working meanwhile |

## Layout

```
app.py            CLI + main loop (pipeline results, M2–M4 behaviors, events/recording)
server.py         FastAPI web server: 2-account login, /ws/stream frames, owner events/files
src/web/          web auth store (SQLite) + per-session frame service
web/              React+Vite+TS frontend (camera capture, canvas overlay, events panel)
src/device.py     CUDA/CPU selection
src/capture.py    threaded latest-frame reader
src/models.py     YOLO pose/detect wrappers, MediaPipe face engine
src/pipeline.py   single inference worker: pose + phone + face per frame (O2)
src/tracking.py   per-track timestamped pose/face/phone history (M2–M3)
src/geometry.py   pure keypoint geometry helpers, MAR, head crop (M2–M3)
src/behaviors/    rules: head/body motion, hand-to-body (M2); phone, talking, interaction (M3); sleeping, walking (posture)
src/events.py     onset/release/cooldown event state machine (M4)
src/logger.py     events.csv + events.jsonl logging (M4)
src/recorder.py   snapshots + pre/post-roll clips, background writer (M4)
src/alerts.py     beep + optional Telegram/Discord webhooks (.env) (M4)
src/overlay.py    skeleton, boxes, behavior tags, HUD, FPS meter
config.yaml       thresholds and toggles
requirements.txt  frozen venv versions (pip freeze)
requirements-web.txt  web extras (fastapi, uvicorn) on top of requirements.txt
venv/             project virtual environment (gitignored)
tests/            synthetic-keypoint unit tests (unittest, stdlib only)
supabase/schema.sql  Supabase tables/RLS/bucket setup (run once in SQL Editor)
tools/benchmark.py  O0 capture/infer/app benchmarks (see OPTIMIZATION_PLAN.md)
tools/backfill_supabase.py  import existing owner events/files into Supabase
models/           downloaded weights (gitignored)
events/           logs, snapshots, clips (created in M4; web owner data under events/owner/)
```
