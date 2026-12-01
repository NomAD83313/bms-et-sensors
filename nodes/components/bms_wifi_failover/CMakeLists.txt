idf_component_register(
    SRCS "src/wifi_failover.cpp"
    INCLUDE_DIRS "include"
    PRIV_REQUIRES chip esp_wifi log
)

include("${CMAKE_CURRENT_LIST_DIR}/../../cmake/read_env.cmake")
bms_read_env(MATTER_WIFI_SSID_PREFIX)
if(MATTER_WIFI_SSID_PREFIX STREQUAL "")
    set(MATTER_WIFI_SSID_PREFIX "BMSensors-")
endif()
string(LENGTH "${MATTER_WIFI_SSID_PREFIX}" prefix_length)
if(prefix_length GREATER 31 OR NOT MATTER_WIFI_SSID_PREFIX MATCHES "^[A-Za-z0-9_-]*$")
    message(FATAL_ERROR "MATTER_WIFI_SSID_PREFIX must contain only ASCII letters, digits, '-' and '_' (up to 31 bytes).")
endif()
target_compile_definitions(${COMPONENT_LIB} PRIVATE BMS_WIFI_SSID_PREFIX="${MATTER_WIFI_SSID_PREFIX}")

bms_read_env(MATTER_WIFI_BOOTSTRAP)
set(bootstrap_password "")
if(MATTER_WIFI_BOOTSTRAP STREQUAL "" OR MATTER_WIFI_BOOTSTRAP STREQUAL "true")
    bms_read_env(AP_PASSWORD)
    string(LENGTH "${AP_PASSWORD}" password_length)
    if(prefix_length EQUAL 0 OR password_length LESS 8 OR password_length GREATER 63 OR
       NOT AP_PASSWORD MATCHES "^[ -~]+$")
        message(FATAL_ERROR "Wi-Fi bootstrap needs a prefix and an 8–63 byte ASCII AP_PASSWORD.")
    endif()
    string(REPLACE "\\" "\\\\" bootstrap_password "${AP_PASSWORD}")
    string(REPLACE "\"" "\\\"" bootstrap_password "${bootstrap_password}")
endif()
configure_file(src/bootstrap_config.h.in bootstrap_config.h @ONLY)
file(CHMOD "${CMAKE_CURRENT_BINARY_DIR}/bootstrap_config.h" PERMISSIONS OWNER_READ OWNER_WRITE)
target_include_directories(${COMPONENT_LIB} PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
