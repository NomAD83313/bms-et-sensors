#pragma once

#include "bms_i2c.h"

namespace bms_sensor {

class Bme280 {
public:
    static constexpr uint8_t kAddressLow = 0x76;
    static constexpr uint8_t kAddressHigh = 0x77;

    struct Sample {
        float temperature_c = 0.0f;
        float humidity_pct = 0.0f;
        float pressure_pa = 0.0f;
    };

    // Checks the chip id, resets the chip and loads its calibration.
    bool begin(I2cDevice &device);
    // Runs one forced conversion.
    bool read(Sample &sample);

private:
    struct Calibration {
        uint16_t dig_t1;
        int16_t dig_t2, dig_t3;
        uint16_t dig_p1;
        int16_t dig_p2, dig_p3, dig_p4, dig_p5, dig_p6, dig_p7, dig_p8, dig_p9;
        uint8_t dig_h1;
        int16_t dig_h2;
        uint8_t dig_h3;
        int16_t dig_h4, dig_h5;
        int8_t dig_h6;
    };

    bool write_register(uint8_t reg, uint8_t value);
    bool read_calibration();

    I2cDevice *device_ = nullptr;
    Calibration cal_ = {};
};

} // namespace bms_sensor
