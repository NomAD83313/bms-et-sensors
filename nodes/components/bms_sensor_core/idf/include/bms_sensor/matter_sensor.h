#pragma once

#include "bms_node_core/endpoint_labels.h"
#include "driver/i2c_master.h"
#include "esp_matter.h"

#include <vector>

namespace bms_sensor {

// Hardware the board offers to its sensors. The board owns the buses.
struct BoardContext {
    i2c_master_bus_handle_t i2c = nullptr;
};

// A sensor attached to a Matter node on ESP-IDF.
class MatterSensor {
public:
    virtual ~MatterSensor() = default;
    // Creates the endpoints. A missing chip is not an error: values stay null.
    virtual esp_err_t create_endpoints(esp_matter::node_t *node, const BoardContext &board) = 0;
    virtual void add_labels(std::vector<bms_node_core::EndpointLabel> &labels) const = 0;
    // Reads the chip and updates the attributes.
    virtual void poll() = 0;
};

} // namespace bms_sensor
