#pragma once

#include "esp_err.h"
#include "esp_matter.h"

#include <cstddef>
#include <cstdint>

namespace bms_node_core {

// Fixed Label cluster (0x0040) entries that name the sensor behind an endpoint,
// for example {6, "Label", "ESP32-S3 chip"}. Controllers such as dashboards use the
// "Label" key to tell several sensors of the same type apart.
struct EndpointLabel {
    uint16_t endpoint_id;
    const char *label;
    const char *value;
};

// Registers the label table with the Matter stack. The table must outlive the
// device (use static storage). Call before esp_matter::start(); requires
// CONFIG_CUSTOM_DEVICE_INFO_PROVIDER=y.
esp_err_t install_endpoint_labels(const EndpointLabel *labels, size_t count);

// Adds the Fixed Label cluster to every endpoint present in the table.
// Call after all labelled endpoints exist and before esp_matter::start().
esp_err_t create_endpoint_label_clusters(esp_matter::node_t *node);

}  // namespace bms_node_core
