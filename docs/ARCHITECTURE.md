# Architecture

This document describes how the BMS ET Sensors stack is put together: which processes run where, how
data and requests flow between them, and how code is laid out, built and tested. Setup and day-to-day
operation are covered in `README.md`; repository rules for contributors and coding agents are in
`AGENTS.md` (repository-wide) and `app/<area>/AGENTS.md` (per area). Appendix A holds the agent guide
sections moved out of the root `AGENTS.md`.

Subsystem documents with more detail:

| Area | Document |
| :--- | :--- |
| Cameras (recording, anomaly detection) | `app/cameras/AGENTS.md`, `docs/camera-anomaly.md`, `docs/camera-zero2w*.md` |
| Vibration (WTVB01-485) | `docs/vibration.md` |
| Messkluppe (nRF24) | `docs/messkluppe.md`, `docs/messkluppe-bringup.md` |
| Thread / Matter | `docs/openthread.md`, `docs/matter-thread-topology.md` |
| Remote access | `docs/remote-access.md` |
| ESP32 Matter nodes | `nodes/AGENTS.md` |

## 1. System overview

The stack runs on a single Linux host, usually a Raspberry Pi 5 or 4 (Raspberry Pi OS bookworm, arm64).
x86_64 hosts are also supported. Docker Compose runs everything. The host is often also the Wi-Fi access
point for the measurement network (`scripts/rpi-nm-ap.sh`, NetworkManager).

```mermaid
flowchart LR
    subgraph HW[Hardware]
        mscl_hw[MicroStrain base station]
        redlab_hw[MCC RedLab USB DAQ]
        almemo_hw[ALMEMO logger]
        pyro_hw[thermoMETER CT / Optris]
        vib_hw[WTVB01-485 bus]
        nrf_hw[nRF24 radio]
        thread_hw[Thread RCP]
        cam_hw[RTSP / CSI cameras]
    end

    subgraph Collectors
        mscl[mscl-collector]
        redlab[redlab-collector]
        almemo[almemo-collector]
        pyro[pyrometer-collector]
        vib[vibration-collector]
        mk[messkluppe-collector]
        otbr[openthread-border-router]
        ms[matter-server]
        mc[matter-collector]
        cm[camera-media]
        ca[camera-analysis]
    end

    influx[(InfluxDB 2.7)]
    grafana[Grafana]
    graf[graf-lite]
    nginx[dashboard: nginx + simple-dash]
    svcctl[service-controller]
    user((Browser))

    mscl_hw --> mscl --> influx
    redlab_hw --> redlab --> influx
    almemo_hw --> almemo --> influx
    pyro_hw --> pyro --> influx
    vib_hw --> vib --> influx
    nrf_hw --> mk --> influx
    thread_hw --> otbr --> ms --> mc --> influx
    cam_hw --> cm --> ca
    influx --> grafana
    influx --> graf
    user --> nginx
    nginx --> Collectors
    nginx --> grafana
    nginx --> graf
    nginx --> svcctl
    svcctl -. docker socket .-> Collectors
```

Collectors read sensors and write time series to InfluxDB. Grafana and Graf Lite read from InfluxDB.
Every UI is reached through one nginx front end on port 80. The service controller starts and stops
collectors through the Docker socket. The camera stack is a separate branch that stores recordings and
anomaly state on disk, not in InfluxDB.

## 2. Services

`docker-compose.yml` defines all services. A service with a profile starts only through its
`scripts/restart-<profile>.sh` script. The default stack is managed by `scripts/restart-local.sh`, which
never starts profile services.

| Service | Profile | Source | Port | Network | Hardware access | InfluxDB measurement |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `influxdb` | default | `influxdb:2.7` | 8086 (published) | bridge | — | — |
| `grafana` | default | `grafana/grafana-oss` | 3000 | bridge | — | reads |
| `graf-lite` | default | `app/graf` | 3010 | bridge | — | reads all below |
| `mscl-collector` | default | `app/mscl` | 5000 | bridge | `/dev` (privileged) | `mscl_sensors` |
| `redlab-collector` | default | `app/redlab` | 8090 | bridge | `/dev` (privileged) | `redlab` |
| `almemo-collector` | default | `app/almemo` | 3040 | bridge | `/dev` (privileged) | `almemo_live` |
| `pyrometer-collector` | default | `app/pyrometers` | 3050 | bridge | `/dev` → `/host-dev` (ro) | `pyrometers` |
| `service-controller` | default | `app/svcctl` | 3020 | host | Docker socket, `/dev` (ro) | — |
| `ap-control` | default | `app/ap` | 3070 | host | D-Bus, NetworkManager state | — |
| `dashboard` | default | nginx + `dashboard/` | 80 (published) | bridge | — | — |
| `vibration-collector` | `vibration` | `app/vibration` | 3090 | bridge | `/dev` (ro) | `wtvb01`, `wtvb01_fft` |
| `messkluppe-collector` | `messkluppe` | `app/messkluppe` | 3080 | bridge | `/dev` (privileged, SPI/GPIO) | `messkluppe_sensor` |
| `camera-media` | `cameras` | `app/cameras` | 8082 | host | — | — |
| `camera-analysis` | `cameras` | `app/cameras` | — | host | — | — |
| `camera-hub` | `camera-hub` | MediaMTX | 8554 (RTSP) | host | — | — |
| `openthread-border-router` | `thread` | `openthread/otbr` | 8080 web, 8081 REST | host | `/dev` (privileged) | — |
| `matter-server` | `matter` | matter.js server | 5580 | host | D-Bus (BLE) | — |
| `matter-collector` | `matter` | `app/matter` | 3060 | bridge | Docker socket, `/dev` (ro) | `matter_sensor` |
| `cloudflared` | `tunnel` | `cloudflare/cloudflared` | — | bridge | — | — |

Several measurement names can be overridden by environment variables (for example
`VIBRATION_INFLUX_MEASUREMENT`, `MATTER_INFLUX_MEASUREMENT`). Graf Lite has its own copy of the names in
`app/graf/graf_app.py`, so a rename must change both places.

Services that need host networking (`camera-*`, `service-controller`, `ap-control`, OTBR, `matter-server`)
do so for mDNS/IPv6 discovery, D-Bus/NetworkManager access, or per-camera loopback ports. Containers on
the bridge network reach them through `host.docker.internal`.

## 3. Data path

- **Write.** Each collector owns its InfluxDB client and writes to the bucket and org from `.env`
  (`INFLUX_*`). Writers retry and keep a bounded queue (`redlab_writer.py`, `almemo_influx.py`, and others).
  They never block the acquisition loop indefinitely. If `.env` and the running InfluxDB disagree on
  org or token, writes fail without a visible UI error, so check the collector logs.
- **Read.** Grafana dashboards are provisioned from `grafana/provisioning/dashboards/*.json`, with the
  datasource in `grafana/provisioning/datasources/influxdb.yml`. Graf Lite (`app/graf`) builds Flux
  queries in `graf_query_builders.py`, runs them in `graf_backend_services.py`, and offers CSV export.
  It is the low-resource alternative for phones and slow hosts.
- **Local state.** Settings that the UIs change (channel names, sensor registries, recordings) are stored
  in JSON files under `runtime/`, not in InfluxDB. See §7.

## 4. Request routing

`dashboard/nginx/default.conf` is the only entry point for browsers:

- `/` serves the simple-dash start page (`dashboard/simple-dash`).
- `/<app>/` reverse-proxies each UI and strips the prefix (`/mscl/`, `/redlab/`, `/almemo/`,
  `/pyrometer/`, `/vibration/`, `/messkluppe/`, `/matter/`, `/cameras/`, `/ap/`, `/graf/`, `/grafana/`,
  `/otbr/`, `/matter-py/`). Bridge services are resolved by Compose DNS through a `set $upstream`
  variable, so nginx still starts while an optional service is absent. Host-network services go through
  `host.docker.internal`.
- `/probe/<name>` maps each service to its health endpoint. The start page uses these for status tiles,
  so every UI needs both a proxy location and a probe.
- `/api/control/` proxies the service controller. `/api/node`, `/api/devices`, `/api/diagnostics` and
  `/api/actions` proxy the OTBR REST API.
- **Tunnel guard.** A request that carries `Cf-Connecting-Ip` but no `Cf-Access-Jwt-Assertion` gets a 403.
  The stack is reachable from the internet only through a Cloudflare Access application.
- A second `server` block (`10.42.1.2`) proxies the web panel of a network Thread RCP. A host `socat`
  relay installed by `scripts/openthread-host-setup.sh` makes it reachable.

Because of the prefix stripping, every frontend uses relative URLs and works both on its own port and
behind nginx. `tests/test_dashboard_nginx.py` and `tests/test_remote_access.py` pin this configuration.

## 5. Service control and hardware guards

`app/svcctl/svcctl_app.py` is a small Flask API on the host network with access to the Docker socket.

- `POST /services/<target>/<action>` starts or stops a target group (`TARGET_MAP`: `mscl`, `redlab`,
  `almemo`, `pyrometer`/`optris`, `vibration`, `messkluppe`, `grafana`, `cameras`). InfluxDB is
  intentionally not controllable from here. `cam-<id>` targets are forwarded to camera-media and stop
  only that camera's processes.
- **Guard loops.** For MSCL, RedLab and ALMEMO, a background thread checks USB/serial presence
  (`svcctl_usb.py`, shared `app/shared/usb_discovery.py`). A collector starts only after the device has
  been present for a settling time, and it is stopped or kept running in degraded "UI only" mode when the
  device disappears. Degraded restarts are rate-limited.
- **Manual pause.** A stop issued from the UI is recorded (`SVCCTL_MANUAL_PAUSE_FILE`), and the guards
  respect it until the user starts the target again.
- `/host-metrics` supplies CPU and memory figures to the start page.

`matter-collector` has its own narrow Docker control (`matter_control.py`) for `openthread-border-router`
and `matter-server` only.

## 6. Hardware access and serial ownership

Several collectors share a host with many USB serial adapters, so port ownership is explicit:

- **MSCL** and **ALMEMO** auto-detect serial ports, but they exclude known foreign adapters by USB ID
  (`MSCL_EXCLUDE_USB_IDS`, `ALMEMO_EXCLUDE_USB_IDS`; the defaults include CP210x `10c4:834b` and CH340
  `1a86:7523`). MSCL also holds a base-station lock so that config reads, writes and streaming never
  interleave.
- **Pyrometers** use stable udev names (`/dev/ttyMICROEPS1`, `/dev/ttyOPTRIS1`) installed by
  `scripts/pyrometers-setup.sh`. The device registry is `runtime/pyrometers-devices.json`.
- **Vibration** never auto-selects a port. The user picks it in the UI, and it is stored in
  `runtime/vibration/config.json`. Register writes go unlock → write → save in `vibration_bus.py`.
- **ALMEMO** uses XON/XOFF flow control. Command sessions and live streaming are separate owners of the
  port, and multi-step UI actions are batched on the server.
- **RedLab** uses `uldaq` (built from source in `Dockerfile.redlab`) and handles USB re-enumeration with
  debounce and recovery in `redlab_runtime.py` / `redlab_inventory.py`.
- **Messkluppe** talks to an nRF24 radio over SPI (`MESSKLUPPE_RADIO_CE_GPIO`, default 25;
  `MESSKLUPPE_RADIO_CHANNEL`, default 111).
- **Matter** commissioning uses only the internal Raspberry Pi BLE adapter (`MATTER_BLE_MODE=internal`,
  `hci0`) or no BLE (`disabled`); external USB BLE adapters are not supported.
- **Cameras** pin `camera-media` and `camera-analysis` to separate cores via `CAMERA_MEDIA_CPUSET` /
  `CAMERA_ANOMALY_CPUSET` (empty by default) and limit each to 768 MB (`mem_limit` needs the memory cgroup
  enabled in `/boot/firmware/cmdline.txt`). RTSP credentials in `runtime/camera-manager/cameras.json` are
  written with mode 0600 and must never appear in logs or API responses.
- Devices are bind-mounted as `/dev:/dev` instead of using Compose `devices:`. With `devices:`, symlinked
  paths break when a container is recreated.

## 7. Configuration and state

| Kind | Tracked (install-time) | Local only (runtime, git-ignored) |
| :--- | :--- | :--- |
| Environment | `.env.example` | `.env` |
| Pyrometers | `config/pyrometers-devices.example.json` | `runtime/pyrometers-devices.json` |
| Cameras | `config/cameras.example.json`, `config/camera-hub.example.json` | `runtime/camera-manager/`, `runtime/pi-camera/`, `runtime/cameras-extra/`, `runtime/camera-hub/` |
| Vibration | defaults in code | `runtime/vibration/` |
| Messkluppe | — | `runtime/messkluppe/` |
| RedLab / Graf Lite | — | `runtime/redlab_channels.json` (shared by both) |
| Thread / Matter | `config/otbr-web.default` | `runtime/openthread/`, `runtime/matterjs-server/`, `runtime/matter-collector/` |
| Host services | `config/*.service.in` | installed systemd units |
| Updates | — | `runtime/backups/update-<time>/` |

InfluxDB and Grafana data live in the named Docker volumes `influxdb_data` and `grafana_data`.

## 8. Code layout, build and images

**One app per directory.** Each service in `app/<name>/` is a self-contained Flask application with its own
`requirements.txt` and `Dockerfile.<name>`. `app/shared/` holds the few cross-app helpers:
`usb_discovery.py`, `redlab_channels.py`, `csv_locale.py` and `device-common.css`.

**Two import layouts.** Tests import modules as packages (`app.vibration.vibration_bus`). Images copy
`app/<name>/` plus the needed `app/shared/` files flat into `/app`. Modules therefore try package imports
first and fall back to flat imports:

```python
try:
    from app.shared.csv_locale import resolve_csv_delimiter
    from . import vibration_config as cfg
except ImportError:  # Flat import inside the container.
    from csv_locale import resolve_csv_delimiter
    import vibration_config as cfg
```

Most Dockerfiles copy the whole app directory. `Dockerfile.vibration` and `Dockerfile.messkluppe` list
their files explicitly, so a new module must be added there.

**Collector internals.** Larger collectors separate pure logic from stateful services:

- MSCL: `*_helpers.py` (pure functions) and `*_service.py` (stateful, with dependencies injected through
  dataclasses such as `ReadDependencies`).
- ALMEMO: settings / protocol parsing / serial session / streaming / InfluxDB.
- RedLab: startup / routes / settings / per-device acquisition runtime / write queue / USB inventory.
- Matter: websocket polling, node model, payload normalization and Thread diagnostics as separate modules.

**Compose layering.** `docker-compose.yml` points at prebuilt `nomad375/bms-*` images.
`docker-compose.override.yml` adds local `build:` sections, and for MSCL it bind-mounts `./app/mscl:/app`
so that code changes need only `scripts/restart-mscl-dev.sh`. Scripts always combine both files, plus
`docker-compose.camera-hub.yml` when `runtime/camera-hub/enabled` exists, through `COMPOSE` in
`scripts/lib/compose-common.sh`. `BMS_IMAGE_SOURCE=pull` (arm64 only) pulls Docker Hub images and falls
back to a local build. The arm64 images on Docker Hub are built and pushed by `scripts/build-push-arm64.sh`.

**Cameras.** `camera-analysis` runs ONNX Runtime (optionally a locally built XNNPACK wheel,
`Dockerfile.camera-onnx-xnnpack`) and FAISS. PyTorch exists only in the exporter and test build stages.
The media and analysis containers are pinned to separate cores (`CAMERA_MEDIA_CPUSET`,
`CAMERA_ANOMALY_CPUSET`) and limited to 768 MB each.

### Collector module boundaries

- MSCL configuration reads use `mscl_read_service`: one request-local read attempt groups device parameters and builds the existing API payload. Device ordering, lock scope, retries, and cache fallbacks remain unchanged.
- ALMEMO separates environment settings, pure V6/V7 parsing, serial discovery/command sessions, and live streaming. The serial session and streaming service each own their mutable state; command batches retain pause/rearm/resume and XON/XOFF handling.
- RedLab separates service startup, HTTP routes, shared read settings, per-device acquisition runtimes, the bounded InfluxDB write queue, and USB discovery/re-enumeration recovery. Read mode and loop cadence remain shared across devices; existing HTTP routes, measurement tags, warm-up filtering, and retry/overflow policies are unchanged. Unit tests use scoped ULDAQ substitutes and do not open sensor hardware.
- Graf Lite and RedLab share `app/shared/redlab_channels.py` for legacy boolean selections and `{enabled, name}` metadata. Saves trim names and replace the existing runtime JSON atomically; no state-file migration is required.
- Matter serves its HTML template with separate `static/matter.css` and `static/matter.js` resources. Relative links work both directly and under `/matter/`; page and asset responses disable caching.

After rebuilding UI images, use a browser hard refresh. Before deploying changes to device session logic, verify disconnect/reconnect and live-mode switching on the target hardware.

## 9. Host-level components

Some parts run on the host rather than in containers. Each is installed by an idempotent script:

| Component | Installed by | Purpose |
| :--- | :--- | :--- |
| Docker, base packages, groups | `scripts/01-rpi-setup.sh` / `rpi-setup.sh` | Host bootstrap |
| Wi-Fi AP profile (`rpi-ap`) | `scripts/02-rpi-nm-ap.sh` / `rpi-nm-ap.sh` | Measurement network; IPv6 link-local for Matter/Thread |
| `bms-pi-camera.service` | `scripts/pi-camera-host-setup.sh` | CSI camera source (`rpicam-vid`) on 127.0.0.1:8084 |
| `bms-otbr-rcp-bridge/proxy/web-alias` units | `scripts/openthread-host-setup.sh --apply` | socat bridge to a network RCP, RCP web panel alias |
| Pyrometer udev rules | `scripts/pyrometers-setup.sh` | Stable device names |
| Zero 2 W camera units (`config/bms-zero-*.service.in`) | `scripts/install-zero-camera.sh` (run on the Zero) | Remote RTSP camera nodes |
| Updater | `scripts/update-from-github.sh` | Backs up `.env` and local changes, updates the code, rebuilds, restarts the profiles that were running |

## 10. Testing

- `tests/` holds a `unittest` suite that runs on the host without hardware or vendor libraries. Run it
  with `./scripts/test-local.sh [module]`, after a one-time `./scripts/setup-local-python.sh`.
- Hardware is replaced by scoped fakes (`tests/vibration_fakes.py`, `tests/redlab_fakes.py`, fake
  serial/radio objects in the test modules). `tests/isolated_import.py` loads a module with substituted
  dependencies without leaking them into `sys.modules`. Importing ALMEMO or pyrometer apps does not start
  hardware threads.
- Configuration is tested as text: nginx routes, Grafana dashboard JSON, host setup scripts and the
  updater.
- Browser logic is tested with plain Node scripts (`node tests/cameras_*_ui.js`,
  `node --test tests/test_graf_zoom_state.js`).
- Behavior on the real device (serial session switching, reconnect, USB re-enumeration) still has to be
  verified on the target host.

## Appendix A. Agent guide (moved verbatim from `AGENTS.md`)

These sections were moved out of the root `AGENTS.md` to keep the per-session context small.
Area-specific rules are in `app/<area>/AGENTS.md`; the root file lists them.

### Purpose / Назначение

EN: This file defines a shared operating guide for coding agents working in this repository. It complements `README.md` (product/runtime docs) with practical implementation rules that should stay model-agnostic.

RU: Этот файл задает общий рабочий регламент для кодовых агентов в данном репозитории. Он дополняет `README.md` (документация по продукту и рантайму) практическими правилами, не привязанными к конкретной модели.

### Project summary / Кратко о проекте

EN: Docker-based sensor acquisition and visualization stack for Linux hosts (Raspberry Pi is a primary target).

RU: Docker-стек для сбора и визуализации данных датчиков на Linux-хостах (основная целевая платформа — Raspberry Pi).

EN: Core custom services:
- `mscl-collector`: MicroStrain MSCL stream/config API.
- `redlab-collector`: MCC RedLab thermocouple collector.
- `almemo-collector`: ALMEMO serial integration.
- `pyrometer-collector`: thermoMETER CT / Optris serial integration.
- `messkluppe-collector`: nRF24 payload collection and InfluxDB ingestion for Messkluppe nodes.
- `vibration-collector`: WitMotion WTVB01-485 RS485/Modbus vibration sensors; Compose profile `vibration`.
- `camera-media`: shared camera management, previews, recording, and retention.
- `camera-analysis`: shared visual anomaly analysis for registered cameras.
- `graf-lite`: lightweight dashboard for low-resource hosts.
- `ap-control`: Raspberry Pi access point state and connected-client UI.
- `service-controller`: service control and recovery logic (RedLab, ALMEMO, and MSCL safeguards; `cameras` and `cam-<id>` targets).

RU: Основные кастомные сервисы:
- `mscl-collector`: API конфигурации и стриминга MicroStrain MSCL.
- `redlab-collector`: сборщик термопар MCC RedLab.
- `almemo-collector`: интеграция последовательных устройств ALMEMO.
- `pyrometer-collector`: интеграция thermoMETER CT / Optris.
- `messkluppe-collector`: сбор nRF24-пакетов узлов Messkluppe и запись в InfluxDB.
- `vibration-collector`: вибродатчики WitMotion WTVB01-485 по RS485/Modbus; профиль `vibration`.
- `camera-media`: общее управление камерами, предпросмотр, запись и хранение.
- `camera-analysis`: общий визуальный анализ аномалий зарегистрированных камер.
- `graf-lite`: облегченный дашборд для малоресурсных хостов.
- `ap-control`: интерфейс состояния точки доступа Raspberry Pi и подключённых клиентов.
- `service-controller`: контроль сервисов и логика восстановления (защита RedLab, ALMEMO и MSCL; цели `cameras` и `cam-<id>`).

EN: Third-party services: `influxdb`, `grafana`, `dashboard` (`nginx` + simple-dash).

RU: Сторонние сервисы: `influxdb`, `grafana`, `dashboard` (`nginx` + simple-dash).

EN: Optional profile-gated services (Thread / Matter):
- `openthread-border-router`: OpenThread Border Router; Compose profile `thread`; SonoffE RCP dongle; host networking.
- `matter-server`: Matter.js Server; Compose profile `matter`; host networking.
- `matter-collector`: Matter collector app; Compose profile `matter`; writes normalized sensor values to InfluxDB from Matter Server websocket events.

RU: Опциональные сервисы (профили Thread / Matter):
- `openthread-border-router`: OpenThread Border Router; профиль `thread`; донгл SonoffE RCP; host networking.
- `matter-server`: Matter.js Server; профиль `matter`; host networking.
- `matter-collector`: коллектор Matter; профиль `matter`; пишет нормализованные значения датчиков в InfluxDB из websocket-событий Matter Server.

### Repository map / Карта репозитория

- `app/mscl/`: EN MSCL Flask app and helpers. / RU MSCL Flask-приложение и хелперы.
- `app/redlab/`: EN RedLab collector. / RU сборщик RedLab.
- `app/almemo/`: EN ALMEMO app and minimal UI. / RU ALMEMO-приложение и минимальный UI.
- `app/pyrometers/`: EN pyrometer integration app. / RU приложение интеграции пирометров.
- `app/messkluppe/`: EN Messkluppe collector and nRF24 protocol support. / RU коллектор Messkluppe и поддержка протокола nRF24.
- `app/vibration/`: EN WTVB01-485 Modbus collector, bus tools and UI (`docs/vibration.md`). / RU коллектор WTVB01-485 по Modbus, инструменты шины и UI (`docs/vibration.md`).
- `app/cameras/`: EN camera management, capture controls, and anomaly analysis. / RU управление камерами, настройки захвата и анализ аномалий.
- `app/ap/`: EN Raspberry Pi access point operator UI. / RU интерфейс управления точкой доступа Raspberry Pi.
- `app/graf/`: EN Graf App Lite. / RU Graf App Lite.
- `app/matter/`: EN Matter collector app. / RU приложение-коллектор Matter.
- `app/svcctl/`: EN internal service-control API. / RU внутреннее API управления сервисами.
- `nodes/`: EN ESP32 Matter node firmware (own rules in `nodes/AGENTS.md`). / RU прошивки ESP32 Matter-узлов (свои правила в `nodes/AGENTS.md`).
- `config/`: EN tracked install-time templates (`*.example.json`, systemd `*.service.in`). / RU отслеживаемые install-time шаблоны (`*.example.json`, systemd `*.service.in`).
- `dashboard/`: EN nginx and simple-dash assets. / RU nginx и ресурсы simple-dash.
- `grafana/`: EN provisioning for datasources and dashboards. / RU provisioning для источников данных и дашбордов.
- `scripts/`: EN setup/build/restart/ops scripts. / RU скрипты настройки, сборки, перезапуска и эксплуатации.
- `scripts/lib/`: EN shared shell helpers. / RU общие shell-хелперы.
- `tests/`: EN unit tests for service/helper logic. / RU unit-тесты для сервисной и helper-логики.
- `docs/`: EN device manuals and notes. / RU мануалы и заметки по оборудованию.
- `docs/openthread.md`: EN OpenThread Border Router setup and Matter integration notes. / RU заметки по настройке OTBR и интеграции Matter.
- `scripts/openthread-host-setup.sh`: EN host prereq checker/applier for OTBR (IPv6, TUN, runtime dir). / RU проверка и настройка хоста для OTBR.
- `scripts/restart-openthread.sh`: EN start openthread-border-router (runs host check first). / RU запуск openthread-border-router.
- `scripts/restart-matter-server.sh`: EN start matter profile services (`matter-server` + `matter-collector`). / RU запуск сервисов профиля matter (`matter-server` + `matter-collector`).
- `docs/remote-access.md`, `scripts/restart-tunnel.sh`: EN Cloudflare Tunnel (profile `tunnel`); nginx rejects tunnel requests without a Cloudflare Access token. / RU Cloudflare Tunnel (профиль `tunnel`); nginx отклоняет запросы из туннеля без токена Cloudflare Access.

### Standard commands / Стандартные команды

EN/RU Primary lifecycle / Основной цикл:
- `./scripts/restart-local.sh`
- `./scripts/build-local-all.sh`
- `./scripts/restart-mscl-dev.sh`

EN/RU Service-scoped builds / Сборка по сервисам:
- `./scripts/build-local-mscl.sh`
- `./scripts/build-local-redlab.sh`
- `./scripts/build-local-graf-app.sh`
- `./scripts/build-local-almemo.sh`
- `./scripts/build-local-pyrometers.sh`
- `./scripts/build-local-svcctl.sh`

EN/RU Diagnostics / Диагностика:
- `./scripts/logs.sh`
- `./scripts/logs.sh <service-name>`

EN/RU Tests / Тесты:
- `python -m unittest discover -b -q -s tests` (`-b` hides stdout of passing tests)

EN/RU Compose baseline / Базовый запуск compose:
- `docker compose -f docker-compose.yml -f docker-compose.override.yml up -d`

### Agent workflow / Процесс работы агента

EN:
1. Read the task and inspect only relevant files first.
2. Check for existing local changes with `git status --short`.
3. Implement the smallest coherent patch.
4. Run targeted checks first, then broader tests when needed.
5. Report what changed, why, and any residual risk.

RU:
1. Прочитать задачу и сначала изучить только релевантные файлы.
2. Проверить локальные изменения через `git status --short`.
3. Внести минимальный целостный патч.
4. Сначала запустить точечные проверки, затем более широкие тесты при необходимости.
5. Отчитаться, что изменено, зачем и какие остаточные риски остались.

### Cross-app change guidance / Общие рекомендации

Moved to scoped files / Перенесено в файлы по зонам: Scripts → `scripts/AGENTS.md`,
Dashboard/UI → `dashboard/AGENTS.md`, Compose/infrastructure → root `AGENTS.md`.

### Definition of done / Критерии готовности

- EN Code builds/runs for the touched area. / RU Код собирается и запускается в затронутой зоне.
- EN Relevant tests pass (or limitations are clearly stated). / RU Релевантные тесты проходят (или ограничения явно описаны).
- EN Docs/config/templates updated if behavior or setup changed. / RU Документация/конфиги/шаблоны обновлены при изменении поведения или установки.
- EN No runtime secrets/state were added to tracked files. / RU Runtime-секреты и состояние не попали в отслеживаемые файлы.
- EN Diff is focused and reviewable. / RU Diff сфокусирован и удобен для ревью.

### References / Ссылки

- `README.md` — primary product documentation / основная документация по продукту.
- `app/cameras/CLAUDE.md` — camera stack architecture and rules / архитектура и правила стека камер.
- `nodes/AGENTS.md` — ESP32 node firmware rules / правила для прошивок ESP32-узлов.
