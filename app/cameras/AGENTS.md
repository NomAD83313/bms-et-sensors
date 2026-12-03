# AGENTS.md — app/cameras

Camera stack: recording, live dashboard and anomaly detection for RTSP (Wi-Fi) and
Raspberry Pi CSI cameras. Complements the root `AGENTS.md`; the root rules apply here
(answer the user in Russian, code and comments in English, minimal scoped changes, never
commit `runtime/` or secrets).

Architecture and module map: `docs/cameras.md` ("Code architecture", "Camera modules"); read it
before structural changes. Detection details: `docs/camera-anomaly.md`.

## Rules

- Keep the worker torch-free. Never import torch/torchvision/timm outside the exporter
  and tests.
- Settings, control files and logs are per camera (`name`); never share state between
  cameras, and never start two workers on one data directory.
- Restarting `camera-analysis` aborts any learning session in progress. Check the
  camera `status.json` state (`learning`/`training`) before recreating it.
- One camera's Start/Stop must never stop a shared container.
- Registry and hub files contain RTSP credentials: never print, log or copy them.
- Keep Raspberry Pi 5 resource limits (`mem_limit`, `cpuset`) and low-overhead polling.
- Runtime state lives under `runtime/` (gitignored). Adding a mounted path means
  classifying it and updating `.gitignore` in the same change.
- Add or update tests for behaviour changes, and update `docs/cameras.md`.
- `anomaly_worker.py` imports `control`, `anomaly_control` and `patchcore_lite` by their flat
  names on purpose: the tests load it with `load_isolated_module` and substitute those
  modules. New dependencies there need the `try: from .x … except ImportError` form.
- `zero_wifi_setup.py` runs on Zero nodes as root (Wi-Fi fallback hotspot and setup page,
  `docs/camera-zero2w.md`); standard library only, every `nmcli` call as an argument list.
- `pi_source.py` runs on the host with only `capture_settings.py` next to it
  (`scripts/pi-camera-host-setup.sh`); it must not import other modules of this folder.

## Tests and commands

- `./scripts/test-cameras.sh` builds the `test` image target and runs all camera tests
  (includes the PyTorch reference tests; they are skipped without torch).
- Host: `python3 -m unittest -b -q tests.test_cameras_manager tests.test_svcctl_cameras`
  (manager and controller tests run without numpy/torch; `./scripts/test-local.sh <modules>`
  does the same where `.venv` exists).
- UI tests: `node tests/cameras_health_ui.js` (and the other `tests/cameras_*_ui.js`).
- Restart (and rebuild) the cameras: `./scripts/restart-cameras.sh`; it refuses while a
  camera is learning. Pi host source alone: `./scripts/pi-camera-host-setup.sh`.
- Setup (Pi): `./scripts/03-rpi-cameras-setup.sh`; ONNX XNNPACK image:
  `./scripts/build-camera-onnx-xnnpack.sh`.
- Measure: `./scripts/benchmark-cameras.py` (whole camera stack, per component).

## Known issues

- Thingino main stream (2304×1296) truncates keyframes (~88 KB) and causes decoder
  errors; the fix is on the camera side (lower resolution/bitrate of stream 0).
- Zero 2 W source nodes: the first node (`zero-1`, Sony IMX415) runs since 2026-11-13;
  target is three or four nodes. Node setup: `docs/camera-zero2w.md`.
