#include "bms_bme280.h"

namespace bms_sensor {
namespace {

uint16_t le_u16(const uint8_t *data)
{
    return static_cast<uint16_t>(data[0]) | (static_cast<uint16_t>(data[1]) << 8);
}

int16_t le_s16(const uint8_t *data)
{
    return static_cast<int16_t>(le_u16(data));
}

} // namespace

bool Bme280::write_register(uint8_t reg, uint8_t value)
{
    const uint8_t data[2] = {reg, value};
    return device_->write(data, sizeof(data));
}

bool Bme280::read_calibration()
{
    uint8_t calib1[26] = {};
    uint8_t calib2[7] = {};
    if (!device_->read(0x88, calib1, sizeof(calib1)) || !device_->read(0xE1, calib2, sizeof(calib2))) {
        return false;
    }

    Calibration cal = {};
    cal.dig_t1 = le_u16(&calib1[0]);
    cal.dig_t2 = le_s16(&calib1[2]);
    cal.dig_t3 = le_s16(&calib1[4]);
    cal.dig_p1 = le_u16(&calib1[6]);
    cal.dig_p2 = le_s16(&calib1[8]);
    cal.dig_p3 = le_s16(&calib1[10]);
    cal.dig_p4 = le_s16(&calib1[12]);
    cal.dig_p5 = le_s16(&calib1[14]);
    cal.dig_p6 = le_s16(&calib1[16]);
    cal.dig_p7 = le_s16(&calib1[18]);
    cal.dig_p8 = le_s16(&calib1[20]);
    cal.dig_p9 = le_s16(&calib1[22]);
    cal.dig_h1 = calib1[25];
    cal.dig_h2 = le_s16(&calib2[0]);
    cal.dig_h3 = calib2[2];
    cal.dig_h4 = static_cast<int16_t>((static_cast<int16_t>(calib2[3]) << 4) | (calib2[4] & 0x0F));
    cal.dig_h5 = static_cast<int16_t>((static_cast<int16_t>(calib2[5]) << 4) | (calib2[4] >> 4));
    cal.dig_h6 = static_cast<int8_t>(calib2[6]);

    if (cal.dig_t1 == 0 || cal.dig_p1 == 0) {
        return false;
    }
    cal_ = cal;
    return true;
}

bool Bme280::begin(I2cDevice &device)
{
    device_ = &device;
    uint8_t chip_id = 0;
    if (device_->read(0xD0, &chip_id, 1) && chip_id == 0x60 && write_register(0xE0, 0xB6)) {
        device_->delay_ms(20);
        // Humidity oversampling x1, no filter, sleep mode.
        if (read_calibration() && write_register(0xF2, 0x01) && write_register(0xF5, 0x00) &&
            write_register(0xF4, 0x24)) {
            return true;
        }
    }
    device_ = nullptr;
    return false;
}

bool Bme280::read(Sample &sample)
{
    if (!device_ || !write_register(0xF4, 0x25)) {
        return false;
    }
    device_->delay_ms(20);
    for (uint8_t i = 0; i < 5; ++i) {
        uint8_t status = 0;
        if (!device_->read(0xF3, &status, 1)) {
            return false;
        }
        if ((status & 0x08) == 0) {
            break;
        }
        device_->delay_ms(20);
    }

    uint8_t data[8] = {};
    if (!device_->read(0xF7, data, sizeof(data))) {
        return false;
    }

    const int32_t adc_p = (static_cast<int32_t>(data[0]) << 12) | (static_cast<int32_t>(data[1]) << 4) | (data[2] >> 4);
    const int32_t adc_t = (static_cast<int32_t>(data[3]) << 12) | (static_cast<int32_t>(data[4]) << 4) | (data[5] >> 4);
    const int32_t adc_h = (static_cast<int32_t>(data[6]) << 8) | data[7];
    const Calibration &cal = cal_;

    double var1 = (static_cast<double>(adc_t) / 16384.0 - static_cast<double>(cal.dig_t1) / 1024.0) * static_cast<double>(cal.dig_t2);
    double var2 = ((static_cast<double>(adc_t) / 131072.0 - static_cast<double>(cal.dig_t1) / 8192.0) *
                   (static_cast<double>(adc_t) / 131072.0 - static_cast<double>(cal.dig_t1) / 8192.0)) *
                  static_cast<double>(cal.dig_t3);
    const double t_fine = var1 + var2;
    const double temperature_c = t_fine / 5120.0;

    var1 = t_fine / 2.0 - 64000.0;
    var2 = var1 * var1 * static_cast<double>(cal.dig_p6) / 32768.0;
    var2 = var2 + var1 * static_cast<double>(cal.dig_p5) * 2.0;
    var2 = var2 / 4.0 + static_cast<double>(cal.dig_p4) * 65536.0;
    var1 = (static_cast<double>(cal.dig_p3) * var1 * var1 / 524288.0 + static_cast<double>(cal.dig_p2) * var1) / 524288.0;
    var1 = (1.0 + var1 / 32768.0) * static_cast<double>(cal.dig_p1);
    double pressure_pa = 0.0;
    if (var1 != 0.0) {
        pressure_pa = 1048576.0 - static_cast<double>(adc_p);
        pressure_pa = (pressure_pa - var2 / 4096.0) * 6250.0 / var1;
        var1 = static_cast<double>(cal.dig_p9) * pressure_pa * pressure_pa / 2147483648.0;
        var2 = pressure_pa * static_cast<double>(cal.dig_p8) / 32768.0;
        pressure_pa = pressure_pa + (var1 + var2 + static_cast<double>(cal.dig_p7)) / 16.0;
    }

    double humidity = t_fine - 76800.0;
    humidity = (static_cast<double>(adc_h) - (static_cast<double>(cal.dig_h4) * 64.0 +
                static_cast<double>(cal.dig_h5) / 16384.0 * humidity)) *
               (static_cast<double>(cal.dig_h2) / 65536.0 *
                (1.0 + static_cast<double>(cal.dig_h6) / 67108864.0 * humidity *
                 (1.0 + static_cast<double>(cal.dig_h3) / 67108864.0 * humidity)));
    humidity = humidity * (1.0 - static_cast<double>(cal.dig_h1) * humidity / 524288.0);
    humidity = humidity < 0.0 ? 0.0 : (humidity > 100.0 ? 100.0 : humidity);

    sample.temperature_c = static_cast<float>(temperature_c);
    sample.humidity_pct = static_cast<float>(humidity);
    sample.pressure_pa = static_cast<float>(pressure_pa);
    return true;
}

} // namespace bms_sensor
