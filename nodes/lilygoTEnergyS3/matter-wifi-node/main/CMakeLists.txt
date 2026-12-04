include("${CMAKE_CURRENT_LIST_DIR}/../../../cmake/sensors.cmake")
idf_build_get_property(bms_sensors BMS_SENSORS)
set(sensor_registry "${CMAKE_CURRENT_BINARY_DIR}/sensor_registry.cpp")
set(sensor_components bms_sensor_core)
foreach(sensor IN LISTS bms_sensors)
    list(APPEND sensor_components bms_sensor_${sensor})
endforeach()
# The registry is written only at configure time, not during requirement scanning.
if(NOT CMAKE_BUILD_EARLY_EXPANSION)
    bms_generate_sensor_registry("${sensor_registry}")
endif()

idf_component_register(
    SRCS "main.cpp" "${sensor_registry}"
    INCLUDE_DIRS "."
    REQUIRES esp_matter nvs_flash esp_adc esp_driver_gpio esp_driver_i2c esp_driver_tsens
             esp_driver_usb_serial_jtag esp_event esp_netif esp_pm esp_wifi bms_node_core bms_wifi_failover
             ${sensor_components}
)

# PROJECT_VER comes from nodes/cmake/firmware_version.cmake.
target_compile_definitions(${COMPONENT_LIB} PRIVATE MATTER_NODE_GIT_COMMIT="${PROJECT_VER}")

if(BMS_BATTERY_DISCHARGE_TEST)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE BMS_BATTERY_DISCHARGE_TEST=1)
endif()

if(BMS_BATTERY_DISCHARGE_CPU_LOAD)
    if(NOT BMS_BATTERY_DISCHARGE_TEST)
        message(FATAL_ERROR "BMS_BATTERY_DISCHARGE_CPU_LOAD requires BMS_BATTERY_DISCHARGE_TEST")
    endif()
    target_compile_definitions(${COMPONENT_LIB} PRIVATE BMS_BATTERY_DISCHARGE_CPU_LOAD=1)
endif()
