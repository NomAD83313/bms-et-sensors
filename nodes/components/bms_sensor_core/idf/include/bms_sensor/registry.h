#pragma once

#include "bms_sensor/matter_sensor.h"

namespace bms_sensor {

// The sensors listed in the node's BMS_SENSORS, in list order.
std::vector<MatterSensor *> board_sensors();

} // namespace bms_sensor
