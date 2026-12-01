idf_component_register(
    SRCS "main.cpp"
    INCLUDE_DIRS "."
    REQUIRES esp_matter nvs_flash esp_driver_i2c esp_wifi bms_node_core bms_wifi_failover
)
target_compile_definitions(${COMPONENT_LIB} PRIVATE MATTER_NODE_VERSION="${PROJECT_VER}")
option(BMS_XIAO_TRACE_Y "Print raw Y-axis samples over USB for rail tuning" OFF)
target_compile_definitions(${COMPONENT_LIB} PRIVATE BMS_XIAO_TRACE_Y=$<BOOL:${BMS_XIAO_TRACE_Y}>)
