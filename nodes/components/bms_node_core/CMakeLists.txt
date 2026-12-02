idf_component_register(
    SRCS "src/device_info.cpp" "src/commissioning.cpp" "src/wifi_hostname.cpp" "src/chip_temperature.cpp" "src/endpoint_labels.cpp"
    INCLUDE_DIRS "include"
    REQUIRES esp_matter
    PRIV_REQUIRES log esp_event esp_netif esp_wifi esp_driver_tsens
)

include("${CMAKE_CURRENT_LIST_DIR}/../../cmake/read_setup_pin.cmake")
string(REGEX REPLACE "^0+" "" setup_pin_decimal "${MATTER_NODE_SETUP_PIN}")
bms_read_env(MATTER_NODE_REBOOT_ENABLE_KEY)
set(reboot_key_bytes "")
set(reboot_key_length 0)
if(NOT MATTER_NODE_REBOOT_ENABLE_KEY STREQUAL "")
    string(LENGTH "${MATTER_NODE_REBOOT_ENABLE_KEY}" key_length)
    if(NOT key_length EQUAL 32 OR NOT MATTER_NODE_REBOOT_ENABLE_KEY MATCHES "^[0-9A-Fa-f]+$")
        message(FATAL_ERROR "MATTER_NODE_REBOOT_ENABLE_KEY must contain 32 hexadecimal digits.")
    endif()
    set(reboot_key_length 16)
    string(REGEX REPLACE "([0-9a-fA-F][0-9a-fA-F])" "0x\\1, " reboot_key_bytes "${MATTER_NODE_REBOOT_ENABLE_KEY}")
endif()
configure_file(src/local_commissioning.h.in local_commissioning.h @ONLY)
file(CHMOD "${CMAKE_CURRENT_BINARY_DIR}/local_commissioning.h" PERMISSIONS OWNER_READ OWNER_WRITE)
target_include_directories(${COMPONENT_LIB} PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
