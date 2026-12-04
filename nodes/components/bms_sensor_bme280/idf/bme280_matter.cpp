#include "bms_bme280.h"
#include "bms_sensor/idf_i2c.h"
#include "bms_sensor/matter_sensor.h"
#include "esp_log.h"
#include "esp_matter_endpoint.h"

#include <clusters/PressureMeasurement/AttributeIds.h>
#include <clusters/PressureMeasurement/ClusterId.h>
#include <clusters/RelativeHumidityMeasurement/AttributeIds.h>
#include <clusters/RelativeHumidityMeasurement/ClusterId.h>
#include <clusters/TemperatureMeasurement/AttributeIds.h>
#include <clusters/TemperatureMeasurement/ClusterId.h>

#include <algorithm>
#include <cmath>

namespace bms_sensor {
namespace {

using namespace esp_matter;
using namespace esp_matter::endpoint;
namespace Clusters = chip::app::Clusters;

constexpr char TAG[] = "bme280";
constexpr int8_t kMatterPressureScale = -2;

class Bme280MatterSensor : public MatterSensor {
public:
    esp_err_t create_endpoints(node_t *node, const BoardContext &board) override
    {
        bus_ = board.i2c;

        temperature_sensor::config_t temperature_config;
        endpoint_t *temperature = temperature_sensor::create(node, &temperature_config, ENDPOINT_FLAG_NONE, nullptr);
        humidity_sensor::config_t humidity_config;
        endpoint_t *humidity = humidity_sensor::create(node, &humidity_config, ENDPOINT_FLAG_NONE, nullptr);
        pressure_sensor::config_t pressure_config;
        endpoint_t *pressure = pressure_sensor::create(node, &pressure_config, ENDPOINT_FLAG_NONE, nullptr);
        if (!temperature || !humidity || !pressure) {
            return ESP_ERR_NO_MEM;
        }
        cluster_t *pressure_cluster = cluster::get(pressure, Clusters::PressureMeasurement::Id);
        if (!pressure_cluster) {
            return ESP_ERR_NOT_FOUND;
        }
        cluster::pressure_measurement::feature::extended::config_t extended_config;
        extended_config.scale = kMatterPressureScale;
        const esp_err_t err = cluster::pressure_measurement::feature::extended::add(pressure_cluster, &extended_config);
        if (err != ESP_OK) {
            return err;
        }

        temperature_ep_ = endpoint::get_id(temperature);
        humidity_ep_ = endpoint::get_id(humidity);
        pressure_ep_ = endpoint::get_id(pressure);
        ESP_LOGI(TAG, "Endpoints: temperature=%u humidity=%u pressure=%u",
                 temperature_ep_, humidity_ep_, pressure_ep_);
        connect();
        return ESP_OK;
    }

    void add_labels(std::vector<bms_node_core::EndpointLabel> &labels) const override
    {
        for (const uint16_t id : {temperature_ep_, humidity_ep_, pressure_ep_}) {
            labels.push_back({id, "Label", "BME280"});
        }
    }

    void poll() override
    {
        Bme280::Sample sample;
        if (!connected_) {
            connect();
        }
        if (connected_ && !chip_.read(sample)) {
            ESP_LOGW(TAG, "Read failed");
            connected_ = false;
        }
        publish(sample);
    }

private:
    void connect()
    {
        for (const uint8_t address : {Bme280::kAddressLow, Bme280::kAddressHigh}) {
            if (device_.open(bus_, address) && chip_.begin(device_)) {
                ESP_LOGI(TAG, "Detected at I2C address 0x%02x", address);
                connected_ = true;
                return;
            }
        }
        device_.close();
        ESP_LOGW(TAG, "Not found");
    }

    void set(uint16_t endpoint_id, uint32_t cluster_id, uint32_t attribute_id, esp_matter_attr_val_t value)
    {
        const esp_err_t err = attribute::update(endpoint_id, cluster_id, attribute_id, &value);
        if (err != ESP_OK) {
            ESP_LOGW(TAG, "Attribute update failed on endpoint %u: %s", endpoint_id, esp_err_to_name(err));
        }
    }

    // Publishes null values while the chip is unavailable.
    void publish(const Bme280::Sample &sample)
    {
        nullable<int16_t> temperature;
        nullable<uint16_t> humidity;
        nullable<int16_t> pressure;
        nullable<int16_t> scaled_pressure;
        if (connected_) {
            ESP_LOGI(TAG, "%.2fC %.2f%%RH %.2fhPa",
                     sample.temperature_c, sample.humidity_pct, sample.pressure_pa / 100.0f);
            // Matter units: 0.01 C, 0.01 %RH, kPa and kPa * 10^-scale.
            temperature = static_cast<int16_t>(sample.temperature_c * 100.0f);
            humidity = static_cast<uint16_t>(std::clamp(sample.humidity_pct * 100.0f, 0.0f, 10000.0f));
            pressure = static_cast<int16_t>(std::clamp(sample.pressure_pa / 1000.0f, -32768.0f, 32767.0f));
            scaled_pressure = static_cast<int16_t>(
                std::clamp(std::round(sample.pressure_pa / 10.0f), -32768.0f, 32767.0f));
        }
        set(temperature_ep_, Clusters::TemperatureMeasurement::Id,
            Clusters::TemperatureMeasurement::Attributes::MeasuredValue::Id,
            esp_matter_nullable_int16(temperature));
        set(humidity_ep_, Clusters::RelativeHumidityMeasurement::Id,
            Clusters::RelativeHumidityMeasurement::Attributes::MeasuredValue::Id,
            esp_matter_nullable_uint16(humidity));
        set(pressure_ep_, Clusters::PressureMeasurement::Id,
            Clusters::PressureMeasurement::Attributes::MeasuredValue::Id,
            esp_matter_nullable_int16(pressure));
        set(pressure_ep_, Clusters::PressureMeasurement::Id,
            Clusters::PressureMeasurement::Attributes::ScaledValue::Id,
            esp_matter_nullable_int16(scaled_pressure));
    }

    i2c_master_bus_handle_t bus_ = nullptr;
    IdfI2cDevice device_;
    Bme280 chip_;
    bool connected_ = false;
    uint16_t temperature_ep_ = 0;
    uint16_t humidity_ep_ = 0;
    uint16_t pressure_ep_ = 0;
};

} // namespace

MatterSensor &bme280_sensor()
{
    static Bme280MatterSensor sensor;
    return sensor;
}

} // namespace bms_sensor
