# DOA Radio Nodes

Firmware workspace for BMS DOA Matter nodes.

## Projects

- `esp32c6DevKitC/matter-node` - Matter over Thread node for `ESP32-C6-DevKitC-1-N4`
- `lilygoTEnergyS3/matter-wifi-node` - Matter over Wi-Fi node for `LILYGO T-Energy-S3`
- `xiaoEsp32C6/matter-wifi-node` - Matter over Wi-Fi BMA400 acceleration, tilt, and rail motion for Seeed Studio XIAO ESP32-C6

## Documentation

- [AMD64 build host setup](../docs/amd64-node-build-host.md)
- [ESP32-C6-DevKitC](./ESP32-C6-DevKitC.md)
- [LILYGO T-Energy-S3](./LILYGO-T-Energy-S3.md)
- [Seeed Studio XIAO ESP32-C6](./XIAO-ESP32-C6.md)

## Shared Components

- `components/bms_node_core` — shared ESP-IDF component used by all board firmwares
  - `BoardIdentity` — POD struct describing per-board identity (VID, PID, names, serial prefix, HW/SW version, rotating-ID flag)
  - `DeviceInfoProvider` — implements `chip::DeviceLayer::DeviceInstanceInfoProvider`; builds a MAC-derived serial number at construction time
  - `install_device_identity()` — registers the provider with both the esp_matter layer and the chip layer, and persists the serial to the `chip-factory` NVS partition
  - `ensure_serial_number_attribute()` — adds the Basic Information `SerialNumber` attribute (0/40/15) after `node::create()`, so controllers and the Pi console can read the serial
  - `chip_temperature_*()` (`chip_temperature.h`) — owns the on-chip temperature driver and adds a Temperature Sensor endpoint with the ESP die temperature; create it after the board's own endpoints so existing endpoint IDs stay unchanged
  - `configure_wifi_hostname_from_serial()` — Wi-Fi boards only; sets the STA DHCP hostname to the serial before `esp_matter::start()`, so the Pi Matter console can match the node to its AP client (IP, MAC, RSSI)

Each board's `main.cpp` declares a `constexpr BoardIdentity` and a static `DeviceInfoProvider`, then calls `install_device_identity()` in `app_main`. Adding `bms_node_core` to a board's `REQUIRES` in its `main/CMakeLists.txt` is all that is needed to pull in the component.

### Sensor library

Sensors live in `components/bms_sensor_<name>`. A node selects them in its
project `CMakeLists.txt`, for example `set(BMS_SENSORS bme280)`; the list order
is the endpoint creation order. `cmake/sensors.cmake` generates the registry
that `main.cpp` iterates. The board owns the buses (`bms_sensor::BoardContext`).

- `bms_sensor_core` — platform-independent bus interface (`bms_i2c.h`) and the
  ESP-IDF/Matter side (`MatterSensor`, `IdfI2cDevice`, registry)
- `bms_sensor_bme280` — temperature, humidity and pressure endpoints; values
  are null while the chip is missing

Drivers in each component's `src/` do not depend on ESP-IDF and are tested on
the host (`tests/test_node_bme280.py`). LILYGO is migrated; BMA400 (XIAO),
battery, button and DevKitC follow.

### Wi-Fi failover for new Matter nodes

`components/bms_wifi_failover` is an opt-in ESP-IDF component for Matter over
Wi-Fi. It switches between WPA2/WPA3-Personal networks with the SSID prefix
configured in `MATTER_WIFI_SSID_PREFIX` and a shared passphrase. LILYGO is the
reference integration.

1. Add `bms_wifi_failover` to `REQUIRES` in the node's `main/CMakeLists.txt`.
2. Include `bms_wifi_failover/wifi_failover.h` and schedule
   `bms_wifi_failover::start()` on the Matter stack after `esp_matter::start()`.
3. If the node has a commissioning button, call
   `bms_wifi_failover::defer_commissioning(your_open_window_callback)` on the
   Matter stack before opening the window. When it returns true, let the
   component retry the request after the Wi-Fi operation.

The default Wi-Fi prefix is `BMSensors-`. Set `MATTER_WIFI_SSID_PREFIX` in
the build host's local `.env` to override it. On each Pi set `AP_SSID` to a name starting
with that prefix and use the same `AP_PASSWORD` on all participating APs.
The Matter collector syncs the local AP settings to Matter Server on connect.
Recreate it after changing the access point credentials.

Matter commissioning saves the credentials in the node's NVS. The component
reuses that passphrase from the saved Wi-Fi profile.

### Local firmware configuration

For lab Wi-Fi auto-commissioning, use the same local `MATTER_NODE_SETUP_PIN`
on the build host and participating Pi hosts. Assign a unique decimal
`MATTER_WIFI_DISCRIMINATOR` (0–4095) to each LILYGO or XIAO build. On each
participating Pi set `MATTER_WIFI_AUTO_COMMISSION=true` and recreate
`matter-collector`. The collector uses network-only commissioning when a
supported device advertises an open basic commissioning window. On a
commissioned LILYGO, hold BOOT for about seven seconds and release to open
that window. Test firmware requires the Matter Server Test DCL option.
Use a shared PIN only on trusted lab networks.

LILYGO and XIAO builds embed the local `AP_PASSWORD` by default. With empty NVS, the
node searches for a matching secured AP and opens a three-minute IP-only
commissioning window after connecting. Reboot to reopen the initial window.
Treat the resulting firmware image as a credential. Set
`MATTER_WIFI_BOOTSTRAP=false` for builds that should receive Wi-Fi credentials
through BLE commissioning.

Set `MATTER_NODE_SETUP_PIN` to a valid eight-digit Matter PIN in the local
`.env` before building a node. LILYGO and DevKitC use it to generate their
onboarding cards. XIAO uses the shared Wi-Fi commissioning flow.
Keep firmware images and onboarding cards with their intended operators.

For over-the-air reboot on LILYGO and DevKitC, set the same
`MATTER_NODE_REBOOT_ENABLE_KEY` in the build host and Pi `.env` files. Use
32 hexadecimal digits. Leave it blank to disable the command.

With an existing local `sdkconfig`, select **ESP Matter → Commissionable Data
Provider options → Commissionable Data - Custom** and disable **Enable Test
Setup Parameters** in `idf.py menuconfig` once. Fresh configurations use these
settings by default. The device keeps its stored Matter pairing.

## Notes

- Current commissioning data is lab-only and uses test VID/PID.
- Printable onboarding cards are generated from each project `CMakeLists.txt`.
- For normal app updates, keep NVS intact so the node stays paired.
- Full erase or factory reset requires fresh commissioning.
- Keep radio behavior inside the assigned standards: Matter over Thread via
  OTBR for Thread nodes, and Matter over Wi-Fi for Wi-Fi nodes.
- If a proposed feature, diagnostic path, or integration would add data outside
  those protocols, call that out explicitly before implementing it.

## Firmware versioning

`cmake/firmware_version.cmake` sets the Matter version for every board:

- `SoftwareVersion` (0/40/9) = `0xE0000000` + seconds since 2026-01-01 UTC.
  The time is the HEAD commit time for a clean `nodes/` tree. With uncommitted
  changes it is the newest modification time of a changed file (at least the
  commit time + 1 s). Each code change therefore gets a higher number, which
  Matter OTA requires, and rebuilding unchanged code keeps the same number.
- `SoftwareVersionString` (0/40/10) = 12-character HEAD hash, with `-dirty`
  for uncommitted changes.
- CMake re-runs configure when HEAD moves or a tracked file under `nodes/`
  changes, so a plain `idf.py build` never reuses a stale version.
- The base stays above the older hash-based numbers (all lab nodes were below
  `0xE0000000`) and lasts until 2043.
- Overrides: `-DMATTER_NODE_SOFTWARE_VERSION_U32=<hex>` and
  `-DMATTER_NODE_FIRMWARE_VERSION=<string>`.

## OTA Status

OTA support is staged board-by-board.

| Board | OTA status | Notes |
| --- | --- | --- |
| `ESP32-C6-DevKitC` | Validated lab prototype | Uses two OTA app slots and Matter OTA Requestor. NVS remains at `0x9000`; first Matter OTA transfer succeeded on 2026-04-27. |
| `XIAO ESP32-C6` | Validated over Wi-Fi | Two OTA app slots, no app rollback. On 2026-12-02 an image was uploaded to Matter.js Server (`initiate_ota_upload` + `POST /ota-upload/<id>`, needs `MATTER_SERVER_ENABLE_TEST_NET_DCL=true`) and applied with `update_node`; pairing was preserved. |

For the DevKitC prototype, build with a clean OTA sdkconfig so existing local
`sdkconfig` files do not mask `sdkconfig.defaults`:

```bash
cd esp32c6DevKitC/matter-node
source /home/ets/.espressif/tools/activate_idf_v5.4.1.sh
/home/ets/.espressif/tools/python/v5.4.1/venv/bin/python \
  /home/ets/.espressif/v5.4.1/esp-idf/tools/idf.py \
  -B build-ota \
  -DSDKCONFIG=$PWD/build-ota/sdkconfig \
  build
```

This creates:

- `build-ota/esp32c6_devkitc_matter_node.bin` for serial flashing into `ota_0`
- `build-ota/esp32c6_devkitc_matter_node-ota.bin` for a Matter OTA provider

First migration to the OTA partition table should be flashed without
`erase-flash`. The first DevKitC lab migration on 2026-04-27 preserved Matter
pairing because NVS stays at `0x9000`, and the first real Matter OTA transfer
succeeded. Validate rollback and failed-transfer behavior before copying the
layout to other boards.
