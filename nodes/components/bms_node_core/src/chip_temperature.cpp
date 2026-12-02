#include "bms_node_core/chip_temperature.h"

#include "driver/temperature_sensor.h"
#include "esp_check.h"
#include "esp_log.h"
#include "esp_matter_endpoint.h"

#include <cmath>

#include <clusters/TemperatureMeasurement/AttributeIds.h>
#include <clusters/TemperatureMeasurement/ClusterId.h>

namespace bms_node_core {

namespace {
constexpr const char *kTag = "bms_node_core/chip_temp";
temperature_sensor_handle_t s_handle = nullptr;
uint16_t s_endpoint_id = 0;
}  // namespace

esp_err_t chip_temperature_init() {
    if (s_handle) {
        return ESP_OK;
    }
    // -10..80 degC covers a powered die in a lab enclosure with the best accuracy band.
    temperature_sensor_config_t config = TEMPERATURE_SENSOR_CONFIG_DEFAULT(-10, 80);
    ESP_RETURN_ON_ERROR(temperature_sensor_install(&config, &s_handle), kTag, "install failed");
    esp_err_t err = temperature_sensor_enable(s_handle);
    if (err != ESP_OK) {
        temperature_sensor_uninstall(s_handle);
        s_handle = nullptr;
        ESP_LOGE(kTag, "enable failed: %s", esp_err_to_name(err));
    }
    return err;
}

esp_err_t chip_temperature_read(float &celsius) {
    if (!s_handle) {
        return ESP_ERR_INVALID_STATE;
    }
    return temperature_sensor_get_celsius(s_handle, &celsius);
}

esp_err_t chip_temperature_create_endpoint(esp_matter::node_t *node) {
    esp_matter::endpoint::temperature_sensor::config_t config;
    esp_matter::endpoint_t *endpoint =
        esp_matter::endpoint::temperature_sensor::create(node, &config, esp_matter::ENDPOINT_FLAG_NONE, nullptr);
    if (!endpoint) {
        ESP_LOGE(kTag, "Failed to create chip temperature endpoint");
        return ESP_FAIL;
    }
    s_endpoint_id = esp_matter::endpoint::get_id(endpoint);
    ESP_LOGI(kTag, "Chip temperature endpoint: %u", s_endpoint_id);
    return ESP_OK;
}

uint16_t chip_temperature_endpoint_id() {
    return s_endpoint_id;
}

esp_err_t chip_temperature_report() {
    if (s_endpoint_id == 0) {
        return ESP_ERR_INVALID_STATE;
    }
    float celsius = 0.0f;
    ESP_RETURN_ON_ERROR(chip_temperature_read(celsius), kTag, "read failed");
    esp_matter_attr_val_t value = esp_matter_nullable_int16(
        nullable<int16_t>(static_cast<int16_t>(std::lround(celsius * 100.0f))));
    return esp_matter::attribute::update(s_endpoint_id,
                                         chip::app::Clusters::TemperatureMeasurement::Id,
                                         chip::app::Clusters::TemperatureMeasurement::Attributes::MeasuredValue::Id,
                                         &value);
}

}  // namespace bms_node_core
