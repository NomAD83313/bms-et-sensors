idf_component_register(
    SRCS "main.cpp"
    INCLUDE_DIRS "."
    REQUIRES esp_matter nvs_flash esp_adc esp_driver_gpio esp_driver_i2c esp_driver_tsens
             esp_driver_usb_serial_jtag esp_event esp_netif esp_pm esp_wifi bms_node_core bms_wifi_failover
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
