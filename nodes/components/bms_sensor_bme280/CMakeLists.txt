idf_component_register(
    SRCS "src/bms_bme280.cpp" "idf/bme280_matter.cpp"
    INCLUDE_DIRS "src"
    REQUIRES bms_sensor_core
    PRIV_REQUIRES esp_matter
)
