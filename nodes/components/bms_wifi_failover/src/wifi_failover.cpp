#include "bms_wifi_failover/wifi_failover.h"
#include "bootstrap_config.h"

#include "esp_log.h"
#include "esp_wifi.h"

#include <app/FailSafeContext.h>
#include <app/server/Server.h>
#include <platform/CHIPDeviceLayer.h>
#include <platform/ConnectivityManager.h>
#include <platform/ESP32/NetworkCommissioningDriver.h>
#include <system/SystemLayer.h>

#include <algorithm>
#include <array>
#include <cstring>
#include <string_view>
#include <utility>

namespace {

constexpr char TAG[] = "bms_wifi_failover";
constexpr std::string_view kSsidPrefix = BMS_WIFI_SSID_PREFIX;

namespace wifi_commissioning = chip::DeviceLayer::NetworkCommissioning;

class WifiFailover final : public wifi_commissioning::WiFiDriver::ScanCallback,
                           public wifi_commissioning::WiFiDriver::ConnectCallback {
public:
    void initialize()
    {
        auto &server = chip::Server::GetInstance();
        if (kBootstrapPassword[0] != '\0' && server.GetFabricTable().FabricCount() == 0) {
            server.GetCommissioningWindowManager().CloseCommissioningWindow();
        }
        start();
    }

    void start()
    {
        if (kSsidPrefix.empty()) {
            return;
        }
        const CHIP_ERROR err = chip::DeviceLayer::SystemLayer().StartTimer(
            chip::System::Clock::Seconds16(10),
            [](chip::System::Layer *, void *context) { static_cast<WifiFailover *>(context)->check(); }, this);
        if (err != CHIP_NO_ERROR) {
            ESP_LOGW(TAG, "Wi-Fi failover timer failed: %s", chip::ErrorStr(err));
        }
    }

    bool defer_commissioning(void (*retry)())
    {
        if (busy_) {
            deferred_commissioning_ = retry;
        }
        return busy_;
    }

private:
    using Status = wifi_commissioning::Status;
    using StationMode = chip::DeviceLayer::ConnectivityManager;
    using Ssid = std::array<char, 33>;

    static bool is_bms_network(std::string_view ssid)
    {
        return ssid.size() > kSsidPrefix.size() && ssid.compare(0, kSsidPrefix.size(), kSsidPrefix) == 0;
    }

    static bool can_switch()
    {
        auto &server = chip::Server::GetInstance();
        return (server.GetFabricTable().FabricCount() > 0 || kBootstrapPassword[0] != '\0') &&
            server.GetFailSafeContext().IsFailSafeFullyDisarmed() &&
            !server.GetCommissioningWindowManager().IsCommissioningWindowOpen() &&
            !chip::DeviceLayer::ConnectivityMgr().IsWiFiStationConnected();
    }

    void check()
    {
        start();
        if (busy_) {
            return;
        }
        auto &server = chip::Server::GetInstance();
        if (kBootstrapPassword[0] != '\0' && !bootstrap_window_opened_ &&
            server.GetFabricTable().FabricCount() == 0 &&
            chip::DeviceLayer::ConnectivityMgr().IsWiFiStationConnected() &&
            server.GetFailSafeContext().IsFailSafeFullyDisarmed() &&
            !server.GetCommissioningWindowManager().IsCommissioningWindowOpen()) {
            const CHIP_ERROR err = server.GetCommissioningWindowManager().OpenBasicCommissioningWindow(
                chip::System::Clock::Seconds32(180), chip::CommissioningWindowAdvertisement::kDnssdOnly);
            bootstrap_window_opened_ = err == CHIP_NO_ERROR;
            if (bootstrap_window_opened_) {
                ESP_LOGI(TAG, "Opened IP-only commissioning window");
            }
        }
        if (!can_switch()) {
            disconnected_ = false;
            rejected_count_ = 0;
            return;
        }
        if (!disconnected_) {
            disconnected_ = true;
            return;
        }

        wifi_config_t station{};
        if (!load_shared_profile(station)) {
            return;
        }

        // Pause Matter's reconnect timer and cancel a connection already in progress.
        auto &connectivity = chip::DeviceLayer::ConnectivityMgr();
        if (connectivity.SetWiFiStationMode(StationMode::kWiFiStationMode_ApplicationControlled) != CHIP_NO_ERROR) {
            return;
        }
        busy_ = true;
        const esp_err_t disconnect = esp_wifi_disconnect();
        if (disconnect != ESP_OK && disconnect != ESP_ERR_WIFI_NOT_CONNECT) {
            ESP_LOGW(TAG, "Unable to pause Wi-Fi for failover: %s", esp_err_to_name(disconnect));
            OnFinished(Status::kUnknownError, chip::CharSpan(), nullptr);
            return;
        }
        const CHIP_ERROR err = chip::DeviceLayer::SystemLayer().StartTimer(
            chip::System::Clock::Milliseconds32(250),
            [](chip::System::Layer *, void *context) { static_cast<WifiFailover *>(context)->scan(); }, this);
        if (err != CHIP_NO_ERROR) {
            OnFinished(Status::kUnknownError, chip::CharSpan(), nullptr);
        }
    }

    void scan()
    {
        if (deferred_commissioning_ || !can_switch()) {
            OnFinished(Status::kSuccess, chip::CharSpan(), nullptr);
            return;
        }
        wifi_commissioning::ESPWiFiDriver::GetInstance().ScanNetworks(chip::ByteSpan(), this);
    }

    static std::string_view configured_ssid(const wifi_config_t &station)
    {
        const auto *ssid = reinterpret_cast<const char *>(station.sta.ssid);
        return {ssid, strnlen(ssid, sizeof(station.sta.ssid))};
    }

    static chip::ByteSpan configured_password(const wifi_config_t &station)
    {
        return {station.sta.password, strnlen(
            reinterpret_cast<const char *>(station.sta.password), sizeof(station.sta.password))};
    }

    static bool load_shared_profile(wifi_config_t &station)
    {
        if (esp_wifi_get_config(WIFI_IF_STA, &station) != ESP_OK) {
            return false;
        }
        if (configured_ssid(station).empty() && kBootstrapPassword[0] != '\0' &&
            chip::Server::GetInstance().GetFabricTable().FabricCount() == 0) {
            std::memcpy(station.sta.password, kBootstrapPassword, sizeof(kBootstrapPassword));
            return true;
        }
        if (!is_bms_network(configured_ssid(station))) {
            return false;
        }
        const size_t password_size = configured_password(station).size();
        return password_size >= 8 && password_size < sizeof(station.sta.password);
    }

    Ssid select_network(wifi_commissioning::WiFiScanResponseIterator &networks, std::string_view current) const
    {
        using Security = wifi_commissioning::WiFiSecurity;
        Ssid selected{};
        int strongest = -129;
        wifi_commissioning::WiFiScanResponse entry{};
        while (networks.Next(entry)) {
            const std::string_view ssid(reinterpret_cast<const char *>(entry.ssid), entry.ssidLen);
            const auto rejected_end = rejected_.begin() + rejected_count_;
            const bool rejected = std::any_of(rejected_.begin(), rejected_end, [ssid](const Ssid &candidate) {
                return ssid == candidate.data();
            });
            if (!is_bms_network(ssid) || ssid == current || rejected || entry.rssi <= strongest ||
                (!entry.security.Has(Security::kWpa2Personal) && !entry.security.Has(Security::kWpa3Personal))) {
                continue;
            }
            selected.fill('\0');
            std::copy(ssid.begin(), ssid.end(), selected.begin());
            strongest = entry.rssi;
        }
        return selected;
    }

    void OnFinished(Status status, chip::CharSpan, wifi_commissioning::WiFiScanResponseIterator *networks) override
    {
        auto &connectivity = chip::DeviceLayer::ConnectivityMgr();
        const CHIP_ERROR err = connectivity.SetWiFiStationMode(StationMode::kWiFiStationMode_Enabled);
        wifi_config_t station{};
        if (status != Status::kSuccess) {
            ESP_LOGW(TAG, "Wi-Fi failover scan failed (status %u)", static_cast<unsigned>(status));
        }
        if (err != CHIP_NO_ERROR || status != Status::kSuccess || !networks || deferred_commissioning_ ||
            !can_switch() || !load_shared_profile(station)) {
            finish();
            return;
        }

        const auto current = configured_ssid(station);
        attempted_ = select_network(*networks, current);
        if (attempted_[0] == '\0') {
            rejected_count_ = 0;
            finish();
            return;
        }

        // Use the Matter driver so its configured network and rollback data match the station.
        auto &driver = wifi_commissioning::ESPWiFiDriver::GetInstance();
        uint8_t index = 0;
        chip::MutableCharSpan debug;
        if (!current.empty() &&
            driver.RemoveNetwork(chip::ByteSpan(station.sta.ssid, current.size()), debug, index) != Status::kSuccess) {
            ESP_LOGW(TAG, "Unable to stage Wi-Fi failover for %s", attempted_.data());
            finish();
            return;
        }
        const chip::ByteSpan target(reinterpret_cast<const uint8_t *>(attempted_.data()), std::strlen(attempted_.data()));
        status = driver.AddOrUpdateNetwork(target, configured_password(station), debug, index);
        if (status != Status::kSuccess) {
            OnResult(status, chip::CharSpan(), 0);
            return;
        }
        ESP_LOGI(TAG, "Trying Wi-Fi failover to %s", attempted_.data());
        driver.ConnectNetwork(target, this);
    }

    void OnResult(Status status, chip::CharSpan, int32_t) override
    {
        auto &driver = wifi_commissioning::ESPWiFiDriver::GetInstance();
        if (status == Status::kSuccess && driver.CommitConfiguration() == CHIP_NO_ERROR) {
            ESP_LOGI(TAG, "Wi-Fi failover connected to %s", attempted_.data());
        } else {
            const CHIP_ERROR err = driver.RevertConfiguration();
            ESP_LOGW(TAG, "Wi-Fi failover to %s failed (status %u, restore %s)", attempted_.data(),
                     static_cast<unsigned>(status), chip::ErrorStr(err));
            if (rejected_count_ == rejected_.size()) {
                rejected_count_ = 0;
            }
            rejected_[rejected_count_++] = attempted_;
        }
        finish();
    }

    void finish()
    {
        busy_ = false;
        if (auto retry = std::exchange(deferred_commissioning_, nullptr)) {
            retry();
        }
    }

    bool disconnected_ = false;
    bool bootstrap_window_opened_ = false;
    bool busy_ = false;
    void (*deferred_commissioning_)() = nullptr;
    Ssid attempted_{};
    std::array<Ssid, 8> rejected_{};
    size_t rejected_count_ = 0;
};

WifiFailover s_wifi_failover;

} // namespace

namespace bms_wifi_failover {

bool bootstrap_enabled()
{
    return kBootstrapPassword[0] != '\0';
}

void start()
{
    s_wifi_failover.initialize();
}

bool defer_commissioning(void (*retry)())
{
    return s_wifi_failover.defer_commissioning(retry);
}

} // namespace bms_wifi_failover
