#include "bms_node_core/endpoint_labels.h"

#include "esp_log.h"
#include "sdkconfig.h"
#include "esp_matter_cluster.h"
#include "esp_matter_providers.h"

#include <clusters/FixedLabel/ClusterId.h>
#include <lib/support/CHIPMem.h>
#include <platform/DeviceInfoProvider.h>

namespace bms_node_core {

namespace {
constexpr const char *kTag = "bms_node_core/labels";

using chip::DeviceLayer::DeviceInfoProvider;

// Serves only Fixed Label lists; user labels, locales and calendar types stay
// unsupported, which the cluster servers treat like an absent provider.
class LabelProvider : public DeviceInfoProvider {
public:
    void set_labels(const EndpointLabel *labels, size_t count) {
        labels_ = labels;
        count_ = count;
    }

    FixedLabelIterator *IterateFixedLabel(chip::EndpointId endpoint) override {
        return chip::Platform::New<FixedLabelIteratorImpl>(endpoint, labels_, count_);
    }
    UserLabelIterator *IterateUserLabel(chip::EndpointId) override { return nullptr; }
    SupportedLocalesIterator *IterateSupportedLocales() override { return nullptr; }
    SupportedCalendarTypesIterator *IterateSupportedCalendarTypes() override { return nullptr; }

protected:
    CHIP_ERROR SetUserLabelLength(chip::EndpointId, size_t) override { return CHIP_ERROR_NOT_IMPLEMENTED; }
    CHIP_ERROR GetUserLabelLength(chip::EndpointId, size_t &val) override {
        val = 0;
        return CHIP_NO_ERROR;
    }
    CHIP_ERROR SetUserLabelAt(chip::EndpointId, size_t, const UserLabelType &) override {
        return CHIP_ERROR_NOT_IMPLEMENTED;
    }
    CHIP_ERROR DeleteUserLabelAt(chip::EndpointId, size_t) override { return CHIP_ERROR_NOT_IMPLEMENTED; }

private:
    class FixedLabelIteratorImpl : public FixedLabelIterator {
    public:
        FixedLabelIteratorImpl(chip::EndpointId endpoint, const EndpointLabel *labels, size_t count)
            : endpoint_(endpoint), labels_(labels), count_(count) {}

        size_t Count() override {
            size_t matches = 0;
            for (size_t i = 0; i < count_; ++i) {
                if (labels_[i].endpoint_id == endpoint_) {
                    ++matches;
                }
            }
            return matches;
        }

        bool Next(FixedLabelType &output) override {
            while (index_ < count_) {
                const EndpointLabel &entry = labels_[index_++];
                if (entry.endpoint_id == endpoint_) {
                    output.label = chip::CharSpan::fromCharString(entry.label);
                    output.value = chip::CharSpan::fromCharString(entry.value);
                    return true;
                }
            }
            return false;
        }

        void Release() override { chip::Platform::Delete(this); }

    private:
        chip::EndpointId endpoint_;
        const EndpointLabel *labels_;
        size_t count_;
        size_t index_ = 0;
    };

    const EndpointLabel *labels_ = nullptr;
    size_t count_ = 0;
};

LabelProvider s_label_provider;
const EndpointLabel *s_labels = nullptr;
size_t s_label_count = 0;
}  // namespace

esp_err_t install_endpoint_labels(const EndpointLabel *labels, size_t count) {
    if (!labels || count == 0) {
        return ESP_ERR_INVALID_ARG;
    }
#if CONFIG_CUSTOM_DEVICE_INFO_PROVIDER
    s_labels = labels;
    s_label_count = count;
    s_label_provider.set_labels(labels, count);
    esp_matter::set_custom_device_info_provider(&s_label_provider);
    return ESP_OK;
#else
    ESP_LOGE(kTag, "Endpoint labels need CONFIG_CUSTOM_DEVICE_INFO_PROVIDER=y");
    return ESP_ERR_NOT_SUPPORTED;
#endif
}

esp_err_t create_endpoint_label_clusters(esp_matter::node_t *node) {
    if (!node || !s_labels) {
        return ESP_ERR_INVALID_STATE;
    }
    for (size_t i = 0; i < s_label_count; ++i) {
        const uint16_t endpoint_id = s_labels[i].endpoint_id;
        esp_matter::endpoint_t *endpoint = esp_matter::endpoint::get(node, endpoint_id);
        if (!endpoint) {
            ESP_LOGE(kTag, "Labelled endpoint %u does not exist", endpoint_id);
            return ESP_ERR_NOT_FOUND;
        }
        if (esp_matter::cluster::get(endpoint, chip::app::Clusters::FixedLabel::Id)) {
            continue;
        }
        esp_matter::cluster::fixed_label::config_t config;
        if (!esp_matter::cluster::fixed_label::create(endpoint, &config, esp_matter::CLUSTER_FLAG_SERVER)) {
            ESP_LOGE(kTag, "Failed to add Fixed Label cluster to endpoint %u", endpoint_id);
            return ESP_FAIL;
        }
        ESP_LOGI(kTag, "Endpoint %u: %s=%s", endpoint_id, s_labels[i].label, s_labels[i].value);
    }
    return ESP_OK;
}

}  // namespace bms_node_core
