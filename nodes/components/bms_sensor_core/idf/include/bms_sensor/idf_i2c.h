#pragma once

#include "bms_i2c.h"
#include "driver/i2c_master.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

namespace bms_sensor {

class IdfI2cDevice : public I2cDevice {
public:
    ~IdfI2cDevice() override { close(); }

    // Returns false when nothing answers at the address.
    bool open(i2c_master_bus_handle_t bus, uint8_t address, uint32_t speed_hz = 100000)
    {
        close();
        if (!bus || i2c_master_probe(bus, address, kTimeoutMs) != ESP_OK) {
            return false;
        }
        i2c_device_config_t config = {};
        config.dev_addr_length = I2C_ADDR_BIT_LEN_7;
        config.device_address = address;
        config.scl_speed_hz = speed_hz;
        return i2c_master_bus_add_device(bus, &config, &device_) == ESP_OK;
    }

    void close()
    {
        if (device_) {
            i2c_master_bus_rm_device(device_);
            device_ = nullptr;
        }
    }

    bool write(const uint8_t *data, size_t size) override
    {
        return device_ && i2c_master_transmit(device_, data, size, kTimeoutMs) == ESP_OK;
    }

    bool read(uint8_t reg, uint8_t *data, size_t size) override
    {
        return device_ && i2c_master_transmit_receive(device_, &reg, 1, data, size, kTimeoutMs) == ESP_OK;
    }

    void delay_ms(uint32_t ms) override { vTaskDelay(pdMS_TO_TICKS(ms)); }

private:
    static constexpr int kTimeoutMs = 100;
    i2c_master_dev_handle_t device_ = nullptr;
};

} // namespace bms_sensor
