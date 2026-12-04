cmake_minimum_required(VERSION 3.22)

include($ENV{IDF_PATH}/tools/cmake/project.cmake)
set(EXTRA_COMPONENT_DIRS "${CMAKE_CURRENT_LIST_DIR}/../../components")
if(NOT DEFINED ENV{ESP_MATTER_PATH})
    message(FATAL_ERROR "ESP_MATTER_PATH must point to local esp-matter release-v1.5")
endif()
set(ESP_MATTER_PATH $ENV{ESP_MATTER_PATH})
string(FIND "${ESP_MATTER_PATH}" "release-v1.5" ESP_MATTER_RELEASE_V1_5_POS)
if(ESP_MATTER_RELEASE_V1_5_POS EQUAL -1)
    message(FATAL_ERROR "ESP_MATTER_PATH must point to local esp-matter release-v1.5: ${ESP_MATTER_PATH}")
endif()
set(MATTER_SDK_PATH "${ESP_MATTER_PATH}/connectedhomeip/connectedhomeip")
if(NOT DEFINED ENV{ESP_MATTER_DEVICE_PATH})
    set(ENV{ESP_MATTER_DEVICE_PATH} "${ESP_MATTER_PATH}/device_hal/device/esp32s3_devkit_c")
endif()
list(APPEND EXTRA_COMPONENT_DIRS
    "${ESP_MATTER_PATH}/examples/common"
    "${MATTER_SDK_PATH}/config/esp32/components"
    "${ESP_MATTER_PATH}/components"
    "${ESP_MATTER_PATH}/device_hal/button_driver/button"
    "${ESP_MATTER_PATH}/device_hal/button_driver/iot_button"
)
idf_build_set_property(MINIMAL_BUILD ON)

include("${CMAKE_CURRENT_LIST_DIR}/../../cmake/firmware_version.cmake")

set(MATTER_NODE_DISCRIMINATOR 0xF00)
include("${CMAKE_CURRENT_LIST_DIR}/../../cmake/read_wifi_discriminator.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/../../cmake/read_setup_pin.cmake")
# Sensors attached to this node: each name selects components/bms_sensor_<name>.
set(BMS_SENSORS bme280)
idf_build_set_property(BMS_SENSORS "${BMS_SENSORS}")
project(lilygo_tenergy_s3_matter_wifi_node)
include("${CMAKE_SOURCE_DIR}/../../cmake/patch_esp_matter_nullable.cmake")

if(DEFINED ENV{ESP_MATTER_PATH})
    idf_build_set_property(CXX_COMPILE_OPTIONS "-std=gnu++17;-Os;-DCHIP_HAVE_CONFIG_H;-Wno-overloaded-virtual" APPEND)
    idf_build_set_property(C_COMPILE_OPTIONS "-Os" APPEND)
    idf_build_set_property(COMPILE_OPTIONS "-Wno-format-nonliteral;-Wno-format-security" APPEND)
endif()

if(DEFINED BMS_RGB_LED_GPIO)
    idf_build_set_property(COMPILE_DEFINITIONS "BMS_RGB_LED_GPIO=${BMS_RGB_LED_GPIO}" APPEND)
endif()

if(EXISTS "${CMAKE_SOURCE_DIR}/.venv/bin/python")
    set(ONBOARDING_CARD_PYTHON "${CMAKE_SOURCE_DIR}/.venv/bin/python")
else()
    find_package(Python3 REQUIRED COMPONENTS Interpreter)
    set(ONBOARDING_CARD_PYTHON "${Python3_EXECUTABLE}")
endif()

set(ONBOARDING_CARD_OUTPUT "${CMAKE_BINARY_DIR}/onboarding/matter-node-card.png")
set(ONBOARDING_CARD_VISIBLE_OUTPUT "${CMAKE_SOURCE_DIR}/matter-node-card.png")
set(ONBOARDING_PIN_FILE "${CMAKE_BINARY_DIR}/onboarding-pin")
file(CONFIGURE OUTPUT "${ONBOARDING_PIN_FILE}" CONTENT "@MATTER_NODE_SETUP_PIN@\n" @ONLY)
file(CHMOD "${ONBOARDING_PIN_FILE}" PERMISSIONS OWNER_READ OWNER_WRITE)
add_custom_target(onboarding_card ALL
    COMMAND "${ONBOARDING_CARD_PYTHON}"
            "${CMAKE_SOURCE_DIR}/tools/generate_onboarding_card.py"
            --output-png "${ONBOARDING_CARD_OUTPUT}"
            --passcode-file "${ONBOARDING_PIN_FILE}"
            --discriminator "${MATTER_NODE_DISCRIMINATOR}"
            --vendor-id "0xFFF1"
            --product-id "0x8008"
            --serial "BMS-TES3-<MAC6>"
            --firmware "${MATTER_NODE_GIT_COMMIT}"
            --product "LILYGO T-Energy-S3"
            --endpoints "1 Temp, 2 Humidity, 3 Pressure, 4 Contact, 5 Battery, 6 Chip temp"
            --led-patterns "charger LED is hardware-only|external WS2812 optional via BMS_RGB_LED_GPIO|battery status exposed via Matter"
    COMMAND "${CMAKE_COMMAND}" -E copy_if_different
            "${ONBOARDING_CARD_OUTPUT}"
            "${ONBOARDING_CARD_VISIBLE_OUTPUT}"
    DEPENDS "${CMAKE_SOURCE_DIR}/tools/generate_onboarding_card.py"
    COMMENT "Generating printable Matter onboarding card"
    VERBATIM
)
