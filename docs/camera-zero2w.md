# Zero 2 W camera source

The first deployed node runs Raspberry Pi OS Lite 64-bit Trixie with a Sony IMX415.
It provides `rtsp://<node-ip>:8554/cam` to the Pi 5 camera manager.

```
IMX415 -> native MediaMTX on Zero (hardware H.264) -> shared MediaMTX on Pi 5
       -> camera-media (preview/recording) -> camera-analysis (normal-view detection)
```

There is no Docker or detector on the Zero. The central camera containers stay
`camera-media`, `camera-analysis` and the `camera-hub` relay, whatever the node count. Native MediaMTX handles capture, hardware encoding and RTSP together;
no separate rpicam-vid or FFmpeg process is needed on the source node.

## Installation

Copy `scripts/install-zero-camera.sh`, `config/zero2w-camera.example.json`,
`config/zero2w-wifi-setup.example.json`, the `config/bms-zero-*.service.in` templates, and
`app/cameras/zero_control.py`, `app/cameras/capture_settings.py` and `app/cameras/zero_wifi_setup.py`
to the node, preserving their relative paths.
Before installation, add `dtoverlay=imx415` to `/boot/firmware/config.txt`, reboot, and
confirm that `rpicam-hello --list-cameras` reports the IMX415. Do not add the `cam0`
parameter on a Zero 2 W; it selects a Compute Module camera route. Then run:

```bash
sudo BMS_CAMERA_SETUP_PASSWORD='...' ./scripts/install-zero-camera.sh <camera-user>
```

The installer pins MediaMTX 1.21.3 and verifies the downloaded ARM64 archive's SHA256.
It installs `/usr/local/bin/mediamtx`, `/var/lib/bms-zero-camera/mediamtx.json`,
`/opt/bms-zero-camera/zero_control.py` with its validator, and the
`bms-zero-camera.service` / `bms-zero-camera-control.service` systemd units. Repeated installation preserves the node's
existing camera configuration and restarts its service. No credentials are stored
in these repository templates. Node configuration and downloaded binaries are
runtime installation files and are not copied back into Git.

The example permits RTSP reading only from `10.42.0.1` and localhost. Adjust
`authInternalUsers[].ips` in the node configuration if the central AP address changes.
It disables other streaming protocols, publishing and the MediaMTX management API.
A separate restricted HTTP agent serves only capture settings on port 8084.

## Initial capture settings

- 1280 x 720, 10 FPS, H.264 Main, 2 Mbit/s.
- Hardware H.264 is explicitly required; it will not silently fall back to software.
- An IDR frame every 10 frames permits joining the stream about once a second.
- IMX415 uses its full `3864:2192:10:P` sensor mode at every output resolution. The
  capture-control agent preserves this mode when output resolution changes. Existing
  OV5647 configurations continue to select
  `1296:972:10:P` or `2592:1944:10:P` based on output size.
- Auto exposure by default; a fixed exposure can be selected (see below). No audio or
  local recording.
- Capture starts on demand and stops five seconds after the final reader leaves.
  Central Stop camera also stops the sensor after the hub releases its connection;
  it does not shut down the node or its RTSP service.

In the main Cameras UI, add an RTSP camera using the **node's** URL,
`rtsp://<node-ip>:8554/cam`. The manager configures its central relay automatically.
Use a stable DHCP address for the node. Choose the analysis area and learn a normal
view before enabling detection. In **Add camera**, choose **Raspberry Pi Zero 2 W** and enter the node's RTSP URL.
The manager registers the capture endpoint on the same host at port 8084 automatically,
even if the node is temporarily offline. No per-camera source-code or registry edits
are required. A generic RTSP addition also detects an online BMS Zero capture agent
through its `/api/capabilities` identity marker. Install the current node package
on each new Zero so it exposes the same capture API. The common UI reads each node's
capabilities and shows the same supported resolution and frame-rate controls. The shared Camera capture panel then offers 640x360, 1280x720 and
1920x1080 at 5/10/15 FPS. Unsupported snapshots and larger resolutions are hidden.
The control agent validates every request and atomically saves the node configuration;
MediaMTX reloads it without a privileged HTTP service. Its settings survive service
restarts and reboot. Both APIs accept only the configured central/localhost reader IPs;
POST additionally requires the camera-control header. Port 8084 must not be exposed
through public forwarding. Resolution changes pause detection and invalidate the
previous baseline and normal sessions; relearn after checking the new view.
All three output resolutions retain the full `3864:2192:10:P` IMX415 sensor mode;
MediaMTX scales the output while preserving its 16:9 field of view. An initial cold-start
preview request can return 503 while the sensor starts; the UI retries automatically.

### Exposure, bitrate and analysis stream

Nodes that advertise `shutters`, `bitrates`, `analysis_fps`, `gains` or `awb_modes` in
`/api/capabilities` get the matching controls in the Camera capture panel; older nodes keep the
controls above.

- **Exposure**: Auto, or fixed 0.2/0.5/1/2/4/8 ms (`rpiCameraShutter`, never longer than the
  frame period). With Auto gain the image brightness is kept while noise grows in
  low light. Moving material needs a short exposure: at 100 m/min (1.67 mm/ms) and
  0.78 mm per pixel, 1 ms blurs about 2 px while a typical automatic 20 ms blurs about 43 px.
  Use bright, flicker-free (DC) light; mains-powered lamps band at short exposures.
  The IMX415 capture agent uses `v4l2-ctl` from `v4l-utils` to read the current sensor
  exposure while Auto is active. The restricted `GET /api/exposure` route returns a
  sample in microseconds, or `null` when the sensor is idle or unreadable. The reading
  is sampled from the sensor controls and displayed during the capture panel's five-second
  refresh. It is independent of the frame shown in the preview.
  The same sample carries `actual_gain` while Gain is Auto: the sensor's analogue gain
  (0.3 dB steps) as a multiplier. It does not include digital gain applied after the sensor.
- **Node health** (nodes advertising `live_health`): `GET /api/health` returns CPU load since
  the previous request, memory use and chip temperature; the capture panel shows them with its
  five-second refresh.
- **Gain and white balance** (nodes advertising `gains` and `awb_modes`): Auto, or a fixed
  analogue gain ×1–×16 (`rpiCameraGain`; with Auto exposure the shutter alone then follows the
  light), and a libcamera white-balance mode (`rpiCameraAWB`: auto, incandescent, tungsten,
  fluorescent, indoor, daylight, cloudy). Automatic gain and white balance re-adjust on every
  change of scene content; on a uniform moving web that "breathing" looks like an anomaly.
  Fix both once the lamp is installed, then learn the normal view. A mode narrows the
  white-balance search to one light type; it is not a fully locked gain pair (`custom`).
- **Video bitrate**: 2, 4, 6 or 8 Mbit/s for the main H.264 stream that event video copies.
- **Analysis stream**: Off or 1–5 FPS. The node adds the MediaMTX path `/analysis`
  (`rpiCameraSecondary`, M-JPEG) and its read permission. **Resolution** can match `/cam`
  or use a smaller supported size. **JPEG quality** offers 50, 60, 75 (default), and 85.
  MJPEG bandwidth varies with frame size, frame rate, image content, and quality. Turning
  off `/analysis` removes the path and resets its resolution and quality to their defaults.
  The central preview copies these JPEGs (`-c:v copy`) while event video copies `/cam`.
  Switching analysis sources or changing the MJPEG resolution or quality invalidates the baseline.

Measured on `zero-1` (IMX415, 2026-12-03): the M-JPEG encoder is software (libjpeg-turbo
inside MediaMTX's camera component; the hardware JPEG device is unused) and costs about
32% of one Zero core per 4 Mpixel/s (1080p at 2 FPS or 720p at 5 FPS), plus 1.2 Mbit/s
(quality 60) or 1.7 Mbit/s (quality 75) at 1080p 2 FPS. It runs whenever the main stream
runs, so the path exists only while enabled. The central host then needs about 0.1% of a
core instead of 29–42% for H.264 decoding and JPEG encoding.

MediaMTX requires an M-JPEG height that is a multiple of 8 (540 is rejected). An invalid
reloaded configuration makes MediaMTX exit with status 0, so `bms-zero-camera.service`
uses `Restart=always`; the control agent only offers valid sizes.

## Wi-Fi fallback and setup page

`bms-zero-wifi-setup.service` (`/opt/bms-zero-camera/zero_wifi_setup.py`, root) watches `wlan0`.
Without a Wi-Fi connection for 2 minutes (after boot or a drop) it opens a WPA2 setup hotspot
`BMS-<hostname>-<last 4 MAC digits>` (first node: `BMS-camera-13b1`, channel 6) at `10.43.0.1/24`
with DHCP, and serves a setup page on port 80. Every name resolves to the page while the hotspot
is up, so phones usually show a "sign in to network" prompt; otherwise open `http://10.43.0.1/`.
The Zero 2 W has one radio: while it is a hotspot it carries no camera stream.

The page lists the saved networks with their priority (the camera joins the highest-priority
network in range), shows networks in range, adds a network (SSID, password, priority, optional
"Connect now"), changes priorities, deletes networks and connects. A failed connection reconnects
the previous network, or reopens the hotspot after about a minute with the error on the page.
Passwords are never shown. **Start setup hotspot for 10 min** opens the hotspot on demand.

Every 5 minutes the hotspot retries the saved networks in range, but only while nobody is
connected to it, so the camera returns by itself when its access point comes back (measured on
the first node: hotspot 12:47:53, retry 12:52:56, connected 12:52:59; the central relay resumed
reading at once). The page is reachable from the hotspot subnet, the central AP subnet
`10.42.0.0/24` and localhost (`allow_networks`); changes need the `X-BMS-Wifi-Setup` header, which
the page sends. Moving a camera to another host: add that host's AP network on the page, then add
the camera there with its new address.

The hotspot password is common to the camera nodes and stored only on each node
(`/etc/bms-zero-camera/wifi-setup.json`, root, mode 600), never in Git. Pass it on the first
installation; later installations keep it unless a new one is given:

```bash
sudo BMS_CAMERA_SETUP_PASSWORD='...' ./scripts/install-zero-camera.sh <camera-user>
```

The installer also needs `nmcli`, `iw` and `dnsmasq-base` (present on Raspberry Pi OS Lite) and
writes `/etc/NetworkManager/dnsmasq-shared.d/bms-camera-setup.conf` for the captive page. Times,
subnet and allowed networks are in the node configuration (`grace_sec`, `retry_sec`,
`hotspot_address`, `allow_networks`; template `config/zero2w-wifi-setup.example.json`).

```bash
systemctl status bms-zero-wifi-setup
journalctl -u bms-zero-wifi-setup -n 50 --no-pager
nmcli connection show          # bms-camera-setup is the hotspot profile (autoconnect off)
```

## Rotation

The `imx415` overlay declares a 180° mounting rotation in the device tree, and libcamera
compensates it with the sensor flips by default. The capture panel's **Rotation** control
(0° / 180°) sets `rpiCameraHFlip` and `rpiCameraVFlip` together in the node configuration;
180° turns the image for a camera mounted upside down. The setting survives restarts and
resolution changes. Applying it pauses detection but keeps the learned baseline, so check
that the image matches the learned view before resuming detection. The Pi CSI source passes
the same setting to `rpicam-vid --rotation`. Nodes installed before this option do not
advertise `rotations` and keep the control hidden; reinstall the node package to enable it.

## Diagnostics

```bash
rpicam-hello --list-cameras
systemctl status bms-zero-camera
journalctl -u bms-zero-camera -n 50 --no-pager
sudo systemctl restart bms-zero-camera bms-zero-camera-control
```

Verified on the first node: IMX415 detected, hardware encoder selected in the service
log, RTSP reports 1280 x 720 at 10 FPS, central relay and JPEG preview work.
The camera is added as `zero-1`; its normal-view learning is intentionally left to
the user after positioning the camera.

References: [MediaMTX camera support](https://mediamtx.org/docs/static-sources/raspberry-pi-cameras),
[Raspberry Pi camera software](https://www.raspberrypi.com/documentation/accessories/camera-software.html).
