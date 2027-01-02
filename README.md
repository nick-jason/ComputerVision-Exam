# LiveComputerVision

Real-time behavior detection from a webcam. It finds people with
**YOLO26n-pose**, tracks them, and flags what they are doing: moving,
using a phone, talking, sleeping, walking and more. When a behavior starts,
it can save a snapshot and a short video clip, log the event, and beep or
send a message.

There are two ways to use it:

| | **Desktop app** (`backend/app.py`) | **Web app** (`backend/server.py` + `frontend/`) |
|---|---|---|
| Camera | Webcam or video file on this PC | Webcam in the browser |
| Display | OpenCV window | Web page with a live overlay and event log |
| Accounts | None | `owner` (saves events) and `showcase` (live demo only) |
| Saves to | `events/` | `events/owner/`, or Supabase if configured |

Both use the same models, behavior rules and event logic.

---

## Contents

1. [What it detects](#what-it-detects)
2. [Install](#install)
3. [Desktop app](#desktop-app)
4. [Web app](#web-app)
5. [Events and recordings](#events-and-recordings)
6. [Configuration](#configuration)
7. [Tests](#tests)
8. [Troubleshooting](#troubleshooting)
9. [Project layout](#project-layout)
10. [Project status](#project-status)

---

## What it detects

Each tag appears next to the person's track ID once the behavior has lasted
long enough. All thresholds are in [`config.yaml`](config.yaml) under `thresholds:`.

| Tag | Event name | What triggers it |
|---|---|---|
| `HEAD` | `head_motion` | Head moving or turning, sustained ≥1.2 s |
| `BODY` | `body_motion` | Body moving, sustained ≥1.2 s |
| `HAND` | `hand_to_body` | A wrist held close to the torso for ≥1 s |
| `PHONE` | `phone_use` | A detected phone near the hand or head for ≥1.5 s |
| `BUDS` | `earbuds` | Detected earbuds at the ear *(needs a custom-trained detector model; see `PANDUAN_TRAINING.md`)* |
| `WATCH` | `smartwatch` | Detected smartwatch at a wrist *(needs a custom-trained detector model; see `PANDUAN_TRAINING.md`)* |
| `TALK` | `talking` | The mouth repeatedly opening and closing (face landmarks) |
| `INTERACT` | `interaction` | Two people close together and facing each other for ≥1 s |
| `SLEEP` | `sleeping` | Lying down or head down and still for several seconds, with eyes closed when face landmarks are available |
| `WALK` | `walking` | Moving across the frame with a walking gait |
| `STAND` | `stand_up` | Standing up from a seated position |
| `RAISE` | `hand_raise` | A hand held up above head level for ≥1 s |
| `TURN` | `head_turn` | Head held turned to one side for ≥1 s *(off by default)* |
| `LEAN` | `lean` | Leaning sideways for ≥1.5 s *(off by default)* |
| `HIDDEN` | `hands_hidden` | Both hands out of sight for ≥3 s *(off by default)* |

`TURN`, `LEAN` and `HIDDEN` are off by default because they are common in a
normal session; enable them by adding `head_turn`, `lean` or `hands_hidden`
to `thresholds.rules` in `config.yaml`.

When several behaviors start together for the same person, they share one
snapshot and clip and are logged as one row, for example `hand_to_body+phone_use`.
A clip is at most 30 seconds, pre-roll included (`recording.max_clip_s`); a longer
event is cut there. The log row keeps the full start and end times, and when a
row holds several events its Duration column lists each event's own duration.

Each person also gets a **suspicious score (0–100)** that builds up and fades.
While a signal is active it adds points every second, and the total halves in
about 10 seconds once the signals stop:

| Signal | Points per second | Held alone, reaches 50 after about |
|---|---|---|
| Phone use, earbuds | 30 | 2 s |
| Interaction, sleeping | 10 | 6 s |
| Head turn / lean | 0 | never (from a side camera, facing the board reads as turned) |
| Smartwatch | 4 | 27 s |

Ordinary movement adds nothing. A `suspicious` event starts when the score
reaches `thresholds.suspicious_threshold` (50) and ends when it fades to
`suspicious_off` (30); its row carries the reasons. Only phone use, earbuds,
sleeping and `suspicious` episodes are logged and recorded
(`thresholds.suspicious_record`); the other rules only tag the overlay. Rates and
fade speed are `suspicious_weights` and `suspicious_tau_s`.

In the web app (Live page and the annotated video from Video Analysis) each
person's box shows their score: **green** below 25, **yellow** from 25, and
**red with a thicker line** from 50. The label above it reads
`<seat or #id> · <score> · <what they are doing>`, for example
`Seat 3 · 72 · Phone use, Talking`. The desktop app keeps its short tags.

### Seats (web app)

Click **Edit seats** on the Live page (or pick a video on Video Analysis), drag
one box per seat and name it. A person whose shoulders stay in a box for 1.5 s is
labeled with that name, and loses it after 3 s outside. Their score follows the
seat if the tracker gives them a new number. Seats are saved in your
browser. Redraw them if you move the camera or flip **Mirror view**.

On Video Analysis you can let the server find the seats: pick a frame with the
slider and click **Detect seats**. Every person and every visible empty chair
gets a box, numbered `Seat 1` from the front row to the back, left to right.
Set **Front row is at the** bottom or top of the picture to match the camera.
Check the boxes, fix them (draw a missing one, delete wrong ones, rename), then
click **Analyze with N seats**. Chairs hidden behind desks are often
missed, and a detector model trained only on phones/earbuds/watches cannot
find seats; draw them by hand then.

Set `events.log_enabled: false` (desktop) to run pure live analysis with alerts
and no recording or log at all. In the web app, the showcase account already runs
live-only: it gets the browser beep, but never sends Telegram or Discord
webhooks. Offline video analysis logs the same events as live.

---

## Install

**You need:** Windows, Python 3.13 and a webcam. An NVIDIA GPU is optional;
CUDA is used automatically when available, otherwise the CPU.

The project has two folders: `backend/` (all Python, config, models and
data) and `frontend/` (the web page). It uses its own virtual environment in
`venv\` at the root. Activate it in every new PowerShell window, then work
from `backend\` for every Python command in this README (they use paths such as
`config.yaml` and `models/` relative to that folder).

```powershell
cd "C:\Users\VICTUS\Documents\Main\Learning AI\LiveComputerVision"
.\venv\Scripts\Activate.ps1
cd backend
python --version          # should be 3.13.x from the venv

# PyTorch with CUDA 12.8, then everything else at the tested versions
python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
python -m pip install -r requirements.txt

# check that the GPU is visible (prints True and the GPU name)
python -c "import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

> If `where python` lists `anaconda3\python.exe` first, the venv is not
> active and packages will go to the wrong place.

### Model files

All models live in `models/`:

| File | Used for | How to get it |
|---|---|---|
| `yolo26n-pose.pt` | People and skeletons | Downloaded automatically on first run |
| `yolo26s.pt` | Phone detection | Downloaded automatically on first run |
| `face_landmarker.task` | Talking (mouth landmarks) | **Download it yourself** (below) |
| `*-<imgsz>-fp16.onnx`, `*-<imgsz>.engine` | Optional faster inference (same models, exported) | `python tools/export_onnx.py` / `tools/export_engines.py` (see [Speed settings](#speed-settings-inference)) |

```powershell
Invoke-WebRequest https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task -OutFile models\face_landmarker.task
```

If the phone or face model is missing, the app still runs; only `PHONE` or
`TALK` is turned off, and a message says why.

---

## Desktop app

```powershell
python app.py                                # webcam 0, GPU if available
python app.py --source clip.mp4              # a video file instead of the webcam
python app.py --device cpu                   # force CPU
python app.py --max-frames 100 --headless    # quick test without a window
```

**To quit,** press **Q** or **Esc**, or close the window.

### What you see

- A green box around each person, labelled `#<track id> <confidence>`
  followed by any active tags.
- A 17-point skeleton (blue = left side, red = right side).
- A yellow `cell phone` box whenever the phone detector sees a phone, even
  before `PHONE` fires. This helps when tuning phone detection.
- A panel in the top-left with FPS, inference time, device, people count
  and how many people have each tag.
- `REC` while a clip is being saved, and `ALERT` when an event starts.
- `warming up...` until the first result arrives. The window opens
  straight away; the first result can take a few seconds to a minute.

### Command-line options

| Option | Meaning |
|---|---|
| `--source 0` / `--source file.mp4` | Camera number or video file |
| `--device auto\|cuda\|cpu` | Choose GPU or CPU |
| `--imgsz 480` | Model input size: lower is faster, higher is more accurate |
| `--width` / `--height` | Requested camera resolution |
| `--max-frames N` | Stop after N frames (0 = run until quit) |
| `--headless` | No window |
| `--profile` | Extra timing and debug info in the panel and console |
| `--config PATH` | Use a different config file |

---

## Web app

The browser captures the webcam and sends frames (about 10 per second) to the
server, which runs the same pipeline and sends back skeletons and tags to
draw on top of the video. Frames are processed in memory and never stored;
only the owner's event snapshots and clips are saved.

### Run it locally

You need **Node 18+** for the frontend. Use two terminals:

```powershell
# Terminal 1: backend (venv active, inside backend\)
python -m pip install -r requirements-web.txt
Copy-Item .env.example .env     # then set LCV_OWNER_PASSWORD and LCV_SHOWCASE_PASSWORD
python server.py                # API on http://127.0.0.1:8000

# Terminal 2: frontend
cd frontend
npm install
npm run dev                     # open http://localhost:5173
```

Sign in as `owner` or `showcase`. If the passwords in `.env` are empty,
development defaults are used and the server prints a warning. The server refuses
to start on any `--host` other than this machine while an account still has a
default password.

For **local testing only**, add `LCV_ALLOW_QUICK_LOGIN=true` to `.env` and
restart the backend to get one-click **Login as owner** / **Login as showcase**
buttons. Turn it off before exposing the server to the internet.

### Accounts

| | `owner` | `showcase` |
|---|---|---|
| Live analysis | Yes | Yes, up to 5 minutes per session (`web.showcase_session_max_s`) |
| Events saved | Yes, in `events/owner/` (or Supabase) | Never; only a log in the browser |
| Event log page | Yes | No |
| Video analysis uploads | Yes | Yes (annotated output kept in Storage; original discarded), one at a time |

There are exactly these two accounts, with no sign-up. Only one live
session can run at a time, because both share one GPU pipeline.

### Using the page

- **Header:** the page tabs and **Log out**. The tabs are URLs (`#/live`,
  `#/analysis`, `#/results`, `#/logs`), so the back button, refresh and
  bookmarks work.
- **Live:** the camera with the skeleton overlay. The pill at the top-left
  shows **Idle**, **Connecting…** or **Live**; `REC` and `ALERT` badges
  appear at the top-right.
  - **Start analysis** turns the camera on and starts sending frames.
  - **Stop analysis** stops sending frames but leaves the camera on.
  - **Turn off camera** stops the camera completely.
  - **Mirror view** and **Beep on alert** are display options.
  - Below the controls: people count, processing times and each person's tags.
- **Recent events** (owner): the last 8 saved events, updating every 3
  seconds. Open a snapshot or clip in place, or use **View all →**.
- **Live session log** (showcase): alerts from this session, kept in the
  browser only.
- **Event log** (owner): every saved event, with search, a behavior filter,
  pages, snapshot thumbnails and a clip player.
  - **Delete** removes one event. **Delete all…** removes every event after
    you type `DELETE` to confirm.
  - Both remove the database rows, the cloud copies and the local
    snapshot and clip files, and **cannot be undone**.
- **Dashboard** (owner only, first page after login): live events that scored 50
  or more and have no ✓/✗ yet, to check one by one; camera status; how many
  checked detections were right; events over time, per seat and per behavior;
  and for uploaded videos, the share with detections, what was found
  and how much of it is checked. It reads the latest 500 events.
- **Analysis / Results** (both accounts): upload a recording (MP4/WebM/MOV/MKV/AVI;
  limits under `web:` in `config.yaml`). It is processed by the same pipeline
  in a background job; the temporary upload is deleted after processing, except for the owner: it is
  kept in `events/owner/feedback/sources/` until you delete the analysis. Open a result to replay it next to its
  detections; click a detection's time to play the video from there. The
  ✓/✗ and "Report missed" answers on the results page are saved to
  `events/owner/feedback/feedback.jsonl`, each with a clean frame in
  `feedback/images/` (label them with `python tools/own_data.py prelabel
  events/owner/feedback`). Those frames stay after the analysis is deleted.
  Click a chosen ✓ or ✗ again to take it back; its frame is removed too, unless
  another answer uses it or it is already labeled.
  The Live page and Event log have the same ✓/✗ and "Report missed"; for them
  an overlay-free copy of each snapshot is kept in `events/owner/clean/` until
  its event is deleted.
  When Supabase Storage is configured, an **annotated output video**
  (skeleton/tags drawn like live clips) is uploaded to
  `<user>/outputs/<job-id>/…` on completion and replayable from the job
  detail once the job is `done` — the raw original is never retained.
  Otherwise jobs are results-only. Results are a summary by behavior plus
  detected events (kept on this page only — uploaded-video events do not
  appear in the live Event Log). **Cancel**
  stops a queued/processing job and discards its partial results. Each user
  only sees their own jobs.

Analysis keeps running while you look at other pages.

### Put it online (free, from your own PC)

```powershell
cd frontend
npm run build                    # builds the page into frontend/dist
cd ..\backend
python server.py                 # now serves the page and the API on :8000
cloudflared tunnel --url http://127.0.0.1:8000   # free HTTPS link; keep the PC awake
```

The browser only allows camera access over HTTPS (or on `localhost`).

To host the frontend somewhere else, such as Cloudflare Pages, set these when
you build the frontend:
- `VITE_API_BASE_URL`: the backend's HTTPS URL
- `VITE_WS_URL`: `wss://<backend>/ws/stream`

And set these on the backend:
- `LCV_CORS_ORIGINS=<frontend origin>`
- `LCV_COOKIE_SAMESITE=None`
- `LCV_COOKIE_SECURE=true`

### Optional: Supabase (cloud database and storage)

Without Supabase, the web app keeps accounts in `data/auth.db` (SQLite) and
events in local files. With it:
- Accounts, sessions and the event log are stored in Supabase Postgres.
- Offline analysis jobs live in `analysis_jobs` (auto-created on first use;
  re-running `supabase/schema.sql` also works): their events link via
  `events.job_id` with `source='upload'`, and annotated output videos are
  kept under `<username>/outputs/<job-id>/…` in the bucket.
- Snapshots and clips are uploaded to a private Storage bucket and played
  back from there.
- Local media files are only temporary: each is deleted once its upload
  succeeds.
- Uploads never slow down analysis, and a file whose upload fails stays on
  disk.

The browser never talks to Supabase directly, and no Supabase keys are in
the frontend.

1. Create a Supabase project and a **private** bucket named `event-media`.
2. In the dashboard's **SQL Editor**, run [`backend/supabase/schema.sql`](backend/supabase/schema.sql) once.
3. In `.env`, set:
   - `SUPABASE_DATABASE_URL`: the **Session pooler** connection string
   - `SUPABASE_URL`
   - `SUPABASE_SERVICE_ROLE_KEY`: the **secret / service-role** key, never the
     publishable/anon key
   - `SUPABASE_STORAGE_BUCKET=event-media`
4. Restart the backend. The accounts are re-created from the `LCV_*`
   values in `.env`, so sign in with those passwords.
5. Optional: import earlier events with `python tools/backfill_supabase.py --upload`.
   It is safe to run more than once; duplicates are skipped.

To go back to local storage, clear `SUPABASE_DATABASE_URL` in `.env` and restart.

---

## Events and recordings

An event **starts** once a behavior has lasted for its onset time
(`events.onset_s`). It **ends** when the behavior has been gone for
`release_s`. After an event ends, the same behavior can't start a new event
for that person until `cooldown_s` has passed.

When an event starts:

- **Snapshot:** the current frame is saved as a JPG.
- **Clip:** an MP4 is saved covering 5 s before to 3 s after the event
  (`pre_roll_s`, `post_roll_s`). Clips are recorded as H.264 when the system
  supports it, otherwise MPEG-4.
- **Log:** a row is written to `events.csv` and `events.jsonl` when the event ends.
- **Alert:** a beep, plus optional Telegram or Discord messages. To turn
  those on, set `alerts.telegram` / `alerts.discord` to `true` in
  `config.yaml` and put `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` and
  `DISCORD_WEBHOOK_URL` in `.env`.

| | Desktop app | Web app (owner) |
|---|---|---|
| Log | `events/events.csv`, `events/events.jsonl` | `events/owner/`, or the Supabase database |
| Snapshots | `events/snapshots/` | `events/owner/`, or Supabase Storage |
| Clips | `events/clips/` | `events/owner/`, or Supabase Storage |

Log columns: `timestamp, track_id, behavior, confidence, duration_s, bbox, snapshot_path, clip_path`.

---

## Configuration

Everything is in [`config.yaml`](config.yaml). It is read once at startup,
so restart the app after editing it.

| Section | What it controls |
|---|---|
| `camera` | Camera number, resolution and FPS |
| `inference` | Device, model files and sizes, confidence levels, speed settings |
| `tracking` | Tracker and how much history is kept per person |
| `display` | Desktop window: show IDs, keypoints and the info panel |
| `thresholds` | Sensitivity and timing for every behavior rule |
| `events` | Onset, release and cooldown times per behavior |
| `recording` | Snapshots, clips, pre/post-roll, output folder |
| `alerts` | Beep, Telegram, Discord |
| `web` | Web app only: showcase time limit, login lifetime, data folder, CORS, video-analysis limits |

### Speed settings (`inference:`)

| Setting | Default | Effect |
|---|---|---|
| `quantize` | `16` | Half precision (FP16) on the GPU: about 4× faster. Use `32` for full precision. Ignored on CPU. |
| `async` | `true` | Models run on a background thread, so the window never waits for them. |
| `cudnn_benchmark` | `false` | `false` starts fast. `true` spends about a minute tuning on startup, then runs faster; worth it for long sessions. |
| `warmup` | `false` | `true` warms the models up before the window opens, which delays opening it. |
| `imgsz` / `detect_imgsz` | `1280` / `1280` | Model input sizes for people and phones. Lower is faster but less accurate. |
| `detect_every_n` | `2` | Run the phone detector every N frames. |
| `face_hz` / `max_face_tracks` | `15` / `2` | How often, and for how many people, the face model runs. |

### Optional (recommended): ONNX models

Exporting the models to ONNX can speed up inference and is portable (CPU or
GPU). It is **opt-in**; the `.pt` models stay the default.

```powershell
python -m pip install onnx "onnxruntime-gpu[cuda]<1.27"   # GPU build matching CUDA 12.x; match your CUDA version (latest needs CUDA 13), or use onnxruntime for CPU-only
python tools/export_onnx.py                  # one-time, a few minutes per model
python tools/export_onnx.py --only pose      # or just one model
python tools/export_onnx.py --fp32           # CPU/compat fallback export
```

This creates `models/yolo26n-pose-1280-fp16.onnx` and
`models/yolo26s-1280-fp16.onnx` (at the configured `imgsz` / `detect_imgsz`).
Both apps use them automatically when present; if one can't be loaded, the
`.pt` model is used instead. **To stop using them:** delete the `.onnx` files.
On the development machine (RTX 3050 Laptop) pose inference measured ~41 ms
with ONNX FP16 on GPU.

### Optional (advanced): TensorRT engines for faster startup

Prebuilt TensorRT engines skip the slow GPU tuning at startup and speed up
inference. This is **optional and not set up by default**, because it
installs about 3.5 GB of packages (`tensorrt`, `onnx`, `onnxruntime-gpu`), and
each engine file is about 65 MB.

```powershell
python tools/export_engines.py               # one-time, a few minutes per model
python tools/export_engines.py --only pose   # or just one model
```

This creates `models/yolo26n-pose-1280.engine` and `models/yolo26s-1280.engine`.
Both apps use them automatically on the GPU when their size matches `imgsz` /
`detect_imgsz`. If an engine can't be loaded, the `.pt` model is used instead.

- **To stop using them:** delete the `.engine` files.
- **Rebuild them** after changing those sizes or updating the GPU driver.

Performance notes and measurements are in [`OPTIMIZATION_PLAN.md`](OPTIMIZATION_PLAN.md).

---

## Tests

```powershell
cd backend
python -m unittest discover -s tests -v
```

The tests use made-up keypoints and fake models, so they don't need a camera,
a GPU or model files. They cover geometry, every behavior rule, events,
logging and recording, the inference pipeline (including ONNX/TensorRT model
lookup), offline video analysis, and the web server, login and storage.

---

## Troubleshooting

### Setup

| Problem | Fix |
|---|---|
| `No module named 'cv2'` (or `torch`, `ultralytics`) | The venv isn't active. Run `.\venv\Scripts\Activate.ps1` and check with `where python`. |
| `OMP: Error #15 ... libiomp5md.dll already initialized` | You're running Anaconda's Python instead of the venv's. Use the venv. As a one-off workaround: `$env:KMP_DUPLICATE_LIB_OK="TRUE"`. |
| `face landmarks disabled` and no `TALK` tags | `models/face_landmarker.task` is missing. Download it (see [Model files](#model-files)). |
| Model download fails | Check your internet connection. Ultralytics downloads models from GitHub. |

### Camera

| Problem | Fix |
|---|---|
| `Could not open camera index 0` | Close Zoom, Teams or browser tabs using the camera. Check Windows Settings → Privacy → Camera. Or try `--source 1`. |
| Black picture, about 1 FPS, `people 0` | The camera is sending black frames. Open the privacy shutter, allow camera access in Windows Settings, close other camera apps, and add light. |
| Picture isn't mirrored (desktop) | That's by design. The web app has a **Mirror view** option. |

### Speed

| Problem | Fix |
|---|---|
| A long wait before the first result | The GPU tunes itself on first use. Keep `cudnn_benchmark: false` for a fast start, or build TensorRT engines (see above). |
| `infer=` stuck at 200–400 ms with ONNX models loaded | ONNX Runtime fell back to CPU (its CUDA version doesn't match yours — the log says `Using CPUExecutionProvider`). Install the matching build (e.g. `pip install "onnxruntime-gpu[cuda]<1.27"` for CUDA 12.x), or delete the `.onnx` files to use the `.pt` models on GPU. |
| Low FPS or slow on CPU | Try `--imgsz 480`. Close other apps using the GPU. |
| `CUDA out of memory` | Use `--imgsz 480` or `--device cpu`. |

### Web app

| Problem | Fix |
|---|---|
| `http://127.0.0.1:8000` shows 404 or a JSON message | In development, the backend only serves the API. Open `http://localhost:5173`, or run `npm run build` in `frontend/` and restart `python server.py`. |
| "Loading models…" for a long time | Normal on the first connection after the server starts. |
| Analysis lags | Compare the **pose** and **total** times under the video. If total stays high, raise `detect_every_n`, lower `imgsz` to 480, or set `cudnn_benchmark: true`, then restart the backend. |
| "Another analysis session is already active" | Only one live session can run at a time. Stop the other one, or wait for it to end. |
| Event log is empty | Only `owner` has a saved log. Events appear when they end, and the page updates every 3 seconds. |
| A clip plays as a black video | It's an older MPEG-4 clip, which browsers can't play. Install `ffmpeg` on the server PC and restart the backend so clips are converted when played, or use **Download original** and open the file in VLC. |
| No quick-login buttons | Set `LCV_ALLOW_QUICK_LOGIN=true` in `.env` and restart the backend. Never do this on a server exposed to the internet. |
| Supabase isn't used, or uploads fail | Look for `[events-db]` or `[storage]` lines in the backend terminal. Usual causes: the wrong connection string (use the Session pooler; URL-encode special characters in the password), `schema.sql` not run, or the anon key used instead of the service-role key. |

---

## Project layout

```
venv/                 Python virtual environment (not in git)

backend/              everything Python; run all Python commands from here
  app.py              desktop app: command line, main loop, behaviors → events → recording
  server.py           web backend (FastAPI): login, /ws/stream frames, event log, video analysis and media
  config.yaml         all settings and thresholds
  .env / .env.example secrets and web settings (.env is not in git)
  requirements.txt    exact Python package versions
  requirements-web.txt  extra packages for the web backend
  src/
    capture.py        camera/video reader on its own thread (always the newest frame)
    device.py         GPU/CPU selection
    models.py         YOLO pose and phone models, MediaPipe face model, TensorRT/ONNX lookup
    pipeline.py       one background worker: pose + phone + face per frame
    tracking.py       per-person history of poses, faces and phone sightings
    geometry.py       keypoint maths (distances, head crop, mouth opening)
    behaviors/        the rules: motion, hand_to_body, phone_use, talking, interaction, posture (sleep/walk), movement (turn/lean/hidden/stand/raise), suspicious score
    seats.py          seat boxes and which person sits in which seat
    events.py         event start/end/cooldown logic
    logger.py         events.csv / events.jsonl
    recorder.py       snapshots and pre/post-roll clips (background writer)
    alerts.py         beep, Telegram, Discord
    overlay.py        desktop drawing: skeleton, boxes, tags, info panel
    web/              web backend parts: accounts, frame service, offline video analysis, Supabase database and storage
  tools/
    export_onnx.py    optional ONNX build (recommended optimization)
    export_engines.py optional TensorRT build
    benchmark.py      camera, inference and app speed measurements
    backfill_supabase.py  import past owner events into Supabase
  tests/              unit tests (no camera, GPU or models needed)
  supabase/schema.sql Supabase tables, security rules and bucket (run once)
  models/             model files (not in git)
  events/             logs, snapshots and clips (not in git)
  data/               web login database when not using Supabase (not in git)

frontend/             web frontend (React + Vite + TypeScript); run npm commands from here
  src/App.tsx         wires sign-in, routing and state shared between pages
  src/pages/          one file per page: Login, Dashboard, Live, EventLog, Analysis, Results
  src/components/     page parts: header/sidebar (AppShell), tables, panels, dialogs
  src/hooks/          sign-in, camera + analysis session, recent events
  src/lib/            small helpers: formatting, routes, filters, theme
  src/overlay.ts      draws skeletons and tags on the video
  src/api.ts          calls to the backend
```

---

## Project status

| Stage | What it added | Status |
|---|---|---|
| M0 | Install, models | Done |
| M1 | Live pose, tracking, skeleton overlay, info panel, FP16 + background inference | Done |
| M2 | Head and body motion, hand to body; sleeping and walking | Done |
| M3 | Phone use, talking, two-person interaction | Done |
| M4 | Events, CSV/JSONL log, snapshots, clips, alerts | Done |
| Web | FastAPI + React web app, two accounts, optional Supabase | Done |
| Movement + analysis | Head-turn/lean/hidden-hands/stand-up/hand-raise rules; offline video analysis in the web app | Done |
| Speed | See [`OPTIMIZATION_PLAN.md`](OPTIMIZATION_PLAN.md) | ONNX export/auto-detect implemented (opt-in); TensorRT optional advanced path. |
