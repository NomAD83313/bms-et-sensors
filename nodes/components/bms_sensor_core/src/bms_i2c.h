#pragma once

#include <stddef.h>
#include <stdint.h>

namespace bms_sensor {

// One I2C target. Each platform (ESP-IDF, Arduino) provides an implementation,
// so sensor drivers carry no platform dependency.
class I2cDevice {
public:
    virtual ~I2cDevice() = default;
    virtual bool write(const uint8_t *data, size_t size) = 0;
    virtual bool read(uint8_t reg, uint8_t *data, size_t size) = 0;
    virtual void delay_ms(uint32_t ms) = 0;
};

} // namespace bms_sensor
