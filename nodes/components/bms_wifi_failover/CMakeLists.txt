idf_component_register(
    SRCS "src/wifi_failover.cpp"
    INCLUDE_DIRS "include"
    PRIV_REQUIRES chip esp_wifi log
)

include("${CMAKE_CURRENT_LIST_DIR}/../../cmake/read_env.cmake")
bms_read_env(MATTER_WIFI_SSID_PREFIX)
string(LENGTH "${MATTER_WIFI_SSID_PREFIX}" prefix_length)
if(prefix_length GREATER 31 OR NOT MATTER_WIFI_SSID_PREFIX MATCHES "^[A-Za-z0-9_-]*$")
    message(FATAL_ERROR "MATTER_WIFI_SSID_PREFIX must contain only ASCII letters, digits, '-' and '_' (up to 31 bytes).")
endif()
target_compile_definitions(${COMPONENT_LIB} PRIVATE BMS_WIFI_SSID_PREFIX="${MATTER_WIFI_SSID_PREFIX}")
