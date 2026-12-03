# Cameras (optional Docker profile)

The camera workspace is available at `/cameras/`: add RTSP sources, select a camera, and
start/stop it independently. Each camera keeps its own ROI, normal sessions, baseline and
event recordings. Two containers serve the whole installation, in the Compose profile
`cameras`; adding cameras does not add containers:

- `camera-media` runs one recorder and one dashboard process per camera, serves the UI on
  port 8082 (proxied by nginx at `/cameras/`) and owns the camera registry;
- `camera-analysis` analyses every camera in one process.

Build and start (or restart after an update) with:

```sh
./scripts/restart-cameras.sh
./scripts/logs.sh camera-media
```

The registry is the private runtime file `runtime/camera-manager/cameras.json` (mode 600;
it holds RTSP credentials and is never tracked); `config/cameras.example.json` is its
installer template. Cameras are added, edited and removed in the UI, and RTSP addresses
never go into `.env`. Removing a camera keeps its data directory. Data lives under
`runtime/pi-camera/` for the Pi camera and `runtime/cameras-extra/<id>/` for every other
camera (ignored by Git). The script refuses to restart while a camera is learning, because
a restart aborts learning.

System Health shows one **Cameras** block with a line per camera. Its Start/Stop/Restart
controls the application containers; individual cameras are started and stopped in the
camera workspace (or as `cam-<id>` targets of service-controller). Start/Stop affects
central processing, not a remote sensor's power. Stopping pauses detection; starting opens
the camera workspace, where detection can be enabled again.

To relay each remote RTSP source over one network connection, enable the optional
MediaMTX hub:

```sh
./scripts/restart-camera-hub.sh
```

This adds one `camera-hub` container. Recorder and preview read its local RTSP path, with
no transcoding; the local CSI source bypasses the hub. Add cameras using their original
RTSP URLs; the manager updates hub paths automatically. Managed RTSP sources produce at
most five full-resolution analysis JPEGs per second, shared with browser preview; the
original stream-copy recording keeps its source frame rate. The hub opens an upstream only
while it has readers and closes it three seconds after the last reader leaves. Both RTSP
and the management API bind to loopback. `config/camera-hub.example.json` is the tracked
template; generated `runtime/camera-hub/mediamtx.yml` is private runtime state containing
source credentials. The enabled marker `runtime/camera-hub/enabled` makes the camera
scripts include the overlay, and Health's Cameras control starts/stops the hub with the
media and analysis containers. See the
[Zero 2 W migration and current implementation](camera-zero2w-plan.md).

The dashboard is available to reachable LAN clients without authentication.
Credentials are never sent to the browser or application logs; local Docker
administrators can inspect process arguments.

## Recording

Recordings use FFmpeg stream copy without audio. Defaults are 60-second clips, 24-hour
retention and 10240 MiB of completed clips per camera; configure these with
`CAMERA_CLIP_SECONDS`, `CAMERA_MAX_AGE_HOURS` and `CAMERA_MAX_STORAGE_MB`.
`PI_CAMERA_RECORDING_DIR` can move the Pi camera's recordings to a dedicated disk.
Limits are checked between clips. Interrupted partial clips are discarded on recorder
startup. Missing or empty segments in a recovered event are skipped; an expired event with
no video is released so it cannot trap the recorder in a restart loop.

Cameras record event-only video: normal video stays in a short buffer and is discarded;
confirmed anomalies retain `CAMERA_EVENT_PRE_SEC=7` seconds before and
`CAMERA_EVENT_POST_SEC=10` seconds after, rounded to camera keyframes. Repeated anomalies
extend the event. Buffered video expires even if analysis is paused, learning or
unavailable. **Start detection & recording** and **Pause detection & recording** control
both analysis and the recording buffer. Learning stops the event buffer and restarts it
with detection after success. Pausing finalizes any available event video without waiting
for the remaining post-window. Recorder state uses a heartbeat; a missing heartbeat is shown
as offline after 15 seconds, and after six seconds without video progress the recorder
reports Connecting.

Camera history controls provide Delete on video rows, Delete snapshot on event cards, and
**Delete saved…** for all snapshots, all recordings, or both. Deletion requires
confirmation and preserves the learned model, settings and active buffer.

## Preview and detection

Live preview uses a 960x540 browser canvas, with bars for other aspect ratios; 16:9 frames up
to 1280 px wide (such as a 720p analysis stream) are sent unchanged and scaled by the browser. The
browser requests frames at up to 10 FPS, one request at a time, and pauses requests in
hidden tabs. Learning and detection receive the full source JPEG and resize it directly to
Model Input, so browser preview resolution does not limit analysis detail. Preview decoding
rejects recognised corrupt packets/frames and suppresses analysis during decoder recovery;
Cameras and System Health show decoder-error and excluded-preview-frame counters.
Both local video and RTSP previews release decoded JPEGs after a short 20 ms settling
period, checked every 20 ms, without waiting for another camera frame.
A Zero node with the analysis stream enabled (`analysis_fps` 1–5, capture panel) sends
camera-encoded M-JPEG on `/analysis`; the shared preview copies those JPEGs
for analysis and the browser instead of decoding the H.264 main stream, which event video
still records. See [Zero 2 W camera node](camera-zero2w.md#exposure-bitrate-and-analysis-stream).
The capture panel groups controls and applied values under `/cam`, `/analysis`, and
**Sensor** on Zero nodes that support both paths. `/cam` has the main resolution, frame
rate, and H.264 bitrate. `/analysis` has its own frame rate, resolution and JPEG quality.
Its measured bitrate uses the JPEG payload received over a rolling five-second window.
The dashboard derives it from the preview reader and excludes transport overhead.
Its resolution can match `/cam` or use a smaller size. Switching analysis sources or
changing the analysis resolution or JPEG quality requires learning a new baseline.
The sensor's exposure and rotation apply to both streams. When `/analysis` is off, its
line identifies `/cam` as the source for preview and detection.
If the selected exposure is unavailable for the current capture settings, the panel
selects Auto and waits for **Apply capture settings** before sending the change.
For supported IMX415 sources, the capture status shows the current sensor exposure in
milliseconds and the current analogue gain for whichever of the two is on Auto, and refreshes it with the capture settings every five seconds.

**Unusual view detection** uses a lightweight PatchCore-style model (MobileNetV3 or
MobileNetV4 ConvSmall ×0.5). Learn a normal view, then inspect anomaly scores and event
snapshots. Applying a different model pauses detection/event recording and requires new
normal-view learning. Visual analysis has a default minimum cycle interval of 0.2 seconds;
the Confirmation menu selects 1–5 consecutive suspicious analysed frames (default 2).
Normal-view learning collects 60 frames over approximately two minutes by default. All
choices require scene-specific sensitivity validation. See
[camera anomaly setup and limitations](camera-anomaly.md).

## Raspberry Pi CSI camera

On Raspberry Pi OS with systemd, install the camera tools before running
`restart-cameras.sh`; the script then registers the CSI camera as `pi` (on a new
installation) and installs or updates its host source:

```sh
sudo apt-get install --no-install-recommends rpicam-apps-core rpicam-apps-encoder ffmpeg
./scripts/restart-cameras.sh
```

`./scripts/pi-camera-host-setup.sh` installs or updates the host source alone; it restarts
it only when its files changed. The host service `bms-pi-camera` opens the CSI camera once
and shares a loopback-only MPEG-TS stream at `http://127.0.0.1:8084/stream.ts` in Video
mode. Snapshot mode shares JPEG frames through `/snapshot.jpg` and encodes H.264 only when
saving clips. Native host libcamera/rpicam libraries avoid container/kernel mismatches.
Pi 5 uses libx264 software encoding in Video mode; installation defaults are 1280×720,
15 fps, 2 Mbit/s, with one-second keyframe intervals. Saved capture settings may override
these defaults. The installed module is a Sony IMX415 (`dtoverlay=imx415,cam0` in
`/boot/firmware/config.txt`); its 16:9 presets go up to 3840×2160 at 15 fps. See the
[Raspberry Pi camera software documentation](https://www.raspberrypi.com/documentation/accessories/camera-software.html).
The host source starts capture on demand and releases the camera and encoder after the last
consumer disconnects. Host source logs: `journalctl -u bms-pi-camera`. To stop the cameras
completely:

```sh
docker compose --profile cameras stop camera-media camera-analysis
sudo systemctl disable --now bms-pi-camera
```

Camera CPU/RAM measurement: see [the resource test procedure](camera-resource-test.md)
and `./scripts/benchmark-cameras.py --help`.

## Code architecture (from `app/cameras/AGENTS.md`)

Two containers in the Compose profile `cameras` (started by `scripts/restart-cameras.sh`):
`camera-media` (`camera_manager.py`) and `camera-analysis` (`analysis_service.py`).
The manager serves one UI/API on port 8082 (nginx `/cameras/`) and supervises an
independent `recorder.py` + `dashboard.py` process group per camera. Per-camera dashboards
listen on ephemeral loopback ports; only the manager is exposed. Individual processes
remain isolated; the container does not share their Python heaps.

The private registry is `runtime/camera-manager/cameras.json` (mode 600, RTSP credentials);
never expose its URLs in public status or logs. The manager writes the analysis list
`runtime/camera-manager/analysis.json`; registry updates add or remove analysis workers
without restarting the others. Per-camera `camera-stopped` markers prevent analysis after
Stop. State directories are identical in both containers: `/data/pi` (built-in CSI camera,
host `runtime/pi-camera`) and `/data/extra/<id>` (every other camera, host
`runtime/cameras-extra/<id>`).

`camera-analysis` runs one `AnomalyWorker` (`anomaly_worker.py`) per camera. Each camera has
at most one step in flight on its own pool thread, kept stable for native allocator reuse;
network waits and training do not block the scheduler heartbeat or other cameras.

service-controller: the `cameras` target starts/stops the containers (hub, media, analysis);
`cam-<id>` targets are forwarded to camera-media and stop only that camera's processes.

Optional `docker-compose.camera-hub.yml` adds one MediaMTX relay (`camera-hub`),
enabled by `scripts/restart-camera-hub.sh` (marker `runtime/camera-hub/enabled`).
`stream_hub.py` writes the private runtime configuration atomically; MediaMTX watches the
mounted directory and reloads paths. The registry retains original RTSP URLs; both media
consumers use the local relay URL. CSI sources bypass it. Paths are pulled on demand, once
per camera regardless of reader count. Cameras with a BMS capture agent also get
`<id>/analysis`, the relay of the node's optional analysis stream (`CAMERA_ANALYSIS_URL`). Never publish the hub config or source credentials.

The Pi CSI camera's source runs on the host: systemd `bms-pi-camera` (`pi_source.py`,
rpicam-vid) on 127.0.0.1:8084, installed by `scripts/pi-camera-host-setup.sh`.
Containers use host networking and `cpuset` (media cores 0-1, analysis cores 2-3).
Detection details: `docs/camera-anomaly.md`; plan for remote nodes: `docs/camera-zero2w-plan.md`.

## Camera modules

- `patchcore_lite.py` — PatchCore-style detector: NumPy + ONNX Runtime (XNNPACK) + FAISS.
  Baseline is `baseline.npz` (version-tagged; bump on format change). **No PyTorch at
  runtime** — it exists only in the `exporter` and `test` Docker stages.
- `frame_gate.py` — skips analysis of unchanged frames (RGB ROI thumbnail block diff,
  including partial edge blocks). Imports
  numpy/PIL lazily so host tests keep running.
- `anomaly_worker.py` — one camera's analysis loop; exclusive `.worker.lock` per data dir
  (`WorkerLocked`), error log throttled to once per minute, legacy baseline migration.
- `analysis_service.py` — shared runner: `parse_cameras`, `load_cameras`, `build_workers`,
  `Scheduler` (round-robin by due time, offline retry 2 s).
- `camera_manager.py`, `web/fleet.*` — registry (`validate_camera`, `CAMERA_ID`,
  `MODEL_OPTIONS`), public UI/API, process-group supervision and streaming proxy. HTTP streaming preserves ranges and frame tokens.
  Stop persists before process shutdown and pauses analysis while preserving learning.
- `source.py`, `preview_quality.py` — FFmpeg input options, `FFMPEG` prefix, `stop_process`,
  capture settings, `analysis_stream_url` (Zero M-JPEG analysis stream while enabled); `DecodeGuard` drops frames after decoder errors (1 s cooldown).
- `clips.py` — clip retention (`prune`) and FFmpeg progress parsing shared by the recorder modes.
- `files.py`, `environment.py` — atomic JSON/text writes; recording settings read from the
  environment with one default each (`recording_mode`, `event_windows`, limits).
- `control.py`, `anomaly_control.py` — file-based control/heartbeat between dashboard and
  worker (functions take an optional `directory`). `anomaly_control.MODE_AFTER_ACTION` is the
  single table of analysis actions; the dashboard derives its routes from it.
- `learning_sessions.py`, `roi.py`, `capture_settings.py`, `model_profiles.py`,
  `event_recording.py`, `snapshot_recording.py`, `history.py` — learning, ROI, settings,
  clips and history.
