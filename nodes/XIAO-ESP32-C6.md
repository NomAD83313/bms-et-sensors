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

The rail direction comes from the BMA400 Y axis. Align Y with the rail, with +Y pointing right. Vibration is measured on all three axes. Keep the carriage stationary for about one second at boot to calibrate the Y offset.

The firmware reads the BMA400 at a target rate of 100 Hz and reports orientation approximately once per second. The estimator works as follows:

1. At rest, the Y offset is averaged to remove gravity from a tilted rail or sensor. It is recalibrated at every stop.
2. A Y deviation of at least 15 mg or vibration starts a 300 ms window. The bias-corrected Y acceleration is summed over the window, and the sign of the sum gives the direction. The transition time is the start of the window.
3. A direction needs at least 100 ms of vibration inside the window. A shift without vibration is treated as tilt and absorbed into the offset.
4. The direction is held while vibration lasts. Braking alone does not change it.
5. A stop is reported after 200 ms without vibration, about 0.25 s after the shaking ends.
6. If vibration returns within one second of a stop and the new window shows no clear direction, the previous direction resumes. A lull in steady motion carries no acceleration to sum.
7. During motion, Y acceleration of 12 mg or more is integrated into a speed estimate; steady motion adds nothing. If an opposing push drives the estimate past zero by more than half of its peak while the carriage keeps vibrating, the estimator reports a reversal without a stop. Vigorous motion (peak of at least 25 mg·s) confirms it after 50 ms, so back-and-forth swings are followed swing by swing. Gentle motion confirms it only 300 ms after the push ends, because a slow start can be lost below the 12 mg gate and make a plain stop overshoot. The transition time is the moment of zero speed. After a resumed direction the speed is unknown, so this check stays off until the next start.

Vibration means that at least half of the recent samples change the X/Y/Z vector by 6 mg or more from the previous sample. The share rises slowly and falls fast, so a single step from a tilt or a knock does not count, and lulls shorter than about 120 ms do not report a stop. Verify the thresholds on the actual rail.

The OLED shows the last published Matter values: Y-axis direction, transition
time in seconds since boot, X/Y/Z acceleration in mg, and pitch and roll in
degrees. Dashes indicate unavailable values. If an active OLED misses an I²C
transfer, the firmware retries display initialization every two seconds.

To save battery power the OLED sleeps unless something keeps it on: it stays
on for 120 seconds after boot and after a press of the Expansion Board user
button (D1/GPIO1), and for 30 seconds after a rail state change. The longer
remaining window wins. Wi-Fi runs in modem power save (`WIFI_PS_MIN_MODEM`);
reports from the node still leave immediately.

Endpoint 1 is a Generic Switch with the standard Switch cluster (`0x003B`)
and the LatchingSwitch feature. The read-only `CurrentPosition` values
are 0 for −Y, 1 for stopped, 2 for +Y, and 3 for unknown. Each confirmed
change emits a `SwitchLatched` event. Re-interview an existing node after
upgrading to discover the endpoint.

Endpoint 2 is a Temperature Sensor with the ESP32-C6 die temperature,
updated every 10 seconds. Re-interview an existing node after upgrading to
discover it as well.

For rail tuning, build with `./scripts/build-node-xiao-esp32c6.sh -D BMS_XIAO_TRACE_Y=ON`.
The serial log contains `RAIL,uptime_ms,x_mg,y_mg,z_mg,vibration_mg,current_position`
lines with the actual sample timestamps. `vibration_mg` is the RMS sample-to-sample
change of the vector and helps tune the 6 mg vibration threshold. Set `-D BMS_XIAO_TRACE_Y=OFF` for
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
