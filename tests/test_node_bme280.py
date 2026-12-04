"""Host test for the platform-independent BME280 driver.

Calibration and raw values are the worked example from the Bosch datasheet.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

_COMPONENTS = Path(__file__).resolve().parents[1] / "nodes/components"
_CXX = shutil.which("g++") or shutil.which("c++") or shutil.which("clang++")

_DRIVER = r"""
#include "bms_bme280.h"
#include <cstdio>
#include <cstring>

struct FakeChip : bms_sensor::I2cDevice {
    uint8_t reg[256] = {};
    bool write(const uint8_t *, size_t) override { return true; }
    bool read(uint8_t at, uint8_t *data, size_t size) override
    {
        std::memcpy(data, reg + at, size);
        return true;
    }
    void delay_ms(uint32_t) override {}
    void le16(int at, int value)
    {
        reg[at] = value & 0xFF;
        reg[at + 1] = (value >> 8) & 0xFF;
    }
};

int main()
{
    FakeChip chip;
    const int calibration[] = {27504, 26435, -1000, 36477, -10685, 3024, 2855, 140, -7, 15500, -14600, 6000};
    for (int i = 0; i < 12; ++i) {
        chip.le16(0x88 + 2 * i, calibration[i]);
    }
    const uint8_t raw[] = {0x65, 0x5A, 0xC0, 0x7E, 0xED, 0x00, 0x00, 0x00}; // adc_P 415148, adc_T 519888
    std::memcpy(chip.reg + 0xF7, raw, sizeof(raw));

    bms_sensor::Bme280 sensor;
    bms_sensor::Bme280::Sample sample;
    if (sensor.begin(chip) || sensor.read(sample)) {
        return 1; // A wrong chip id must be rejected.
    }
    chip.reg[0xD0] = 0x60;
    if (!sensor.begin(chip) || !sensor.read(sample)) {
        return 2;
    }
    std::printf("%.2f %.0f\n", sample.temperature_c, sample.pressure_pa);
}
"""


@unittest.skipUnless(_CXX, "Requires a host C++ compiler")
class Bme280DriverTests(unittest.TestCase):
    def test_datasheet_example(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "driver.cpp"
            source.write_text(_DRIVER)
            binary = Path(tmp) / "driver"
            subprocess.run(
                [_CXX, "-std=c++17", "-Wall", "-Werror",
                 "-I", str(_COMPONENTS / "bms_sensor_core/src"),
                 "-I", str(_COMPONENTS / "bms_sensor_bme280/src"),
                 str(source), str(_COMPONENTS / "bms_sensor_bme280/src/bms_bme280.cpp"), "-o", str(binary)],
                check=True,
            )
            result = subprocess.run([str(binary)], capture_output=True, text=True, check=True)
        temperature, pressure = result.stdout.split()
        self.assertEqual(temperature, "25.08")
        self.assertLessEqual(abs(int(pressure) - 100653), 1)


if __name__ == "__main__":
    unittest.main()
