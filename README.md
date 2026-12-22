# People Counter

Multi camera people counting for CCTV / IP cameras.

* **Engine** - capture, YOLOv8 person detection, ByteTrack tracking and the
  counting logic. Headless, threaded, no HTTP or GUI dependency.
* **REST / WebSocket API (FastAPI)** - the engine over HTTP: cameras, zones,
  live counts, reports, MJPEG streams and detection feeds.
* **Web UI (React + Vite, Persian RTL)** - dashboards, live tiles, a graphical
  zone editor and reports, served by the API itself.

The desktop Qt shell was removed; the project is API-first and every feature is
reachable from the web UI or the API.

---

## Table of contents

1. [Features](#features)
2. [Architecture](#architecture)
3. [Installation](#installation)
4. [Quick start](#quick-start)
5. [The web UI](#the-web-ui)
6. [Configuration](#configuration)
7. [Adding a camera](#adding-a-camera)
8. [Counting lines and areas](#counting-lines-and-areas)
9. [How a crossing is counted](#how-a-crossing-is-counted)
10. [Simulation mode](#simulation-mode)
11. [Roles and users](#roles-and-users)
12. [Reports and exports](#reports-and-exports)
13. [The HTTP API](#the-http-api)
14. [Building a standalone executable](#building-a-standalone-executable)
15. [Development](#development)
16. [Project layout](#project-layout)
17. [Troubleshooting](#troubleshooting)

---

## Features

* Add cameras either by **IP + user + password + port + RTSP path** or by
  pasting a **full RTSP url**; camera passwords are encrypted in the database
  and never leave the API in clear text.
* **Test connection** endpoint that grabs a single frame and reports the
  resolution and frame rate.
* Automatic **reconnect with exponential backoff** and a status
  (online / offline / reconnecting / stopped) per camera.
* Draw **counting lines** (A->B, B->A, both, or ignore one direction) and
  **counting areas** (enter, exit, live occupancy) in the web UI.
* Live **MJPEG tiles** with per camera counters and a global summary.
* Only **humans** are counted - every other YOLO class is discarded.
* Reports with filters, aggregation per minute / hour / day / week / month,
  charts and **CSV / Excel / PDF export**.
* Three roles (admin, operator, viewer) with an **audit log** of all important
  actions, JWT tokens and machine-to-machine **API keys**.
* Optional **webhooks** on every counting event.
* Optional **CUDA** acceleration with automatic CPU fallback.

---

## Architecture

```
                       +-----------------------------+
                       |   Web UI (React + Vite)      |
                       |   served by the API process  |
                       +--------------+--------------+
                                      | HTTP / WebSocket
                       +--------------v--------------+
                       |    FastAPI (app/api)         |
                       |  routers, auth, MJPEG, WS    |
                       +--------------+--------------+
                                      | in-process
                       +--------------v--------------+
                       |    Engine (app/engine)       |
                       |  camera workers -> shared    |
                       |  YOLO model -> ByteTrack     |
                       |  -> counting engine          |
                       |  -> buffered DB writer       |
                       +------+---------------+-------+
                              |               |
                   +----------v--+     +------v-------------------+
                   | SQLite /    |     | webhooks / exporters     |
                   | PostgreSQL  |     | CSV, Excel, PDF          |
                   +-------------+     +--------------------------+
```

Layers:

1. **`app/engine`** - camera workers, detector, tracker, counter, event queue.
   No HTTP, no GUI toolkit: it runs headless and is unit-testable.
2. **`app/api`** - the same engine over HTTP, plus the WebSocket fan-out.
3. **`app/services`** - auth, audit, reports, statistics, exports, webhooks.
4. **`web-ui`** - the browser app.

Key design points:

* **One YOLO model instance** for all cameras. Frames from different cameras
  are collected during a short window and handed to the model as one batch.
* **One annotated frame per camera** is produced and shared by the MJPEG stream
  and the detection WebSocket - detection is never re-run per viewer.
* **DB writes never block inference**: count events go into a queue that a
  dedicated writer thread flushes in batches.
* **One source of truth for line directions**: `app/engine/directions.py` is
  used by the counter, the API schemas and the frame annotator alike.

---

## Installation

Requires **Python 3.11+** (developed and tested on 3.12) and, for the web UI,
Node.js 18+.

```bash
git clone <your-repo> people-counter
cd people-counter

python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate

pip install -r requirements.txt
```

For a GPU install the matching CUDA build of PyTorch first:

```bash
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121
pip install -r requirements.txt
```

The detector uses CUDA automatically when it is available.

---

## Quick start

```bash
# 1) create the sample video for testing (optional but recommended)
python -m app.tools.sample_data

# 2) start the server (API + web UI)
python -m app

# headless: no Vite dev server, no browser window
python -m app --no-web --host 0.0.0.0 --port 8000
```

`python -m app`, `python -m app.server` and `python -m app.server --host ...`
are the same entry point; see `python -m app --help`.

A step-by-step run guide (install, model weights, first login, cameras, zones,
verification, troubleshooting, systemd/NSSM) is in
[`docs/running.md`](docs/running.md).

On the very first start a default administrator is created:

| user | password |
| ---- | -------- |
| `admin` | `admin123` |

The password must be changed at the first login. Change it immediately in a
real installation, and set `PCC_SECRET_KEY` to a long random string.

---

## The web UI

Starting the server brings the Persian web UI up automatically:

* If `web-ui/dist` exists (`npm run build` inside `web-ui` once), the
  production build is served by the API itself at `http://<host>:<port>/` -
  no Node.js needed at run time. This happens even with `--no-web`, so a
  deployment can serve API and UI from one process.
* When no build exists and the launcher is enabled, the Vite dev server
  (`npm run dev`) is spawned in `web-ui` and the browser opens on
  `http://localhost:3100`. Dependencies are installed on the first run.
* `--no-web` or `PCC_WEB_UI=off` disables the dev server and the browser
  window only.

Pages: login, dashboard (KPI cards, live tiles, per camera counts), cameras,
zones (graphical line/area editor on a snapshot), reports, users and settings.
See `web-ui/README.md` for the UI details.

---

## Configuration

Everything is configured through environment variables (or a `.env` file in the
project root). Copy the template and edit it:

```bash
cp .env.example .env      # Linux / macOS
copy .env.example .env    # Windows
```

All variables use the `PCC_` prefix. The most important ones:

| Variable | Default | Meaning |
| -------- | ------- | ------- |
| `PCC_DATABASE_URL` | `sqlite:///./data/people_counter.db` | SQLite or PostgreSQL |
| `PCC_SECRET_KEY` | `dev-secret-change-me` | JWT signing key and credential encryption key |
| `PCC_MODEL_NAME` | `yolov8n.pt` | Weights file, resolved into `data/models` on first use |
| `PCC_BACKEND` | `auto` | `auto`, `pt`, `onnx`, `openvino` or `engine` (TensorRT) |
| `PCC_BACKEND_MODEL` | - | Explicit artifact for the backend (OpenVINO dir, `.onnx`, `.engine`, `.pt`) |
| `PCC_OPENVINO_DEVICE` | `cpu` | `cpu`, `intel:gpu`, `intel:npu` or `auto` |
| `PCC_OFFLINE_MODE` | `true` | Never download weights or pip-install anything at runtime |
| `PCC_CONFIDENCE` | `0.4` | Detection confidence |
| `PCC_IOU` | `0.7` | NMS IoU threshold |
| `PCC_IMGSZ` | `640` | Inference size |
| `PCC_DEVICE` | `auto` | `auto`, `cpu` or `0` for the first CUDA device |
| `PCC_BATCH_SIZE` | `4` | Frames inferred together across cameras |
| `PCC_CAPTURE_BUFFER_SIZE` | `1` | Driver buffer size per capture (1 = newest frame only) |
| `PCC_TRACK_POINT` | `bottom` | `bottom` (feet) or `center` |
| `PCC_COUNTING_COOLDOWN_S` | `1.5` | Anti jitter cooldown per track and zone |
| `PCC_COUNTING_MIN_DISPLACEMENT` | `0.015` | Minimum movement between two counted crossings |
| `PCC_API_HOST` / `PCC_API_PORT` | `127.0.0.1` / `8000` | API bind address |
| `PCC_WEB_UI` | `auto` | `auto`, or `off` to disable the dev server and browser |
| `PCC_CORS_ORIGINS` | `*` | Comma separated list of allowed origins |
| `PCC_WEBHOOK_URLS` | - | Comma separated list of webhook targets |

### Offline / air gapped deployment (Windows)

Nothing is downloaded at runtime: the weights come from `data/models`, the UI is
served from the prebuilt `web-ui/dist`, the Persian font ships with it and
`PCC_OFFLINE_MODE=true` sets `YOLO_OFFLINE`/`YOLO_AUTOINSTALL` so Ultralytics
cannot reach the network.

1. On a machine with internet: `offline\prepare_windows.bat` (installs the
   dependencies *and* stores every wheel in `offline\wheelhouse`).
2. Copy the folder to the offline machine: `offline\install_windows.bat`
   (`pip install --no-index --find-links offline\wheelhouse`).
3. Start it: `run_windows.bat` opens a small window where you choose the port,
   the host (`127.0.0.1` or `0.0.0.0`) and the engine, then press Start.
4. Verify: `python tools/check_offline.py` prints a per-check table and
   `RESULT: ready to run offline`.

Full guide (Persian): [docs/offline-windows.md](docs/offline-windows.md).

### Inference backends (offline)

Folder picking is done in `app/engine/model_paths.py`; everything is read from
`data/models`, so the engine starts on an isolated network.

| `PCC_BACKEND` | Artifact | Runs on |
| ------------- | -------- | ------- |
| `pt` | `data/models/yolov8n.pt` | CPU or CUDA |
| `onnx` | `data/models/yolov8n.onnx` | CPU or CUDA (`onnxruntime-gpu`) |
| `openvino` | `data/models/yolov8n_openvino_model/` | Intel CPU / iGPU / NPU |
| `engine` | `data/models/yolov8n.engine` | NVIDIA GPU (TensorRT) |
| `auto` | first one that exists | TensorRT on a CUDA host, else OpenVINO, else ONNX, else `.pt` |

Export the artifacts once (the script is offline-safe and skips TensorRT when
no GPU is visible):

```bash
python tools/export_model.py --formats openvino,onnx     # CPU friendly
python tools/export_model.py --formats engine --device 0 # NVIDIA GPU
python tools/export_model.py --dry-run                   # only show the plan
```

Then pick one in `.env` (the export script prints the exact lines):

```env
PCC_BACKEND=openvino
PCC_BACKEND_MODEL=            # empty = derived from PCC_MODEL_NAME
```

Install only the runtime you need:

```bash
pip install onnxruntime        # or onnxruntime-gpu
pip install openvino
pip install tensorrt onnx onnxsim
```

`GET /health` reports the backend that was actually loaded
(`detector_backend`, `detector_device`, `detector_model`, `offline_mode`), and
the Settings page shows the same values. A requested backend whose artifact is
missing falls back to `.pt` (or stays disabled) with an explicit error instead
of a traceback.

### Switching to PostgreSQL

One value, no code change:

```env
PCC_DATABASE_URL=postgresql+psycopg://people:secret@localhost:5432/people_counter
```

Create the database, install the driver, then apply the migrations:

```bash
pip install "psycopg[binary]"
alembic upgrade head
```

SQLite databases are created automatically on the next start.

---

## Adding a camera

In the web UI: **Cameras -> Add camera**. Three modes, matching the API:

**Manual (IP / user / pass).** IP address, port (default 554), user name,
password and RTSP path (for example `/stream1`). The url is built for you:

```
rtsp://user:pass@192.168.1.64:554/stream1
```

Special characters in the user name or password are URL encoded automatically,
so `p@ss/word` is sent as `p%40ss%2Fword`.

**Direct RTSP URL.** Paste the complete url, for example
`rtsp://admin:secret@192.168.1.64:554/Streaming/Channels/101`. The credentials
are extracted, encrypted and stored separately - the url itself is stored
without them.

**Video file (simulation).** Pick any video file. This is the easiest way to
test the whole system without a real camera; a file that reaches its end is
looped.

The password is encrypted with a key derived from `PCC_SECRET_KEY`, is masked
in logs, and is never returned by the API (`has_password` is all you get).

---

## Counting lines and areas

Open **Zones**, select a camera and draw on the snapshot:

* **Draw line** - click point A, then point B.
* **Draw area** - click the polygon points, then close it.
* **Select / move** - drag the round handles to adjust the geometry.

Everything is stored in **normalised coordinates (0..1)**, so the same geometry
works at any resolution.

A line direction is **two slots**, `"<A->B><B->A>"`, each one of:

| Slot | Meaning |
| ---- | ------- |
| `I` | counts as **IN** |
| `O` | counts as **OUT** |
| `X` | ignored |

So `IO` counts A->B as IN and B->A as OUT, `IX` counts only A->B as IN, `XX`
ignores the line. Every combination is expressible. The older values keep
working and are expanded automatically:

| Legacy value | Slots |
| ------------ | ----- |
| `A_TO_B` | `IX` |
| `B_TO_A` | `XI` |
| `BOTH` | `IO` |
| `BOTH_IN` / `BOTH_OUT` | `IO` / `OI` |
| `A_TO_B_IN` / `A_TO_B_OUT` / `A_TO_B_IGNORE` | `IO` / `OO` / `XO` |
| `B_TO_A_IN` / `B_TO_A_OUT` / `B_TO_A_IGNORE` | `II` / `IO` / `IX` |

Arrows drawn on the video show which walking direction is counted as **IN**.

An **area** counts entries, exits and the **live occupancy** (how many people
are inside right now). Occupancy is shown per area and summed in the global
summary.

---

## How a crossing is counted

The counting point of a person is the **bottom centre of the bounding box**
(the feet) by default; `PCC_TRACK_POINT=center` switches to the centre.

A crossing requires the track to move **from one side of the line to the
other**, and the movement segment (previous position -> current position) must
intersect the **finite** A-B segment. Touching the line, walking along it, or
crossing only the infinite extension does not count. A sample that lands
exactly on the line is resolved with the track's last known side, so a crossing
is never lost when a track is snapped onto the line.

Further rules:

* A person's bounding box touching the line also counts once (a body can cross
  a line without the feet doing so), with the direction taken from the box
  centre.
* Every track id counts **once per crossing**.
* A **cooldown** (`PCC_COUNTING_COOLDOWN_S`, default 1.5 s) plus a minimum
  displacement prevents a person standing on the line from being counted
  repeatedly.
* The first observation of a track never counts - a crossing needs two
  positions.
* Only the **person class (0)** is counted; cars, bikes and animals are dropped
  before tracking.

---

## Simulation mode

Create the sample video (a person walks across the scene and back):

```bash
python -m app.tools.sample_data
```

This writes `data/sample/sample_walk.mp4`. Add a camera with mode `file`, point
it at that file and draw a line in the middle of the picture - the person is
detected, tracked and counted in both directions. Any other video file works as
well.

---

## Roles and users

| Role | Permissions |
| ---- | ----------- |
| **admin** | everything, including user management, settings and resetting counters |
| **operator** | manage cameras and zones, view and export reports |
| **viewer** | read only: live view and reports |

* The first login with the default admin account forces a password change.
* The **Users** page (admin only) manages accounts and shows the audit log of
  logins, camera and user changes and counter resets.
* Machine clients use API keys instead of a password (`X-API-Key` header).

---

## Reports and exports

`/api/v1/reports/summary` filters by date range, cameras, zone and direction and
returns, in one query, the totals, a time series per interval, per camera and
per zone breakdowns, the peak hours and the event rows. Exports are available
as **CSV**, **Excel** (.xlsx) and **PDF** through `/api/v1/reports/export`.

---

## The HTTP API

```bash
python -m app --no-web --host 0.0.0.0 --port 8000
```

Interactive documentation: `http://<host>:<port>/docs` (`/redoc`,
`/openapi.json`). Health check: `/health`.

### Authentication

```bash
# login
curl -X POST http://127.0.0.1:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"admin123"}'

# use the token
curl http://127.0.0.1:8000/api/v1/cameras \
  -H "Authorization: Bearer <ACCESS_TOKEN>"
```

Machine to machine clients use an API key instead:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/users/api-keys \
  -H "Authorization: Bearer <ACCESS_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"name":"integration"}'

curl http://127.0.0.1:8000/api/v1/cameras -H "X-API-Key: pcc_..."
```

### Endpoints

| Method | Path | Purpose |
| ------ | ---- | ------- |
| GET | `/health` | liveness, engine and detector state |
| GET | `/api/v1/system/hardware` | cpu / ram / disk of the host |
| POST | `/api/v1/auth/login` | login, returns access and refresh token |
| POST | `/api/v1/auth/refresh` | refresh the access token |
| GET | `/api/v1/auth/me` | current user |
| POST | `/api/v1/auth/change-password` | change own password |
| GET/POST/PATCH/DELETE | `/api/v1/users...` | user management (admin) |
| GET | `/api/v1/users/audit` | audit log (admin) |
| GET/POST/DELETE | `/api/v1/users/api-keys...` | API keys (admin) |
| GET/POST/PATCH/DELETE | `/api/v1/cameras...` | camera management |
| POST | `/api/v1/cameras/{id}/test` | test the connection |
| GET | `/api/v1/cameras/{id}/status` | live status of one camera |
| GET | `/api/v1/cameras/{id}/snapshot` | single JPEG frame |
| GET | `/api/v1/cameras/{id}/stream` | MJPEG stream with annotations |
| GET | `/api/v1/cameras/{id}/stream/raw` | MJPEG stream without annotations |
| GET/POST/PATCH/DELETE | `/api/v1/cameras/{id}/lines...` | counting lines |
| GET/POST/PATCH/DELETE | `/api/v1/cameras/{id}/areas...` | counting areas |
| GET | `/api/v1/counts` | global live counters |
| GET | `/api/v1/counts/camera/{id}` | counters of one camera |
| GET | `/api/v1/counts/live` | per camera live rows |
| GET | `/api/v1/counts/stats` | aggregated statistics and timeline |
| GET | `/api/v1/counts/events` | recent counting events |
| POST | `/api/v1/counts/reset` | reset live counters and stored events |
| GET | `/api/v1/reports/summary` | aggregated report |
| GET | `/api/v1/reports/export` | CSV / Excel / PDF download |
| WS | `/api/v1/ws/counts` | live count events (JSON) |
| WS | `/api/v1/ws/cameras/{id}/detections` | live boxes and track ids |

### Examples

```bash
# add a camera with manual fields
curl -X POST http://127.0.0.1:8000/api/v1/cameras \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name":"Front door","mode":"manual","host":"192.168.1.64","port":554,
       "username":"admin","password":"secret","rtsp_path":"/stream1"}'

# add a camera with a direct url
curl -X POST http://127.0.0.1:8000/api/v1/cameras \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name":"Loading bay","mode":"url",
       "url":"rtsp://admin:secret@192.168.1.65:554/stream2"}'

# draw a counting line: A->B counts IN, B->A is ignored
curl -X POST http://127.0.0.1:8000/api/v1/cameras/1/lines \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name":"Main door","x1":0.2,"y1":0.5,"x2":0.8,"y2":0.5,"direction":"IX"}'

# live video in a browser: http://127.0.0.1:8000/api/v1/cameras/1/stream

# live counts
curl http://127.0.0.1:8000/api/v1/counts -H "Authorization: Bearer $TOKEN"

# export a report
curl "http://127.0.0.1:8000/api/v1/reports/export?format=pdf" \
  -H "Authorization: Bearer $TOKEN" -o report.pdf
```

### WebSocket example

```javascript
const socket = new WebSocket("ws://127.0.0.1:8000/api/v1/ws/counts?token=<ACCESS_TOKEN>");
socket.onmessage = (event) => console.log(JSON.parse(event.data));
```

### Webhooks

Set `PCC_WEBHOOK_URLS` to one or more urls. Every persisted counting event is
posted as `{"event": "count", "data": {...}}`.

---

## Building a standalone executable

Two executables are built - **the target PC needs no Python at all**:

| file | what it is |
| ---- | ---------- |
| `PeopleCounter.exe` | the server: API, engine, web UI build, font (and the weights when `data/models` exists at build time) |
| `PeopleCounterLauncher.exe` | a few-MB window that starts `PeopleCounter.exe` on the port you pick (`--port`, `--host`), shows its log and opens the browser |

One click on Windows:

```bat
build_windows.bat            :: dist\PeopleCounter\PeopleCounter.exe + PeopleCounterLauncher.exe
build_windows_onefile.bat    :: dist\PeopleCounter.exe (everything in one file, launcher included)
```

Or by hand:

```bash
pip install pyinstaller
npm --prefix web-ui ci && npm --prefix web-ui run build   # the UI is committed, run this after editing it
pyinstaller build_exe.spec            # the server  -> dist/PeopleCounter/
pyinstaller launcher_exe.spec         # the launcher -> dist/PeopleCounterLauncher.exe
```

The launcher looks for `PeopleCounter.exe` next to itself, in `PeopleCounter/`
or in `server/`; *Browse...* lets you point elsewhere. It remembers everything
in `data/launcher.json` - *Save settings* stores port, host, engine, the browser
switch, the exe path and **auto start** (start the server as soon as the window
opens). Copy the `dist\PeopleCounter` folder (launcher included) to the target PC
and double click the launcher.

Without a launcher the server is still usable directly:
`PeopleCounter.exe --host 0.0.0.0 --port 8080 --no-web`.

The result is `dist/PeopleCounter/PeopleCounter.exe` - the **graphical launcher
and the server in one file tree**:

* double click -> the launcher window (port / host / engine, live log) and the
  server runs inside the same process, so no Python has to be installed,
* `PeopleCounter.exe --port 8080 --no-web` -> behaves like the headless server,
* the bundled folder already contains the web UI build and the Persian font;
  `data/models/yolov8n.pt` is bundled too when it exists at build time,
* `data/`, `logs/`, `reports/` and `.env` live **next to the executable** (a
  frozen build otherwise writes into its temporary unpack folder).

Build it on Windows: PyInstaller does not cross compile. If no weights were
bundled, drop them into `dist/PeopleCounter/data/models/` afterwards.

---

## Development

```bash
python -m pytest                 # the whole suite
python -m pytest tests/test_counter.py -v
python tools/compile_check.py    # parse every file without importing it
python tools/api_smoke.py        # live server smoke test (REST + MJPEG + WS)
python -m ruff check app tools tests
```

The suite covers:

* **counting geometry** - crossings in each direction, jitter and cooldown,
  polygon enter / exit, occupancy, box touching and the totals,
* **line directions** - the slot vocabulary, the legacy values and that the
  counter, the API schemas and the annotator agree,
* **the pipeline** - detection, tracking, counting and persistence, including
  the rule that only humans are counted,
* **the API** - authentication, roles and permissions, camera / zone CRUD,
  counts, statistics, reports and the exports,
* **shutdown** - a live WebSocket must not block a graceful stop.

`tests/test_integration_model.py` additionally runs the **real YOLO model**
against the generated sample video; it is skipped until you create the sample
data with `python -m app.tools.sample_data`.

The change log of the API-first refactor (what was removed, what moved where,
the migration notes) is in [`docs/refactor-2026-12.md`](docs/refactor-2026-12.md).

---

## Project layout

```
app/
  engine/        camera_worker, rtsp, detector, tracker, counter,
                 directions, annotator, camera_manager, event_queue, runtime
  db/            models, session, migrations (Alembic)
  services/      auth, audit, cameras, reports, stats, system, export, webhooks
  api/           app factory, dependencies, ws_manager, v1/routers + schemas
  tools/         sample_data (creates the simulation video)
  config.py      settings (pydantic-settings)
  server.py      the server entry point (`python -m app`)
  webui.py       static build mount / Vite dev server launcher
tests/
web-ui/          React + Vite web UI (Persian RTL)
  dist/          prebuilt UI that the API serves (no Node.js needed at runtime)
  public/fonts/  Vazirmatn, served locally (no CDN)
tools/           export_model, check_offline, launcher_core, api_smoke, compile_check
offline/         prepare_windows.bat (on a connected PC) + install_windows.bat
run_windows.bat  Windows launcher (double click)
run_windows.pyw  the graphical launcher window (Tk, port + engine picker)
run_server.py    headless entry point used by the packaged server exe
build_windows.bat          build dist\PeopleCounter (folder)
build_windows_onefile.bat  build dist\PeopleCounter.exe (single file)
build_exe.spec            the PyInstaller recipe for the server exe
launcher_exe.spec         the recipe for the small launcher exe
build_exe_onefile.spec    the recipe for the all-in-one exe
docs/            refactor notes, run guide, offline-windows guide
.env.example
requirements.txt
build_exe.spec   (PyInstaller)
alembic.ini
```

---

## Troubleshooting

**The video stays black / no detections**
Check `POST /api/v1/cameras/{id}/test`. If the connection works but nothing is
detected, lower `PCC_CONFIDENCE` step by step (0.25, 0.15) and look at the raw
stream (`/stream/raw`) to separate capture from detection. The log file in
`logs/people_counter.log` shows whether the model could be loaded.

**`detector_available: false` in `/health`**
The YOLO weights could not be loaded. Install `torch` and `ultralytics`, then
fetch the weights once (the application never downloads them by itself):

```bash
cd data/models && python -c "from ultralytics import YOLO; YOLO('yolov8n.pt')"
```

**The camera shows "reconnecting"**
The stream is not reachable. The worker retries automatically with an
exponential backoff (1 s ... 30 s). Common causes: wrong credentials, wrong
RTSP path, or a blocked port.

**The server is slow with many cameras**
Lower `PCC_IMGSZ` to 480, reduce the per camera frame rate (`fps_limit`), or
use a GPU (`PCC_DEVICE=0`).

**Counts seem off**
Check that the counting point matches your scene (`bottom` = feet). Check the
cooldown: a person standing on the line is only counted once per cooldown
window. Check the line direction slots - `XX` counts nothing.

**Port 8000 is already in use**
Change `PCC_API_PORT` or pass `--port`.

**Everything is slow right after the model is loaded**
`yolov8n.pt` is about 6 MB and the first inference warms the CUDA/CPU kernels.
The engine logs the loaded device (`YOLO model ready (device=..., imgsz=...)`).
