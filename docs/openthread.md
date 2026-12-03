# OpenThread Border Router Notes

This document describes the OTBR side of the optional Matter/Thread stack used in this repository.

The Matter + Thread Console loads Wi-Fi devices from the cached Matter inventory.
Thread topology and OTBR status share a separate refresh, so a mesh scan can
finish after the Wi-Fi device list is already visible.

## Matter Server commissioning note

`matter-server` commissioning uses either the Raspberry Pi internal BLE adapter (`hci0`) or no BLE at all.

- Do not require an external USB BLE adapter for commissioning.
- Keep `wlan0` and `wlan1` connected during BLE tests; `restart-matter-server.sh` does not disconnect Wi-Fi.
- Use `./scripts/restart-matter-server.sh` for BLE commissioning through `hci0`; internal BLE is the default.
- The restart script prepares `hci0` by stopping stale scans, powering Bluetooth on, unblocking Bluetooth, and bringing `hci0` up before recreating `matter-server`.
- If `hci0` remains blocked or down, run `sudo rfkill unblock bluetooth && sudo hciconfig hci0 up` from a local shell.
- Set `MATTER_INTERNAL_BLE_PREPARE=0` only when the host Bluetooth stack must not be touched.
- Trusted development nodes using test attestation certificates require
  `MATTER_SERVER_ENABLE_TEST_NET_DCL=true`; keep it disabled for production-only deployments.
- Use `MATTER_BLE_MODE=disabled ./scripts/restart-matter-server.sh` for network-only commissioning; pair with `network_only: true`.
- Start or restart `matter-server` with `./scripts/restart-matter-server.sh`; raw `docker restart` preserves stale `BLUETOOTH_ADAPTER` values after HCI renumbering.

For a fresh or factory-reset Wi-Fi/Thread device, commission through BLE with the QR payload and do not pass `network_only`.
The `network_only` flag disables BLE discovery in `matter-server`; use it only when the device is already reachable on the IP network.

Correct BLE commissioning WebSocket command:

```json
{
  "message_id": "commission-qr-ble",
  "command": "commission_with_code",
  "args": {
    "code": "MT:..."
  }
}
```

Do not use this for a fresh Thread device:

```json
{
  "message_id": "commission-thread-wrong",
  "command": "commission_with_code",
  "args": {
    "code": "MT:...",
    "network_only": true
  }
}
```

## Known-good Matter.js Server baseline

The following combination was validated on 2026-08-11 and is the current
known-good baseline for this project:

- Container image reference: `ghcr.io/matter-js/matterjs-server:stable`
- Resolved local image ID: `sha256:54232d0d3e7dff5a54759469d2753399270412b4c30c55b31750a4595e4cb236`
- Matter.js Server version: `1.4.0`
- `matter.js` SDK version (`@matter/main`): `0.17.9`
- Matter protocol compatibility: Matter `1.5.1`
- Commissioning interface: Raspberry Pi internal BLE `hci0`
- Thread network: `BMS-Thread`, channel `20`

This baseline was verified by commissioning the ESP32-C6 Pico node
`BMS-C6P-53AC5C` as Matter Node ID `1`, attaching it to Thread, and receiving
its Matter events through `matter-server -> matter-collector -> InfluxDB`.
Test Net DCL was enabled for the development node's test attestation
certificate.

The `stable` tag is mutable. The versions and image ID above record the exact
working build observed during validation; re-check them after pulling a newer
`stable` image. Do not replace the current image solely to test a newer SDK
while this baseline remains the required working configuration.

## Scope

The OTBR service is optional and runs only under the Compose `thread` profile.

Data path:

```text
Thread node -> OpenThread RCP -> openthread-border-router -> matter-server -> matter-collector -> InfluxDB
```

Related docs:

- `docs/matter-thread-topology.md`
- `nodes/README.md`

## Runtime model

- Service name: `openthread-border-router`
- Compose profile: `thread`
- Network mode: `host`
- Required hardware: OpenThread RCP with Matter-over-Thread firmware, for example Sonoff USB RCP or SMLIGHT SLZB network RCP
- Runtime state: `runtime/openthread/` and `runtime/openthread/thread/`

Never commit OTBR runtime state.

## Environment variables

Defined in `.env.example`:

- `OTBR_IMAGE`
- `OTBR_RCP_DEVICE`
- `OTBR_RCP_TCP_ENDPOINT`
- `OTBR_RCP_BAUD`
- `OTBR_INFRA_IF`
- `OTBR_THREAD_IF`
- `OTBR_LOG_LEVEL`

Recommended defaults for the Raspberry Pi AP setup:

- `OTBR_INFRA_IF=<ap-interface>`
- `MATTER_PRIMARY_IF=<ap-interface>`
- Thread channel `20`

RCP endpoint examples:

```dotenv
# USB RCP
OTBR_RCP_DEVICE=/dev/serial/by-id/usb-ITEAD_SONOFF_Zigbee_3.0_USB_Dongle_Plus_V2_...-if00
OTBR_RCP_BAUD=460800

# SMLIGHT SLZB Wi-Fi/LAN RCP socket
OTBR_RCP_DEVICE=/dev/ttyOTBR
OTBR_RCP_TCP_ENDPOINT=10.42.0.2:6638
OTBR_RCP_BAUD=460800

# Optional Ethernet alias for the RCP web panel
OTBR_RCP_WEB_ALIAS_INTERFACE=eth0
OTBR_RCP_WEB_ALIAS_ADDRESS=10.42.1.2/24
```

For network RCPs, `scripts/restart-openthread.sh` starts a host-side `socat` bridge from
`OTBR_RCP_TCP_ENDPOINT` to `OTBR_RCP_DEVICE`. The OTBR container then sees the bridged
pseudo-tty through its `/dev` bind mount.

When `scripts/openthread-host-setup.sh --apply` is used with `OTBR_RCP_TCP_ENDPOINT`,
it also installs `bms-otbr-rcp-bridge.service`. The service waits for the RCP TCP
endpoint before exposing `/dev/ttyOTBR`, which prevents OTBR from starting on an
unconnected pseudo-tty after host reboot.

When `OTBR_RCP_WEB_ALIAS_ADDRESS` is set, the same setup command installs
`bms-otbr-rcp-web-alias.service`. It adds the configured address to the Ethernet
interface. Dashboard nginx recognizes requests for `10.42.1.2` and proxies them
through an internal host relay to the RCP web panel at `http://10.42.0.2`. OTBR
continues to use the original RCP socket at `10.42.0.2:6638`; that raw RCP port
is not exposed on Ethernet. Dashboard remains the default HTTP service on
`10.42.0.1` and `10.42.1.1`.

## Host preparation

Before starting OTBR, run the host prerequisite helper:

```bash
./scripts/openthread-host-setup.sh --check
```

To apply the required host changes:

```bash
./scripts/openthread-host-setup.sh --apply
```

This helper is intended to be idempotent.

Important Raspberry Pi requirement:

- the AP profile on the AP interface must use `ipv6.method link-local`

That is handled by `scripts/rpi-nm-ap.sh` in the normal RPi setup flow.

## Start and restart

Start OTBR:

```bash
./scripts/restart-openthread.sh
```

This script:

1. runs the host prerequisite check
2. starts `openthread-border-router`
3. verifies `otbr-agent`
4. retries agent restart or one container recreate if readiness is delayed

Start the Matter-side services afterwards:

```bash
./scripts/restart-matter-server.sh
```

BLE commissioning policy:

- Use the Raspberry Pi internal BLE adapter as `hci0`.
- Or disable BLE entirely with `MATTER_BLE_MODE=disabled` and use network-only commissioning.
- The external USB BLE workflow is intentionally not used.
- If Linux exposes a different internal HCI index, fix the host mapping before starting Matter services; this lab workflow expects internal BLE at `hci0`.
- If `matter-server` has a stale adapter value or BLE connection timeout, rerun `./scripts/restart-matter-server.sh`. The script prepares `hci0` and recreates `matter-server` with `BLUETOOTH_ADAPTER=0` for internal BLE or an empty adapter value for disabled BLE.

## First-time dataset initialization

Only for a fresh `runtime/openthread/` state:

```bash
docker exec openthread-border-router ot-ctl dataset init new
docker exec openthread-border-router ot-ctl dataset networkname BMS-Thread
docker exec openthread-border-router ot-ctl dataset channel 20
docker exec openthread-border-router ot-ctl dataset commit active
docker exec openthread-border-router ot-ctl ifconfig up
docker exec openthread-border-router ot-ctl thread start
```

Security note:

- never log, paste, or commit `ot-ctl dataset active -x`

It contains Thread network credentials.

## Dataset location and inspection

The active Thread dataset belongs to OTBR, not Matter.js Server. The pinned OTBR
container stores it under `/var/lib/thread`; Compose persists that directory on
the host as `runtime/openthread/thread/`. The files in that directory are OTBR
runtime state, are not intended for manual editing, and must never be committed.

Show a non-secret operational summary:

```bash
docker exec openthread-border-router ot-ctl state
docker exec openthread-border-router ot-ctl dataset networkname
docker exec openthread-border-router ot-ctl dataset channel
```

The complete active dataset can be read as an operational TLV with the following
command, but its output contains the network key and other Thread credentials:

```bash
docker exec openthread-border-router ot-ctl dataset active -x
```

Do not paste that output into logs, chat, issue trackers, or tracked files. If a
local backup is required, redirect it to a root-readable file outside the Git
worktree and protect it with mode `0600`.

## Useful checks

Container and service state:

```bash
docker compose -f docker-compose.yml -f docker-compose.override.yml --profile thread ps
docker logs -f openthread-border-router
```

OTBR agent state:

```bash
docker exec openthread-border-router ot-ctl state
docker exec openthread-border-router service otbr-agent status
```

## Topology expectations

OTBR is one side of the topology model, but it is not the only source of truth.

The canonical `/thread-topology` snapshot is built by merging:

- Matter inventory from Matter.js Server
- OTBR router/neighbor/meshdiag diagnostics
- ordered backend association rules

If OTBR reports only `rloc-only` children, the backend may still produce a fully associated topology tree when Matter-side parent evidence is unique. See `docs/matter-thread-topology.md`.

## Common pitfalls

- OTBR starts but `otbr-agent` does not answer yet.
  Use `./scripts/restart-openthread.sh` instead of a raw `docker compose up`.
- `matter-server` is up but Thread commissioning/discovery is broken.
  Check that the RPi AP still has `ipv6.method link-local`.
- A node is visible in OTBR diagnostics but missing from the console tree.
  Inspect `/matter/thread-topology` and compare warnings with Matter inventory.
- Dataset/state was wiped.
  Reinitialize the dataset and recommission nodes if needed.

## Matter Server BLE policy

`matter-server` commissioning in this project supports only two BLE policies: Raspberry Pi internal `hci0`, or no BLE at all.

- Use `MATTER_BLE_MODE=internal ./scripts/restart-matter-server.sh` for BLE commissioning through internal `hci0`.
- Use `MATTER_BLE_MODE=disabled ./scripts/restart-matter-server.sh` for IP-only commissioning of devices that are already reachable on the network.
- Do not use an external USB BLE adapter in this workflow.
- Start Matter services via `./scripts/restart-matter-server.sh` so the container is recreated with the intended `BLUETOOTH_ADAPTER` value.
- Do not restart `matter-server` with raw `docker restart`; that preserves the old `BLUETOOTH_ADAPTER` value after Linux renumbers HCI devices.
- For fresh or factory-reset Thread devices, call `commission_with_code` with the `MT:...` QR payload and without `network_only`.
  `network_only: true` disables BLE discovery and is only for devices already reachable on the IP network.

Known BLE adapter policy:

- Supported: Raspberry Pi internal BLE as `hci0`.
- Supported: no BLE (`MATTER_BLE_MODE=disabled`) for network-only commissioning.
- Unsupported: external USB BLE adapters; this workflow intentionally avoids them.
- Unsupported: MediaTek `0e8d:7961` Wi-Fi/AP combo BLE; it is not suitable for Matter commissioning in this stack.
- Keep Wi-Fi connected during BLE tests; the restart script does not disconnect `wlan0` or `wlan1`.
