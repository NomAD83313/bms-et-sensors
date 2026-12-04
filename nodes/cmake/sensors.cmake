# Called from a node's main/CMakeLists.txt. Generates the registry for the
# sensors listed in BMS_SENSORS by the project CMakeLists.txt.
function(bms_generate_sensor_registry out_file)
    idf_build_get_property(sensors BMS_SENSORS)
    set(declarations "")
    set(entries "")
    foreach(sensor IN LISTS sensors)
        string(APPEND declarations "MatterSensor &${sensor}_sensor();\n")
        string(APPEND entries "        &${sensor}_sensor(),\n")
    endforeach()
    file(CONFIGURE OUTPUT "${out_file}" CONTENT
"// Generated from BMS_SENSORS. Do not edit.
#include \"bms_sensor/matter_sensor.h\"

namespace bms_sensor {

${declarations}
std::vector<MatterSensor *> board_sensors()
{
    return {
${entries}    };
}

} // namespace bms_sensor
" @ONLY)
endfunction()
