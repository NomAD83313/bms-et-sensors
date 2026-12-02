#pragma once

#include "esp_err.h"
#include "esp_matter.h"

#include <cstdint>

namespace bms_node_core {

// Internal die temperature of the ESP chip, exposed as its own Matter
// Temperature Sensor endpoint so dashboards can show it next to external sensors.

// Installs and enables the on-chip temperature sensor driver. Safe to call more than once.
esp_err_t chip_temperature_init();

// Reads the die temperature in degrees Celsius; requires chip_temperature_init().
esp_err_t chip_temperature_read(float &celsius);

// Adds the Temperature Sensor endpoint. Call after node::create() and after the board's
// own endpoints, so existing endpoint IDs stay unchanged.
esp_err_t chip_temperature_create_endpoint(esp_matter::node_t *node);

// Endpoint ID created by chip_temperature_create_endpoint(), or 0 when absent.
uint16_t chip_temperature_endpoint_id();

// Reads the die temperature and publishes it as MeasuredValue (0.01 degC).
esp_err_t chip_temperature_report();

}  // namespace bms_node_core
