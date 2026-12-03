# Camera unusual-view experiment

The optional camera Compose profile `cameras` includes the shared analysis worker
`camera-analysis`, which analyses every camera in one process. Open `/cameras/` and use
**Unusual view detection**. This is a visual appearance experiment, not a validated
production-process alarm. Cameras record event-only video:
**Start detection & recording** starts analysis and the video buffer together, and
**Pause detection & recording** stops both. Retention and live preview remain independent.

Each analysis worker holds an exclusive lock on its camera data directory. The
analysis scheduler waits for active steps before releasing the locks when its
loop exits. If initialization fails, the lock is released for the next attempt.

## Saved normal sessions

Analysis uses RGB for both learning and detection. JPEG preparation crops the analysis
area, resizes it and normalizes into one owned contiguous FP32 CHW buffer. NumPy
normalizes in place in the same order as the torchvision reference; ONNX Runtime
reads the buffer without copying it. Each frame owns its buffer. Saved baselines
and session configuration retain a fixed RGB preprocessing marker to reject
incompatible training data. Existing RGB training remains valid.

Both cameras support up to eight independently named normal sessions. Names are
optional and default to `Session 1`, `Session 2`, etc.; an optional comment can
describe any reason for a normal state, including a new permitted object. Sessions
are not associated with a time of day. Thumbnails outline the saved analysis region
and dim the surrounding image; full-frame sessions are labeled **FULL FRAME**.
They use the session's stored ROI, independently of current live selection.
Each card shows a thumbnail, capture time,
frame count and its held-out calibration threshold.

- **Learn new baseline** collects 30–120 frames at the selected 1–4 minute duration
  and replaces the previous saved sessions only after a successful rebuild.
- **Add normal session** retains previous sessions, collects another normal state,
  rebuilds the common bank and starts detection when complete.
- **Replace** collects a replacement for one selected session and retains the rest.
- **Save name / comment** changes metadata without retraining or pausing detection.
- **Delete** rebuilds the remaining sessions and leaves detection paused. Deleting
  the last session clears the baseline. **Rebuild saved sessions** retries training
  without capturing another session and also leaves detection paused.

Capture and rebuilding report separate progress. Rebuilding reprocesses all saved
JPEGs and may take longer as sessions accumulate; inference continues to use one
bounded bank, not one model execution per session. Every fifth frame in each
session is excluded from the memory bank. Calibration uses the maximum of the
per-session 99th-percentile normal scores. These adjacent held-out frames are still
correlated: evaluate independent normal footage and real anomalies after adding
a new state. More accepted appearances can also make similar anomalies less visible.

Sessions must use the same model, input preset, ROI, source dimensions and
preprocessing. Changing ROI, input preset, model, analysis color mode or source dimensions automatically
deletes the incompatible baseline and its normal sessions, including their JPEGs.
Startup configuration mismatches also clear incompatible sessions. New normal-view
learning is then required. Pausing, a temporary camera outage, metadata edits,
threshold changes and confirmation settings retain the saved sessions. Failed
rebuilds retain compatible sessions for retry. A pre-session baseline
continues to work, but has no source training images to extend; create the first
new baseline to enable accumulation. There is no automatic learning of live frames.

Original JPEGs and the catalog live under the existing runtime anomaly mount in
`learning/`; they are never committed. Each camera has its own catalog. Storage is
limited to 4 GiB of published and currently collected JPEGs, with at least 64 MiB
free-space reserve. Interrupted in-progress captures do not replace saved sessions.
Completed sessions and baseline publication use a revision check and a temporary
baseline backup so a power interruption cannot silently pair an unrelated bank
with the saved sessions. A failed rebuild leaves detection paused and the previous
sessions available for retry. History deletion does not delete learning sessions.

## Workflow

1. Point the camera at a fixed scene with normal conditions. Choose a model,
   maximum input size and optionally an analysis area (ROI). Apply any changes
   before learning.
2. Select a **Learning time** from 1–4 minutes, then select **Learn new baseline**.
   Keep the view normal while 30–120 frames are collected, one every two seconds.
   Successful learning replaces the
   previous baseline and saved normal sessions and starts detection. Use **Add normal session**
   to include another normal state while retaining the existing sessions. In anomaly mode, the recording buffer
   is stopped during learning and starts after learning succeeds. Pause cancels collection.
3. Introduce an obvious temporary scene change and observe the score and badge.
   The Confirmation menu selects 1–5 consecutive above-threshold samples to
   confirm an event (initial default: 2). Snapshots are
   spaced by at least 30 seconds during a continuing anomaly.
4. Inspect **Snapshot** and **Heatmap**. The heatmap highlights patch novelty;
   it is not an explanation or segmentation ground truth.
5. Adjust **Threshold multiplier** and select **Apply threshold** (or press Enter) to apply it.
   Values from 0.1 to 20 are accepted; decimals may use a dot or comma. The default is 1.25 times the calibration threshold. Higher values reduce
   sensitivity. Pausing detection also stops event recording in anomaly mode;
   preview remains available. Continuous recording is unaffected by detection controls.

Event snapshots preserve the full-size JPEG corresponding to the analyzed frame
without further resizing or recompression. Heatmap overlays use its full width and height;
their effective detail still comes from the selected model's patch grid.
Pi snapshot mode uses the selected capture resolution (including 3840x2160).
The browser receives a separate 960x540 preview. Frames with other aspect ratios
fit inside that canvas with black bars, preserving the complete field of view.
Native Pi snapshot previews are resized lazily and cached; analysis and recording
retain the source JPEG. Pi video uses its full-size decoder output for analysis
and resizes it only when serving the browser. A WiFi camera can use its main
stream for analysis and a separate substream for the browser.

Learning and detection request
`/api/live.jpg?analysis=1`. The dashboard returns the full source JPEG with
an `X-Camera-Analysis-Source: original-v1` header and decoder-generation token.
The model decodes this original, crops the selected ROI if enabled, and resizes
directly to the effective model input. The worker
rejects a missing source marker, incomplete JPEG, a response above 16 MiB, or a
decoder token invalidated during inference. Event snapshots and overlays use the
same full-size analysis JPEG; no later snapshot is requested for an event.
Full-size video JPEG encoding adds CPU work, and decoding a full JPEG before
model resizing costs more than reading the browser preview. It avoids enlarging
an already reduced image.

The latest 100 events (JPEG, heatmap and JSON metadata) are retained. Completed event videos use the ordinary video retention policy. The recorder
discards ordinary temporary buffer segments only in event-only mode.
Event-only mode produces pre/post-event MKV recordings as described below.
Save important video separately before normal retention expires.

## Implementation

This is a small **PatchCore-style variant**, not the original benchmark model:

- The default frozen ImageNet MobileNetV3-Small uses its first nine feature stages,
  with locally averaged 48-dimensional stride-sixteen patch features. Maximum input selects
  bounds of 768 × 432, 1024 × 576, 1280 × 720, 1536 × 864 or 1920 × 1080;
  an enabled ROI is fitted within those bounds while preserving its proportions.
  Analysis settings do not change capture resolution.
- Up to 8,000 candidate patches and a 1,024-patch greedy coreset
  selected in a seeded 32-dimensional projection.
- Exact FAISS `IndexFlatL2` nearest-neighbor search. Squared distances are converted
  to Euclidean distances before scoring and rendering heatmaps. No original
  PatchCore score reweighting is applied.
- Fixed-shape ONNX models are exported for all five full-frame input sizes during
  image build. Additional dynamic-shape encoders support ROI aspect ratios.
  ONNX Runtime uses XNNPACK if the installed runtime provides it; otherwise it uses
  CPUExecutionProvider. The analysis worker does not import PyTorch: encoders are
  exported to ONNX at image build time and the runtime needs only NumPy, Pillow,
  ONNX Runtime and FAISS (about 280 MB less memory per worker). PyTorch exists only in
  the build stage that exports the encoders and in the separate test image, so the
  runtime image is about 0.5 GB instead of 1.4 GB. Run the camera tests (including the
  PyTorch reference comparisons) with `scripts/test-cameras.sh`; it builds the `test`
  target of `Dockerfile.camera-analysis`. Status reports the actual
  feature engine, distance engine, ONNX provider, feature time and distance time.
- Baselines use one strict schema that records the encoder, source geometry, ROI,
  preprocessing, input size, score aggregation and coreset size. Any mismatch pauses
  monitoring and requires a new normal-view learning run.
- Every fifth frame in each normal session is held out entirely for calibration.
  The base threshold is the largest per-session 99th percentile of held-out scores. The UI margin
  scales it. Adjacent window frames are correlated; this is an initial calibration,
  not a measured false-alarm probability.
- A separate CPU worker reuses the existing preview decoder over local HTTP.
  It requires a JPEG less than 0.2 seconds old and reports unavailable on errors.
  Missing status heartbeats are reported offline instead of normal.
- Pi Video uses one H.264 decoder shared by analysis and browser requests. Native
  JPEGs retain source dimensions at up to 10 FPS. Above 1920x1080, JPEG encoding uses
  two frame workers; smaller modes retain one worker to minimize delay. Pi JPEGs use
  default Huffman tables: one encoder worker falls behind 8 MP capture,
  while optimal per-frame Huffman tables add work without changing decoded pixels.
  The browser's 960x540 resize runs outside the native-frame condition so it cannot
  block the decoder or analysis. A decoder error during resizing rejects the result.
  H.264 recording retains the selected source resolution and FPS; snapshot capture
  and analysis pixel geometry are unchanged.
- Preview decoding uses FFmpeg's `discardcorrupt` and strict `err_detect=explode`.
  The loopback Pi video decoder uses one input thread and `low_delay`, avoiding the
  frame queue introduced by automatic H.264 frame threading. Native H.264 capture
  also enables rpicam's `--low-latency` preset; padded outputs already use the
  separate FFmpeg encoder with `tune=zerolatency`.
  Pi preview selects at most one source frame per 100 ms timestamp bucket, avoiding
  the `fps` filter's lookahead and duplication of low-rate camera frames.
  Recognised decoder/transport errors clear the cached JPEG and suppress analysis
  frames until one second without another recognised error. RTSP has a
  one-frame admission delay (about 100 ms at 10 FPS). Pi uses a 20 ms settling
  window, checked every 20 ms, so diagnostics can invalidate pending images without
  holding the last full-size JPEG until the next low-rate frame arrives.
  Analysis validates the frame's decoder token after inference, before adding a
  learning sample, updating confirmation, or creating an event marker.
  Errors reset the confirmation streak. Existing confirmed video windows remain
  subject to the normal post-window; the original stream-copy recorder is unchanged.
- Cameras and System Health show preview quality, decoder-error count and excluded
  preview frames. Counters reset with the camera dashboard. Logs are rate-limited
  and contain only fixed categories and counters, never raw FFmpeg diagnostics
  that may contain RTSP credentials. A normally encoded visual defect produced
  by the camera itself cannot be identified by this decoder-error filter.

References: [PatchCore source](https://github.com/amazon-science/patchcore-inspection),
[MobileNetV3 weights](https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.mobilenet_v3_small.html).

The CPU inference libraries, exported models and weights are installed during Docker build. Camera
images are processed locally. Analysis does not receive the RTSP URL or Docker
socket. Compose defaults to one CPU and requests a 768 MiB memory ceiling; local
CPU settings can override the default, and effective limits depend on the host
kernel/cgroup support. The worker is off in the default stack because it
belongs to the optional `cameras` profile.

## Runtime files and operations

All learned data is local under each camera's `anomaly/` directory, ignored by Git:
`baseline.npz`, `status.json`, `session.json`, `command.json`, `events/`, and `learning/`.
The Pi camera uses `runtime/pi-camera/anomaly/`, every other camera
`runtime/cameras-extra/<id>/anomaly/`. None of these belongs in Git.
The pretrained backbone is in the image; normal-view memory is runtime state.
A learned baseline and monitoring/paused selection survive worker restarts.
Interrupted collection is cancelled rather than silently resuming with mixed views.

```sh
./scripts/restart-cameras.sh
./scripts/logs.sh camera-analysis
docker compose --profile cameras stop camera-analysis
python3 -m unittest discover -s tests -p 'test_cameras_*.py' -q
```

Settings in `.env.example`:

- `CAMERA_ANOMALY_INTERVAL_SEC=0.2`: detection interval, minimum 0.2 seconds; effective rate is bounded
  by inference and decoder availability.
- `CAMERA_ANOMALY_CONFIRM_FRAMES=2`: consecutive suspicious frames to confirm, clamped to 1–5.
- `CAMERA_ANOMALY_FRAME_GATE=1`: skip the model while the analysed area is unchanged
  (`0` disables it). A thumbnail in the RGB mode is compared with the last fully
  evaluated frame; the previous score and heatmap are reused when the largest 8×8 block
  difference is below `CAMERA_ANOMALY_GATE_BLOCK_DIFF=3.0` intensity units and the mean
  difference below `CAMERA_ANOMALY_GATE_MEAN_DIFF=1.2`. Blocks are used because a small
  object barely moves a global average. RGB compares the largest absolute channel
  difference per pixel, so equal-luminance color changes remain visible. Partial blocks
  at every ROI edge use their actual area. Reused scores require a valid decoder token
  before confirmation or event handling, just like fully evaluated frames.
  A full evaluation is forced when the result is
  older than `CAMERA_ANOMALY_GATE_MAX_AGE_SEC=2.0` seconds, after any command, on a
  source-geometry change, and for every frame while learning. Changes outside the ROI
  are ignored. Thresholds were measured on static Pi frames (consecutive block maxima
  stay below 1.5, drift over two minutes below 3.2) against synthetic objects (a 0.6 %
  wide object of weak contrast gives about 7.5). Status reports `frame_skipped`,
  `frames_skipped`, `frames_evaluated` and the recent `skip_ratio`.
- `CAMERA_ANOMALY_GATE_ADAPTIVE=1`: per-camera thresholds. A noisy sensor or stream can
  exceed the fixed thresholds on a static scene, so the gate never skips: a Zero 2 W with
  OV5647 at 2 Mbit/s measured block differences of 3.9 (median) to 6.2 (95th percentile)
  between consecutive normal frames, and 1 % of frames were skipped (0.85 CPU core of
  analysis). Every comparison of a frame the model judged normal is a noise sample; after
  60 samples the thresholds become the 95th percentile of the latest 300 samples times 1.3.
  They never fall below `CAMERA_ANOMALY_GATE_BLOCK_DIFF` / `_MEAN_DIFF` (a quiet camera, such
  as the Pi camera at 0.5–1.8, keeps them) and never exceed
  `CAMERA_ANOMALY_GATE_BLOCK_DIFF_MAX=12.0` / `CAMERA_ANOMALY_GATE_MEAN_DIFF_MAX=4.0`. On that
  OV5647 camera with its real baseline, the weakest synthetic object the model detected gave a
  block difference of 31.6, so the limit keeps the gate far more sensitive than the model;
  the forced evaluation after `CAMERA_ANOMALY_GATE_MAX_AGE_SEC` still bounds any delay. The
  estimate restarts from the configured values after a worker restart and when the analysis
  area or source size changes. Status adds `frame_gate_block_threshold`,
  `frame_gate_mean_threshold` and `frame_gate_noise_samples`.
- `CAMERA_ANOMALY_NORMAL_FRAMES=60`: startup default, clamped to 20–120 successful
  frames. The 1–4 minute UI selection stores 30, 60, 90 or 120 frames for later runs.
- `CAMERA_ANOMALY_FEATURE_ENGINE=onnx`: the only feature engine.
- `CAMERA_ANOMALY_DISTANCE_ENGINE=faiss`: `faiss` or `numpy` (exact, slower fallback).
- `CAMERA_ANOMALY_THREADS=1`: 1–4 worker threads for cameras without their own model
  settings in the registry; all cameras share the analysis container's
  `CAMERA_ANALYSIS_CPUS` quota (default 2 CPUs). More threads do not guarantee lower latency.
- `CAMERA_ANOMALY_CPUSET=`: optional allowed CPUs for analysis containers.
  `CAMERA_MEDIA_CPUSET=` applies to camera-media (dashboards and recorders). Empty
  values allow all available CPUs.
- `CAMERA_ANOMALY_ONNX_PROVIDER=auto`: `auto`, `cpu`, or `xnnpack`. An explicitly
  requested unavailable XNNPACK provider fails instead of silently using CPU.
- `CAMERA_ANOMALY_JPEG_DRAFT=0`: set to `1` to let Pillow decode a reduced JPEG
  before applying the ROI and model resize. This lowers preparation time for large
  source frames. Changing it invalidates the current baseline.
- `CAMERA_ANOMALY_TOP_K=1`: number of largest patch distances averaged into the
  frame score, from 1 to 20. Changing it invalidates the current baseline.
- `CAMERA_ANOMALY_CORESET_SIZE=1024`: maximum normal-memory vectors, from 256 to
  4096. A camera's own model settings in the registry take precedence over
  these defaults. A newly configured coreset size takes effect at the next learning run.
- `CAMERA_ONNX_RUNTIME_IMAGE=bms-onnx-xnnpack:local` (installation template): ONNX
  Runtime compiled with XNNPACK. When this wheel image is missing, `restart-cameras.sh`
  pulls the published `nomad375/bms-onnx-xnnpack:ort-1.31.1-arm64` on arm64 hosts and
  builds from it directly. Only if the pull fails does it compile `bms-onnx-xnnpack:local`
  (the one-time compile takes hours on a Pi); camera builds then use that local image.
  `CAMERA_ONNX_PREBUILT_IMAGE=` (empty) skips the pull, as does
  `./scripts/03-rpi-cameras-setup.sh --rebuild-onnx`. Set `onnx-cpu` to use the standard PyPI wheel instead
  (also the Compose default when the variable is unset). To force a rebuild, remove
  the image and rerun a camera start script. Manual equivalent:

```sh
docker build -f Dockerfile.camera-onnx-xnnpack -t bms-onnx-xnnpack:local .
CAMERA_ONNX_RUNTIME_IMAGE=bms-onnx-xnnpack:local docker compose --profile cameras build camera-analysis
```

Ordinary `CPUExecutionProvider` is not XNNPACK. See the
[ONNX Runtime XNNPACK provider documentation](https://onnxruntime.ai/docs/execution-providers/Xnnpack-ExecutionProvider.html).

The installation template uses the locally built XNNPACK wheel and two threads with a
two-CPU quota per worker.
The isolated Pi 5 measurement on 2026-11-06 used a locally built XNNPACK wheel,
`CAMERA_ONNX_RUNTIME_IMAGE=bms-onnx-xnnpack:local`, and four threads/four CPUs per
worker. These are deployment settings, not installation defaults. See
[the measured results and source differences](camera-resource-test.md#isolated-pi-5-measurement-2026-11-06).
Measure latency on the target device; neither engine selection nor thread count
guarantees 5–10 FPS at 1280 × 720. Changing the feature encoder can change detection
sensitivity, so relearn and validate both normal scenes and representative anomalies.

To repeat a fixed-frame compute comparison, pause detection and other CPU-heavy
jobs first and keep capture and preview running. `scripts/benchmark-camera-models.py`
times every model on a fixed JPEG set and `scripts/benchmark-camera-threads.py`
compares thread counts on a read-only baseline; neither replaces the live baseline.
Results exclude HTTP frame acquisition, decoder-token validation, event rendering and
video recording.

A 1–4 minute baseline covers only the conditions present during that run. Clouds, daylight,
reflections, curtains and a moved camera can trigger novelty. Relearn when changing
camera position or scene. For a production line, collect representative normal
cycles and separate validation footage, choose an ROI, check missed anomalies and
false alerts, and measure temporal behavior before enabling event-only retention.

Initial window trial (2026-11-05): learned 60 frames. Reflections near the lower
right window triggered alerts at margin 1.25 and 1.75; the local trial was raised
to 3.0. This is manual exploratory tuning, not a validated operating threshold.
A synthetic black image exceeded the learned threshold. A subsequent physical
hand test produced two saved events with scores 3.48 and 3.75 against threshold
1.43; visual inspection confirmed the hand in both snapshots and highlighted
on the heatmap. After removal, the detector returned to normal. Longer normal
scene validation and representative production anomalies are still required.

## Event-only video recording

Cameras record event-only video. Set `CAMERA_EVENT_PRE_SEC=7` and
`CAMERA_EVENT_POST_SEC=10` in the private `.env`, then run
`./scripts/restart-cameras.sh`.

The recorder uses one continuous RTSP connection and FFmpeg's segment muxer
with a five-second target, without audio or transcoding. Completed segments
are kept temporarily under the camera's `recordings/.buffer/`. Camera
keyframes determine actual segment boundaries and event videos may therefore
include a few extra seconds. Reconnection and startup can still leave gaps;
pre-event context is limited to footage already present in the buffer.

Confirmed detections send a recording marker every analysis sample, independent
of the 30-second snapshot cooldown. The event begins 7 seconds before the
first suspicious sample in the confirmed streak and ends 10 seconds after the
last confirmed sample. Overlapping windows merge and continuing anomalies
extend the window. Events longer than five minutes are split to bound staging
space. The recorder retains pending event state and protected segments across
container restarts, then remuxes selected segments into one `event-*.mkv`.

Normal segments expire from the bounded buffer after the pre-window plus an
analysis-delay allowance. Completed event files have the existing
`CAMERA_MAX_AGE_HOURS` and `CAMERA_MAX_STORAGE_MB` retention limits. Buffer,
staging and the active segment are additional to that completed-video budget.
The original camera stream is preserved; 10 FPS applies only to preview.

If analysis is offline, stale, paused, learning or otherwise unable to classify
frames, unchecked video is not saved. During a camera/analysis error in a running
session, ordinary buffered video expires; an already confirmed event still keeps
its post-window when video is available. Explicitly pausing detection or starting
learning stops the event buffer and finalizes any available active event without
waiting for its remaining post-window. Live preview remains available.
Starting again fills a new pre-event buffer; the requested seven-second context
is available only after enough video has arrived. The worker restores linked
recording from the saved monitoring selection on restart. Threshold changes do
not start or stop the session.

The library's **Events only** filter is selected by default in anomaly mode.
Uncheck it to see continuous recordings. Video links appear on snapshot cards once remuxing
finishes after the post-window. A hand test shorter than the detector's
two-sample confirmation may not create an event.

## Deleting saved history

Use **Delete snapshot** on a card to remove its JPEG, heatmap and metadata.
Associated videos remain because a merged video can cover multiple snapshots.
Use **Delete** on a recording row to remove that completed MKV and its recording
metadata; associated snapshots remain.

The library's **Delete saved…** menu offers all snapshots, all completed video
recordings, or both. All-recordings deletion includes historical continuous and
unchecked recordings, even when hidden by the Events only filter. Each action
requires browser confirmation. Clearing saved history keeps the learned model,
threshold settings, live buffer and any recording in progress. New snapshots
and completed pending videos can therefore appear afterwards. In anomaly mode,
pause detection and wait for the recorder to stop before clearing history if
no new history should be created.

The dashboard has write access to the recordings mount for these bounded
deletions. API routes require the existing custom control header and accept only
validated event IDs or top-level MKV filenames. They do not traverse directories
or accept symlink media. Deletion does not invoke shell commands or Docker.

Detection uses a default minimum cycle interval of 0.2 seconds and configurable
confirmation across 1–5 analyzed frames. Actual latency depends on JPEG preparation,
model inference, distance search and frame availability; the sampling target does
not guarantee 5 FPS. Camera/RTSP latency is additional.
The worker waits only for the unused part of the target interval. If processing
already exceeds that interval, it starts the next iteration without an extra pause.
The UI polls analysis every 0.25 seconds. Normal-view learning samples one frame
every two seconds for the selected 1–4 minute duration.
The 30-second snapshot cooldown applies within a continuing anomaly; a new
confirmed anomaly after a normal sample can save a new snapshot immediately.

### Analysis model selection

Both camera pages offer the two backend models below. No retired model identifiers
or hidden menu entries are retained.

| Model | Features | Heatmap stride |
| --- | --- | --- |
| MobileNetV3 | MobileNetV3-Small first nine feature stages, FP32, 48 channels | 16 |
| MobileNetV4 ConvSmall ×0.5 | FP32, 48 channels | 16 |

MobileNetV4 uses the pretrained timm `mobilenetv4_conv_small_050.e3000_r224_in1k` weights.
All encoder files are exported during the image build, so live inference does not
download weights.

Switching models pauses detection and event recording and requires **Learn normal
view** again. Scores, thresholds and learned patch memory are specific to the selected
model. Validate representative normal conditions and real anomalies in the target
scene before relying on event retention.

### Analysis area (ROI)

Both camera pages use the same ROI controls. Select **Select area**, then drag a
rectangle over the live preview. The draft rectangle does not affect analysis
until **Apply area** is selected. **Cancel** discards the draft. **Full frame · apply**
removes an applied ROI and restores full-frame analysis. The browser preview,
camera capture settings and video recording field of view remain unchanged.

The selection is stored as normalized coordinates of the original source frame,
not as pixels of the 960x540 browser preview. Preview padding and responsive display
scaling are removed when mapping the selection back to the source. Each side must
cover at least 1% of the source, remain inside the frame, and produce an effective
model input with both sides at least 32 pixels. Very narrow rectangles may therefore
need a larger maximum input or a wider selection.

With an ROI, **Maximum input** selects the bounding dimensions of the model tensor.
The crop keeps its own aspect ratio rather than being stretched to 16:9. For example,
the 768x432 maximum reduces larger crops to 576x432 for 4:3, 432x432 for a square,
or approximately 346x432 for 4:5. Smaller crops retain their native pixel dimensions:
a 1722x1051 crop stays 1722x1051 with a 1920x1080 maximum. ROI pixels are never
upscaled. The status shows the actual input dimensions
and heatmap grid. Rounding to whole pixels can introduce a small aspect difference.
Without an ROI, the selected full-frame preset dimensions are used directly.

Apply the final area and maximum input, then select **Learn normal view**. Applying
a different ROI pauses detection and event-only recording, clears the confirmation
streak and requires new normal-view learning. Changing source dimensions also
invalidates the baseline. No new learning starts automatically.
Baselines saved with enlarged ROI dimensions are rejected and require new learning.

All baselines use format version 6 and record the normalized ROI (or full frame),
`roi-original-aspect-v1` preprocessing revision, source dimensions and effective
model dimensions. A bank for another region, input, encoder or source geometry
cannot enable detection.

Event snapshots still save the complete original JPEG. The heatmap is mapped back
only into the selected region of the complete image; pixels outside that region
are not highlighted. Event video still includes the complete camera frame.

An ROI can exclude irrelevant background motion and give useful objects more of
the model's input pixels. It does not guarantee fewer false alerts or better defect
detection: lighting inside the area and objects crossing its edges still need
validation. Cropping alone at the same effective input dimensions does not reduce
the convolution or nearest-neighbor workload. For speed, combine a tighter ROI
with a smaller maximum input. For a 16:9 source, an area covering half its width
and height at 768x432 can retain roughly the same scene detail as the complete
frame at 1536x864 while using one quarter of the model input pixels. The full JPEG
is still transferred and decoded, so complete-cycle latency will not necessarily
improve by the same factor.

### Model input size

Both camera pages offer five **Maximum input** presets. They are fixed 16:9 model
dimensions for full-frame analysis and maximum bounds for an enabled ROI. The
table lists full-frame heatmap grids; an ROI's grid follows its effective dimensions.
After the live source dimensions are known, the menu hides presets larger than the
actual source. If the source is smaller than the minimum preset, 768x432 remains
available as a fallback; full-frame processing upscales to it but gains no image detail.

| Input (width x height) | MobileNetV3 / MobileNetV4 grid |
| --- | --- |
| 768x432 (default) | 48x27 |
| 1024x576 | 64x36 |
| 1280x720 | 80x45 |
| 1536x864 | 96x54 |
| 1920x1080 | 120x68 |

Select a value and press **Apply size**, then **Learn normal view**. Changing input
size stops detection and event-only recording until learning completes. Settings
are isolated per camera and persist across worker restarts. Continuous recording
and live preview remain available independently.

Without an ROI, the full analysis image is resized to the selected width and height.
A 16:9 source keeps its proportions; other full-frame aspect ratios retain the
existing resize behavior. An enabled ROI is cropped first and fitted to the
selected bounds while preserving its own proportions, without upscaling. Camera
capture/recording resolution remains independent. Both video and snapshot analysis use
the full source JPEG directly. Full-frame inputs larger than the source image still
upscale it without adding detail; an enabled ROI never does. Event snapshots and overlays use the matched
full-size source frame, independently of this analysis-input limit.
Higher presets increase CPU, memory and latency.
Pairwise patch distances are computed in bounded batches. Rebuilding saved sessions
processes JPEGs one at a time and selects at most 8000 candidate vectors, sharing
the candidate budget equally between sessions. Full-resolution feature frames are
not accumulated in RAM. The final coreset remains bounded by the configured size.
Learning never uses fewer frames automatically.

Baselines use strict format version 6. A baseline from another model, input size,
source geometry, ROI, preprocessing mode, Top-K setting or JPEG Draft setting cannot
enable detection. Unsupported session values reset to current defaults and require
new normal-view learning.

### Consecutive-frame confirmation

The **Confirmation** dropdown sets 1–5 consecutive analyzed frames above the
threshold. It applies immediately and does not require new baseline learning.
One frame reacts faster to short changes and is more prone to false alerts.
Higher counts filter isolated spikes but can miss brief events. These are analyzed
frames, not the camera's video FPS; inference speed determines the real delay.

The applied value is acknowledged by the worker and saved independently for each
camera in its runtime session. This overrides `CAMERA_ANOMALY_CONFIRM_FRAMES`,
which supplies the initial default (2). The current confirmation streak resets
when the setting changes; baseline, threshold multiplier and monitoring state
are retained. Input-size, threshold and confirmation requests are serialized by
the UI while awaiting worker acknowledgment.

### Offline model comparison

Use `scripts/benchmark-camera-models.py` for timing all supported models on a fixed
JPEG set. Use `scripts/benchmark-camera-quality.py` with a frozen policy manifest
for labelled normal/anomaly evaluation. Both scripts use the same current model
registry as the worker and never modify live baselines.

Timing alone does not establish anomaly quality. Keep training and test frames
disjoint, lock the threshold policy before evaluation, and validate real defects
and lighting changes from the target scene.

### CPU threads and limits

`CAMERA_ANOMALY_THREADS` selects 1–4 analysis threads (default 1), configuring
FAISS and the selected ONNX provider. XNNPACK uses its own thread pool;
the ONNX intra-operation pool stays at one thread when XNNPACK is selected.
`CAMERA_ANOMALY_CPUS` sets the worker's Docker CPU quota (default 2.0).
A camera's own `threads` model setting in the registry overrides the default thread count.
Keep the CPU quota consistent with the thread count when benchmarking. More threads
can add overhead and do not guarantee lower latency, especially with both cameras
or other host workloads active. These settings do not require baseline learning.
Worker status reports `inference_threads` alongside input size and cycle time.

CPU affinity is separate from the CPU quota and library thread count.
`CAMERA_ANOMALY_CPUSET` selects allowed CPUs for the shared analysis worker;
`CAMERA_MEDIA_CPUSET` selects allowed CPUs for camera-media (every camera's dashboard,
including the live FFmpeg decoder, and recorder). Defaults are empty to allow every
available CPU, including on hosts with fewer cores.

For a four-core Pi 5, an optional starting point in the local `.env` is:

```dotenv
CAMERA_ANOMALY_CPUSET=2-3
CAMERA_MEDIA_CPUSET=0-1
```

This keeps analysis on cores 2–3 and the camera media pipelines on cores
0–1. All cameras' analysis still competes within the worker. The masks do not reserve
exclusive cores: other host services and kernel work can still use them. Choose
thread counts and quotas deliberately, then compare complete detection cycles
under the same recording load; a split can slow media processing or analysis.
Recreate the camera containers after changing affinity; no image rebuild
or new baseline learning is needed.

The native `bms-pi-camera.service` source and its `rpicam` children run outside
Docker and are not constrained by these Compose settings. On a cgroup v2 host
with the `cpuset` controller enabled, include that source in the media partition
without restarting capture:

```sh
sudo systemctl set-property bms-pi-camera.service AllowedCPUs=0-1
systemctl show bms-pi-camera.service -p AllowedCPUs -p EffectiveCPUs
```

Check that `EffectiveCPUs=0-1`; parent cgroups can further restrict the requested
mask. Without `--runtime`, systemd persists this property across reboots. It also
survives `scripts/pi-camera-host-setup.sh`, which replaces the base unit but leaves
systemd's property drop-ins intact. To clear this service-specific restriction,
run `sudo systemctl set-property bms-pi-camera.service AllowedCPUs=` and check
`EffectiveCPUs` again; the service then inherits the CPUs allowed by its parent.

`scripts/benchmark-camera-threads.py` compares 1/2/2/1 thread blocks on a fixed JPEG
and read-only baseline inside the anomaly image. It checks score/heatmap equivalence.
Match the baseline's `--model`, `--size`, `--roi`, `--jpeg-draft` and `--top-k`.
`--threads 1 2 3 4` tests these counts in forward and reverse order; the default
remains 1/2/2/1. The report includes effective ROI dimensions and CPU affinity,
so thread counts can be interpreted against the CPUs actually available.
Do not run builds/tests or change camera controls during performance trials. These short
trials are indicative and should be repeated for deployment-wide capacity planning.

### Pi snapshot capture and exposure

The Pi camera page has **Pi camera capture** controls. Choose Video (the existing
H.264 source) or Snapshots. Video shows resolution and FPS controls and applies
automatic exposure. The Sony IMX415 output presets are 16:9: 640x360, 1280x720,
1920x1080, 2560x1440 and 3840x2160. All use the same full-sensor readout (the sensor has
a single 3864x2192 mode at up to 15.75 FPS). Video offers 5/10/15 FPS; settings saved for
another sensor (for example the former IMX219's 4:3 sizes) fall back to the defaults.
Video preview remains capped at 10 FPS. Resolution is selectable in both modes.
Snapshot mode shows resolution, a 100/200/500/1000 ms interval and Auto or a fixed exposure from 1/5000 s (0.2 ms) to 1/25 s (40 ms), including 1/2000 s (0.5 ms).
The range applies to manual exposure; Auto remains available. Shutter values are
passed to rpicam in microseconds. Fixed exposure must
not exceed the selected frame interval. The UI shows requested exposure, not a
measurement of sensor metadata. Gain/white balance remain automatic. Resolution
is a shared capture setting: it can be changed directly in either mode. Saved
snapshot videos use the selected snapshot resolution. No settings change until
Apply is clicked.

The host fixes `rpicam-vid --mode 3864:2192:10:P` for the installed IMX415,
independently of output dimensions; `/boot/firmware/config.txt` loads it with
`dtoverlay=imx415,cam0`. To use another sensor, set `PI_CAMERA_SENSOR_MODE` in a systemd
service override to its full-view mode (and adjust the output presets in
`capture_settings.py`). When the sensor's aspect ratio is within 2 % of the output's,
`--roi` centre-crops the sensor to it: for 16:9 the IMX415 loses 0.8 % of its height and
no second encoder is needed. Otherwise the ISP resizes the full image, with even-pixel
rounding, and the output gets black side bars to preserve the aspect ratio. Direct (cropped or full-aspect) snapshots use native
MJPEG; padded outputs pass uncompressed YUV in NUT through FFmpeg and encode once
as JPEG (snapshots) or H.264 (video). NUT carries dimensions and timestamps and
removes hardware row padding; bare YUV output must not be interpreted as tightly
packed pixels. The host therefore requires `ffmpeg` as well as `rpicam-vid`.
Snapshots produce independent JPEGs without continuously encoding H.264. The dashboard and analysis
consume fresh JPEGs directly, bypassing FFmpeg preview decoding. A frame sequence
and host receive timestamp prevent duplicates/stale images entering the recorder.
The capture device stays open while consumers are active, rather than reopening
it for each photograph. Snapshots use the source's configured capture resolution.

The recorder keeps a time-bounded disk ring under `.snapshot-buffer/` and protects
pre/post-event JPEGs with hard links. At event completion, a background single
FFmpeg worker encodes H.264 MKV, using timestamps to preserve elapsed time and the
selected nominal snapshot FPS. The export timeout scales with frame count, up to
one hour for long, high-resolution events. There are at most two queued exports plus the
current event; long events split at 300 seconds. Normal frames expire after
pre-window + post-window + 10 seconds. Protected JPEGs and metadata survive an
interrupted export and are retried at recorder restart; failed exports retain raw
frames for diagnosis and stop accepting new event windows until recorder restart,
with an explicit export-failed status to avoid unbounded failed-event storage. These temporary/protected frames are additional to the
completed-video storage budget. Event exports can temporarily increase CPU use.
Continuous recording in snapshot mode similarly collects JPEG clips then encodes
them at the configured clip duration. Existing playback/download/history routes
continue to use H.264 MKV recordings.

Applying capture settings restarts the source and pauses detection (and event-only
recording). Check the image and learn the normal view again if exposure/capture
changes affect appearance. Existing baselines are retained. Source settings are
local runtime state in `/var/lib/bms-pi-camera/config.json`; the installer creates
it through systemd StateDirectory. The app-side mirror is runtime state at
`runtime/pi-camera/control/capture.json`. Neither file belongs in Git. The existing
`/run/bms-pi-camera-mode.json` remains an ephemeral benchmark override. Resolution
matrix tests require Video mode and Auto exposure.

Wi-Fi capture mode and exposure are unchanged; these controls are only shown for
the native Pi source. The source control API listens only on loopback; the camera
dashboard validates and forwards capture changes with the usual control header.

After an unclean shutdown, snapshot exports resume from protected event frames.
If every JPEG referenced by an event is empty or missing, no video can be recovered.
The recorder moves that event to `recordings/.snapshot-recovery/` with its original
metadata and a `recovery-error.json` explanation, then continues recording. These
runtime files are retained for inspection and are not retried on every restart.
Other export failures retain protected frames and report `Export failed`.
