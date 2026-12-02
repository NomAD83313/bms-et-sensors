idf_component_register(
    SRCS "main.cpp"
    INCLUDE_DIRS "."
    REQUIRES esp_matter nvs_flash esp_driver_gpio esp_driver_tsens bms_node_core
)

# PROJECT_VER comes from nodes/cmake/firmware_version.cmake.
target_compile_definitions(${COMPONENT_LIB} PRIVATE MATTER_NODE_GIT_COMMIT="${PROJECT_VER}")
