#include "bms_node_core/chip_temperature.h"
#include "bms_node_core/commissioning.h"
#include "bms_node_core/device_info.h"
#include "bms_node_core/endpoint_labels.h"
#include "bms_wifi_failover/wifi_failover.h"
#include "oled.h"
#include "rail_motion.h"
#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "esp_check.h"
#include "esp_matter.h"
#include "esp_matter_endpoint.h"
#include "esp_matter_event.h"
#include "esp_wifi.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "nvs_flash.h"

#include <array>
#include <cmath>
#include <cstdio>
#include <clusters/Switch/AttributeIds.h>
#include <clusters/Switch/ClusterId.h>
#include <credentials/examples/DeviceAttestationCredsExample.h>
#include <platform/ConnectivityManager.h>
#include <platform/PlatformManager.h>
#include <setup_payload/OnboardingCodesUtil.h>

using namespace esp_matter;

namespace {
namespace MatterSwitch = chip::app::Clusters::Switch;
constexpr char TAG[] = "xiao_matter";
constexpr uint32_t kOrientation = 0xFFF1FC00;
constexpr unsigned kRailAxis = 1; // BMA400 Y axis.
constexpr uint64_t kRailAxisBits = uint64_t{kRailAxis} << 2;
constexpr uint8_t kSwitchPositionCount = 4;
// Expansion Board v1.1 user button on D1, active low.
constexpr gpio_num_t kUserButtonGpio = GPIO_NUM_1;
constexpr bms_node_core::BoardIdentity kIdentity = {
    .vendor_id = 0xFFF1,
    .product_id = 0x8009,
    .vendor_name = "BMS DOA",
    .product_name = "XIAO ESP32-C6 WiFi",
    .serial_prefix = "BMS-XC6-",
    .hw_version = 1,
    .hw_version_str = "v1.1",
    .software_version_str = MATTER_NODE_VERSION,
    .provide_rotating_id = false,
};
bms_node_core::DeviceInfoProvider identity(kIdentity);
i2c_master_bus_handle_t bus;
i2c_master_dev_handle_t sensor;
Oled oled;
bool oled_ready;
struct RailSample {
    int32_t acceleration[3];
    bool valid;
};
QueueHandle_t sample_queue;
QueueHandle_t transition_queue;
uint16_t rail_switch_endpoint;

constexpr uint8_t switch_position(RailState state)
{
    // Ordered along the rail so that a plot puts stop between the directions.
    switch (state) {
    case RailState::Left: return 0;
    case RailState::Stop: return 1;
    case RailState::Right: return 2;
    case RailState::Unknown: return 3;
    }
    return 3;
}

bool read_register(uint8_t reg, uint8_t *data, size_t size)
{
    return i2c_master_transmit_receive(sensor, &reg, 1, data, size, 50) == ESP_OK;
}

bool write_register(uint8_t reg, uint8_t value)
{
    const uint8_t data[] = {reg, value};
    return i2c_master_transmit(sensor, data, sizeof(data), 50) == ESP_OK;
}


bool connect_sensor()
{
    for (uint8_t address : {0x15, 0x14}) {
        if (i2c_master_probe(bus, address, 50) != ESP_OK) {
            continue;
        }
        i2c_device_config_t config{};
        config.dev_addr_length = I2C_ADDR_BIT_LEN_7;
        config.device_address = address;
        config.scl_speed_hz = 100000;
        if (i2c_master_bus_add_device(bus, &config, &sensor) != ESP_OK) {
            continue;
        }
        uint8_t id;
        if (read_register(0x00, &id, 1) && id == 0x90 && write_register(0x19, 0x02)) {
            vTaskDelay(pdMS_TO_TICKS(20));
            // Normal mode, +/-2 g, high oversampling, 100 Hz.
            if (write_register(0x1A, 0x38)) {
                ESP_LOGI(TAG, "BMA400 detected at I2C address 0x%02x", address);
                vTaskDelay(pdMS_TO_TICKS(25));
                return true;
            }
        }
        i2c_master_bus_rm_device(sensor);
        sensor = nullptr;
    }
    return false;
}

int32_t acceleration_mg(const uint8_t *data)
{
    int raw = data[0] | ((data[1] & 0x0f) << 8);
    return ((raw ^ 0x800) - 0x800) * 1000 / 1024;
}

void sample_rail(void *)
{
    RailMotion estimator{kRailAxis};
    RailSample sample{};
    RailState queued_state = RailState::Unknown;
    TickType_t wake = xTaskGetTickCount();
    int64_t last_probe_ms = -1000;
    while (true) {
        const int64_t now_ms = esp_timer_get_time() / 1000;
        if (bus && !sensor && now_ms - last_probe_ms >= 1000) {
            last_probe_ms = now_ms;
            connect_sensor();
        }
        uint8_t data[6];
        sample.valid = sensor && read_register(0x04, data, sizeof(data));
        if (sample.valid) {
            for (unsigned i = 0; i < 3; ++i) {
                sample.acceleration[i] = acceleration_mg(data + i * 2);
            }
            const int64_t sample_ms = esp_timer_get_time() / 1000;
            const float acceleration_mg[3] = {static_cast<float>(sample.acceleration[0]),
                                              static_cast<float>(sample.acceleration[1]),
                                              static_cast<float>(sample.acceleration[2])};
            estimator.sample(acceleration_mg, sample_ms);
#if BMS_XIAO_TRACE_Y
            std::printf("RAIL,%lld,%ld,%ld,%ld,%.1f,%u\n", static_cast<long long>(sample_ms),
                        static_cast<long>(sample.acceleration[0]), static_cast<long>(sample.acceleration[1]),
                        static_cast<long>(sample.acceleration[2]), estimator.vibration_mg(),
                        static_cast<unsigned>(switch_position(estimator.state)));
#endif
        } else {
            estimator = RailMotion{kRailAxis};
            if (sensor) {
                i2c_master_bus_rm_device(sensor);
                sensor = nullptr;
            }
        }
        if (estimator.state != queued_state) {
            const int64_t transition_ms = estimator.transition_ms ? estimator.transition_ms : now_ms;
            // Bit 2 identifies the rail axis: zero for X, one for Y.
            const uint64_t transition = (static_cast<uint64_t>(transition_ms) << 3) |
                                        kRailAxisBits | static_cast<uint8_t>(estimator.state);
            if (xQueueSend(transition_queue, &transition, 0) == pdPASS) {
                queued_state = estimator.state;
            }
        }
        xQueueOverwrite(sample_queue, &sample);
        if (xTaskDelayUntil(&wake, pdMS_TO_TICKS(10)) == pdFALSE) {
            wake = xTaskGetTickCount();
            vTaskDelay(1);
        }
    }
}

using OrientationValues = std::array<nullable<int32_t>, 5>;

OrientationValues orientation_values(const RailSample &sample)
{
    constexpr double kCentidegrees = 18000.0 / 3.141592653589793;
    OrientationValues values{};
    if (sample.valid) {
        const auto [x, y, z] = sample.acceleration;
        values[0] = nullable<int32_t>(x);
        values[1] = nullable<int32_t>(y);
        values[2] = nullable<int32_t>(z);
        const double norm = std::hypot(x, y, z);
        if (norm >= 800 && norm <= 1200) {
            values[3] = nullable<int32_t>(std::lround(std::atan2(-x, std::hypot(y, z)) * kCentidegrees));
            if (std::hypot(y, z) >= 20) {
                values[4] = nullable<int32_t>(std::lround(std::atan2(y, z) * kCentidegrees));
            }
        }
    }
    return values;
}

bool draw_telemetry(uint64_t transition, const OrientationValues &values)
{
    constexpr const char *directions[] = {"UNKNOWN", "STOP", "LEFT", "RIGHT"};
    const unsigned state = transition & 3;
    const char rail_axis = (transition & 4) ? 'Y' : 'X';
    const char *sign = state == 2 ? "-" : state == 3 ? "+" : "";
    char line[22];
    std::snprintf(line, sizeof(line), "%s%c %s", sign, rail_axis, directions[state]);
    oled.clear();
    oled.text(0, 0, line, 2);

    const uint64_t transition_ms = transition >> 3;
    if (transition_ms == 0) {
        oled.text(0, 16, "AT --");
    } else {
        std::snprintf(line, sizeof(line), "AT %.3f S", transition_ms / 1000.0);
        oled.text(0, 16, line);
    }

    oled.text(0, 26, "X/Y/Z MG");
    for (unsigned axis = 0; axis < 3; ++axis) {
        auto value = values[axis];
        if (value.is_null()) {
            oled.text(axis * 42, 35, "--");
        } else {
            std::snprintf(line, sizeof(line), "%+ld", static_cast<long>(value.value()));
            oled.text(axis * 42, 35, line);
        }
    }
    for (unsigned angle = 0; angle < 2; ++angle) {
        auto value = values[3 + angle];
        const char *label = angle == 0 ? "PITCH" : "ROLL";
        if (value.is_null()) {
            std::snprintf(line, sizeof(line), "%s --", label);
        } else {
            std::snprintf(line, sizeof(line), "%s %+.2f DEG", label, value.value() / 100.0);
        }
        oled.text(0, 45 + 10 * angle, line);
    }
    return oled.show();
}

void telemetry(void *)
{
    constexpr TickType_t motion_period = pdMS_TO_TICKS(1000);
    constexpr TickType_t oled_retry_period = pdMS_TO_TICKS(2000);
    constexpr TickType_t chip_temperature_period = pdMS_TO_TICKS(10000);
    // Battery saving: the display sleeps unless a rail change or the D1 button keeps it on.
    constexpr TickType_t oled_rail_on_time = pdMS_TO_TICKS(30000);
    constexpr TickType_t oled_button_on_time = pdMS_TO_TICKS(120000);
    TickType_t last_motion = xTaskGetTickCount() - motion_period;
    TickType_t oled_on_since = xTaskGetTickCount();
    TickType_t oled_on_time = oled_button_on_time;
    bool oled_awake = true;
    bool button_was_pressed = false;
    TickType_t last_chip_temperature = xTaskGetTickCount() - chip_temperature_period;
    TickType_t last_oled_failure = 0;
    bool oled_retry_pending = false;
    uint64_t previous_transition = kRailAxisBits;
    RailSample sample{};
    OrientationValues values{};
    while (true) {
        const TickType_t now = xTaskGetTickCount();
        xQueuePeek(sample_queue, &sample, 0);
        bool redraw = false;
        bool rail_changed = false;
        uint64_t transition;
        while (xQueuePeek(transition_queue, &transition, 0) == pdPASS) {
            const auto position = switch_position(static_cast<RailState>(transition & 3));
            auto position_value = esp_matter_uint8(position);
            auto transition_value = esp_matter_uint64(transition);
            if (attribute::update(rail_switch_endpoint, MatterSwitch::Id,
                                  MatterSwitch::Attributes::CurrentPosition::Id, &position_value) != ESP_OK ||
                attribute::update(0, kOrientation, 5, &transition_value) != ESP_OK) {
                break;
            }
            {
                esp_matter::lock::ScopedChipStackLock lock(portMAX_DELAY);
                cluster::switch_cluster::event::send_switch_latched(rail_switch_endpoint, position);
            }
            xQueueReceive(transition_queue, &transition, 0);
            previous_transition = transition;
            redraw = true;
            rail_changed = true;
        }
        if (now - last_motion >= motion_period) {
            last_motion = now;
            const auto next = orientation_values(sample);
            for (unsigned id = 0; id < next.size(); ++id) {
                auto value = esp_matter_nullable_int32(next[id]);
                if (attribute::update(0, kOrientation, id, &value) == ESP_OK) {
                    values[id] = next[id];
                }
            }
            redraw = true;
        }
        if (now - last_chip_temperature >= chip_temperature_period) {
            last_chip_temperature = now;
            const esp_err_t err = bms_node_core::chip_temperature_report();
            if (err != ESP_OK) {
                ESP_LOGW(TAG, "Chip temperature update failed: %s", esp_err_to_name(err));
            }
        }
        if (oled_retry_pending && now - last_oled_failure >= oled_retry_period) {
            oled_ready = oled.reinitialize();
            oled_retry_pending = !oled_ready;
            last_oled_failure = xTaskGetTickCount();
            if (oled_ready) {
                redraw = true;
                oled_awake = true;
                ESP_LOGI(TAG, "SSD1306 recovered");
            }
        }
        // Sampled every loop (25 ms), which also debounces the contact.
        const bool button_pressed = gpio_get_level(kUserButtonGpio) == 0;
        const bool button_clicked = button_pressed && !button_was_pressed;
        button_was_pressed = button_pressed;
        if (rail_changed || button_clicked) {
            const TickType_t on_time = button_clicked ? oled_button_on_time : oled_rail_on_time;
            // Keep the longer of the running and the new keep-on window.
            const TickType_t remaining = oled_awake && now - oled_on_since < oled_on_time
                ? oled_on_time - (now - oled_on_since) : 0;
            if (on_time >= remaining) {
                oled_on_since = now;
                oled_on_time = on_time;
            }
            if (oled_ready && !oled_awake) {
                oled_awake = oled.set_power(true);
                redraw = true;
            }
        }
        if (oled_ready && oled_awake && now - oled_on_since >= oled_on_time && oled.set_power(false)) {
            oled_awake = false;
        }
        if (oled_ready && oled_awake && redraw &&
            !draw_telemetry(previous_transition, values)) {
            oled_ready = false;
            oled_retry_pending = true;
            last_oled_failure = xTaskGetTickCount();
            ESP_LOGW(TAG, "SSD1306 update failed; will retry");
        }
        vTaskDelay(pdMS_TO_TICKS(25));
    }
}

esp_err_t attribute_callback(attribute::callback_type_t, uint16_t, uint32_t,
                             uint32_t, esp_matter_attr_val_t *, void *)
{
    return ESP_OK;
}

void event_callback(const chip::DeviceLayer::ChipDeviceEvent *event, intptr_t)
{
    if (event->Type == chip::DeviceLayer::DeviceEventType::kWiFiConnectivityChange) {
        const bool connected = event->WiFiConnectivityChange.Result == chip::DeviceLayer::kConnectivity_Established;
        gpio_set_level(GPIO_NUM_15, !connected);
        ESP_LOGI(TAG, "Wi-Fi %s", connected ? "connected" : "disconnected");
    }
}

void wifi_disconnect(void *, esp_event_base_t, int32_t, void *data)
{
    const auto *event = static_cast<const wifi_event_sta_disconnected_t *>(data);
    ESP_LOGW(TAG, "Wi-Fi disconnect reason %u", static_cast<unsigned>(event->reason));
}
}

extern "C" void app_main()
{
    ESP_ERROR_CHECK(nvs_flash_init());
    // Enable the RF switch and select the on-board antenna.
    ESP_ERROR_CHECK(gpio_set_level(GPIO_NUM_14, 0));
    ESP_ERROR_CHECK(gpio_set_direction(GPIO_NUM_14, GPIO_MODE_OUTPUT));
    ESP_ERROR_CHECK(gpio_set_level(GPIO_NUM_3, 0));
    ESP_ERROR_CHECK(gpio_set_direction(GPIO_NUM_3, GPIO_MODE_OUTPUT));
    ESP_ERROR_CHECK(gpio_set_level(GPIO_NUM_15, 1));
    ESP_ERROR_CHECK(gpio_set_direction(GPIO_NUM_15, GPIO_MODE_OUTPUT));
    gpio_config_t button{};
    button.pin_bit_mask = 1ULL << kUserButtonGpio;
    button.mode = GPIO_MODE_INPUT;
    button.pull_up_en = GPIO_PULLUP_ENABLE;
    ESP_ERROR_CHECK(gpio_config(&button));

    i2c_master_bus_config_t i2c{};
    i2c.i2c_port = I2C_NUM_0;
    i2c.sda_io_num = GPIO_NUM_22;
    i2c.scl_io_num = GPIO_NUM_23;
    i2c.clk_source = I2C_CLK_SRC_DEFAULT;
    i2c.glitch_ignore_cnt = 7;
    i2c.flags.enable_internal_pullup = true;
    ESP_ERROR_CHECK(i2c_new_master_bus(&i2c, &bus));
    oled_ready = oled.init(bus);
    ESP_LOGI(TAG, "SSD1306 OLED: %s", oled_ready ? "ready" : "unavailable");

    ESP_ERROR_CHECK(bms_node_core::chip_temperature_init());
    ESP_ERROR_CHECK(bms_node_core::install_device_identity(identity));
    bms_node_core::install_commissioning_provider();
    ESP_ERROR_CHECK(bms_node_core::configure_wifi_hostname_from_serial(identity));

    // Apply station-only mode before Matter starts Wi-Fi with the saved configuration.
    wifi_init_config_t wifi_config = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&wifi_config));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));

    chip::Credentials::SetDeviceAttestationCredentialsProvider(chip::Credentials::Examples::GetExampleDACProvider());
    node::config_t config;
    auto *node_handle = node::create(&config, attribute_callback, nullptr);
    ESP_ERROR_CHECK(node_handle ? ESP_OK : ESP_ERR_NO_MEM);
    ESP_ERROR_CHECK(bms_node_core::ensure_serial_number_attribute());
    auto *orientation = cluster::create(endpoint::get(node_handle, 0), kOrientation, CLUSTER_FLAG_SERVER);
    ESP_ERROR_CHECK(orientation ? ESP_OK : ESP_ERR_NO_MEM);
    cluster::global::attribute::create_feature_map(orientation, 0);
    cluster::global::attribute::create_cluster_revision(orientation, 1);
    for (uint32_t id = 0; id < 5; ++id) {
        ESP_ERROR_CHECK(attribute::create(orientation, id, ATTRIBUTE_FLAG_NULLABLE,
            esp_matter_nullable_int32(nullable<int32_t>())) ? ESP_OK : ESP_ERR_NO_MEM);
    }
    ESP_ERROR_CHECK(attribute::create(orientation, 5, 0, esp_matter_uint64(kRailAxisBits)) ? ESP_OK : ESP_ERR_NO_MEM);

    endpoint::generic_switch::config_t switch_config;
    switch_config.switch_cluster.number_of_positions = kSwitchPositionCount;
    switch_config.switch_cluster.current_position = switch_position(RailState::Unknown);
    switch_config.switch_cluster.feature_flags = cluster::switch_cluster::feature::latching_switch::get_id();
    auto *rail_switch = endpoint::generic_switch::create(node_handle, &switch_config, ENDPOINT_FLAG_NONE, nullptr);
    ESP_ERROR_CHECK(rail_switch ? ESP_OK : ESP_ERR_NO_MEM);
    rail_switch_endpoint = endpoint::get_id(rail_switch);
    // Created after the rail switch so its endpoint ID stays unchanged.
    ESP_ERROR_CHECK(bms_node_core::chip_temperature_create_endpoint(node_handle));

    // Fixed Labels name the sensor chip behind each measurement endpoint.
    static bms_node_core::EndpointLabel endpoint_labels[] = {
        {rail_switch_endpoint, "Label", "BMA400"},
        {bms_node_core::chip_temperature_endpoint_id(), "Label", "ESP32-C6"},
    };
    ESP_ERROR_CHECK(bms_node_core::install_endpoint_labels(endpoint_labels, std::size(endpoint_labels)));
    ESP_ERROR_CHECK(bms_node_core::create_endpoint_label_clusters(node_handle));

    ESP_ERROR_CHECK(esp_matter::start(event_callback));
    // Modem sleep between DTIM beacons; outgoing reports still leave immediately.
    ESP_ERROR_CHECK_WITHOUT_ABORT(esp_wifi_set_ps(WIFI_PS_MIN_MODEM));
    wifi_ps_type_t ps_mode = WIFI_PS_NONE;
    if (esp_wifi_get_ps(&ps_mode) == ESP_OK) {
        ESP_LOGI(TAG, "Wi-Fi power save mode: %d", static_cast<int>(ps_mode));
    }
    ESP_ERROR_CHECK_WITHOUT_ABORT(esp_event_handler_register(
        WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, wifi_disconnect, nullptr));
    ESP_ERROR_CHECK(chip::DeviceLayer::PlatformMgr().ScheduleWork(
        [](intptr_t) { bms_wifi_failover::start(); }, 0) == CHIP_NO_ERROR ? ESP_OK : ESP_FAIL);
    if (!bms_wifi_failover::bootstrap_enabled()) {
        PrintOnboardingCodes(chip::RendezvousInformationFlags(chip::RendezvousInformationFlag::kBLE));
    }
    sample_queue = xQueueCreate(1, sizeof(RailSample));
    transition_queue = xQueueCreate(16, sizeof(uint64_t));
    ESP_ERROR_CHECK(sample_queue && transition_queue ? ESP_OK : ESP_ERR_NO_MEM);
    ESP_ERROR_CHECK(xTaskCreate(sample_rail, "rail_sample", 3072, nullptr, 6, nullptr) == pdPASS
                    ? ESP_OK : ESP_ERR_NO_MEM);
    ESP_ERROR_CHECK(xTaskCreate(telemetry, "telemetry", 4096, nullptr, 5, nullptr) == pdPASS
                    ? ESP_OK : ESP_ERR_NO_MEM);
}
