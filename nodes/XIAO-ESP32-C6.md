# Seeed Studio XIAO ESP32-C6 + BMA400

The firmware in `xiaoEsp32C6/matter-wifi-node` uses Matter over 2.4 GHz Wi-Fi and the shared BMS access-point bootstrap.

## Wiring

Connect the Grove BMA400 to 3.3 V, GND, D4/GPIO22 (SDA), and D5/GPIO23 (SCL). The firmware verifies the Bosch chip ID at I²C address 0x15 or 0x14. The BMA400 is the only required peripheral. The optional SSD1306 OLED on the Expansion Board shares the bus at 0x3C.

## Build and commission

Use the [ESP-IDF / ESP-Matter build environment](../docs/amd64-node-build-host.md). From the repository root run `./scripts/build-node-xiao-esp32c6.sh`, then use `idf.py -p <verified-XIAO-port> flash` from the firmware directory. Normal flashing preserves NVS.

Set the project `AP_PASSWORD` and `MATTER_NODE_SETUP_PIN` in the build checkout's local `.env`. A clean node joins a matching `BMSensors-*` access point and opens an IP-only commissioning window. Enable Wi-Fi auto-commissioning and Test DCL on the Pi. See the [shared settings](README.md#local-firmware-configuration). The XIAO user LED lights when Wi-Fi connects.

For use outside BMS, build with `MATTER_WIFI_BOOTSTRAP=false` and an individual
`MATTER_NODE_SETUP_PIN`. This image omits the BMS AP password. On a clean
node, use the USB onboarding code with a Matter controller that can provision
Wi-Fi over BLE. Lab firmware uses SDK development attestation; a production
controller may require production device attestation.

## Telemetry

The rail estimator uses only the BMA400 Y axis. Keep the carriage stationary for about one second at boot. Align Y with the rail, with +Y pointing right.

The firmware reads the BMA400 at a target rate of 100 Hz and reports orientation approximately once per second. It estimates rail velocity by integrating bias-corrected acceleration. A start or reversal needs about 30 ms of confirmation. A braking impulse followed by about 120 ms of quiet samples at low estimated velocity confirms a stop. If the filtered Y signal stays within 12 mg of its reference for two seconds without a confirmed stop, the estimator reports unknown and resets its baseline. A direction also expires after three seconds without a confirmed stop or reversal. This bound is intended for short rail moves and clears accumulated velocity even when vibration keeps interrupting the quiet timer. An accelerometer alone cannot distinguish stillness from steady coasting. Verify the thresholds on the actual rail.

The OLED shows the last published Matter values: Y-axis direction, transition
time in seconds since boot, X/Y/Z acceleration in mg, and pitch and roll in
degrees. Dashes indicate unavailable values. If an active OLED misses an I²C
transfer, the firmware retries display initialization every two seconds.

Endpoint 1 is a Generic Switch with the standard Switch cluster (`0x003B`)
and the LatchingSwitch feature. The read-only `CurrentPosition` values
are 0 for stopped, 1 for −Y, 2 for +Y, and 3 for unknown. Each confirmed
change emits a `SwitchLatched` event. Re-interview an existing node after
upgrading to discover the endpoint.

For rail tuning, build with `./scripts/build-node-xiao-esp32c6.sh -D BMS_XIAO_TRACE_Y=ON`.
The serial log contains `RAIL_Y,uptime_ms,acceleration_mg,current_position`
lines with the actual sample timestamps. Set `-D BMS_XIAO_TRACE_Y=OFF` for
normal builds.

The manufacturer-specific cluster `0xFFF1FC00` (decimal `4294048768`) on endpoint 0 has these numeric attributes:

| ID | Value |
| --- | --- |
| 0, 1, 2 | X, Y, Z acceleration in mg |
| 3 | Pitch in hundredths of a degree |
| 4 | Roll in hundredths of a degree |
| 5 | Rail transition packed as `uptime_ms * 8 + axis * 4 + state`. Axis is 0 for X and 1 for Y. State is 0 for unknown, 1 for stopped, 2 for negative, and 3 for positive. Zero uptime indicates no detected transition yet. |

Tilt assumes gravity dominates the sample. The firmware suppresses tilt outside 0.8–1.2 g and roll near the pitch singularity. The accelerometer alone cannot determine yaw. Sensor axes follow the BMA400 board's mounting orientation.

The node stays associated with Wi-Fi for live reporting.

## References

- [XIAO pinout](https://wiki.seeedstudio.com/xiao_esp32c6_getting_started/)
- [Expansion Base](https://wiki.seeedstudio.com/Seeeduino-XIAO-Expansion-Board/)
- [Grove BMA400](https://wiki.seeedstudio.com/Grove-3-Axis_Digital_Accelerometer%C2%B116g_Ultra-low_Power-BMA400/)
- [Bosch datasheet](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bma400-ds000.pdf)
