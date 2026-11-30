#include "bms_node_core/commissioning.h"
#include "local_commissioning.h"

#include "esp_matter_providers.h"
#include "sdkconfig.h"

#include <crypto/CHIPCryptoPAL.h>
#include <lib/support/CodeUtils.h>
#include <platform/CommissionableDataProvider.h>

#if !CONFIG_CUSTOM_COMMISSIONABLE_DATA_PROVIDER || CONFIG_ENABLE_TEST_SETUP_PARAMS
#error "In idf.py menuconfig, select the Custom Commissionable Data Provider and disable Test Setup Parameters."
#endif

namespace bms_node_core {
namespace {

class CommissioningProvider final : public chip::DeviceLayer::CommissionableDataProvider {
public:
    CHIP_ERROR GetSetupDiscriminator(uint16_t &value) override
    {
        value = local_config::discriminator;
        return CHIP_NO_ERROR;
    }

    CHIP_ERROR GetSetupPasscode(uint32_t &value) override
    {
        value = local_config::setup_pin;
        return CHIP_NO_ERROR;
    }

    CHIP_ERROR SetSetupDiscriminator(uint16_t) override { return CHIP_ERROR_NOT_IMPLEMENTED; }
    CHIP_ERROR SetSetupPasscode(uint32_t) override { return CHIP_ERROR_NOT_IMPLEMENTED; }

    CHIP_ERROR GetSpake2pIterationCount(uint32_t &value) override
    {
        value = chip::Crypto::kSpake2p_Min_PBKDF_Iterations;
        return CHIP_NO_ERROR;
    }

    CHIP_ERROR GetSpake2pSalt(chip::MutableByteSpan &salt) override
    {
        ReturnErrorOnFailure(init_verifier());
        return chip::CopySpanToMutableSpan(chip::ByteSpan(salt_), salt);
    }

    CHIP_ERROR GetSpake2pVerifier(chip::MutableByteSpan &verifier, size_t &length) override
    {
        length = chip::Crypto::kSpake2p_VerifierSerialized_Length;
        VerifyOrReturnError(verifier.size() >= length, CHIP_ERROR_BUFFER_TOO_SMALL);
        ReturnErrorOnFailure(init_verifier());
        return verifier_.Serialize(verifier);
    }

private:
    CHIP_ERROR init_verifier()
    {
        if (!ready_) {
            ReturnErrorOnFailure(chip::Crypto::DRBG_get_bytes(salt_, sizeof(salt_)));
            ReturnErrorOnFailure(verifier_.Generate(chip::Crypto::kSpake2p_Min_PBKDF_Iterations,
                                                    chip::ByteSpan(salt_), local_config::setup_pin));
            ready_ = true;
        }
        return CHIP_NO_ERROR;
    }

    bool ready_ = false;
    uint8_t salt_[chip::Crypto::kSpake2p_Min_PBKDF_Salt_Length] = {};
    chip::Crypto::Spake2pVerifier verifier_;
};

CommissioningProvider commissioning_provider;

} // namespace

void install_commissioning_provider()
{
    esp_matter::set_custom_commissionable_data_provider(&commissioning_provider);
}

chip::ByteSpan air_reboot_key()
{
    return chip::ByteSpan(local_config::reboot_key);
}

} // namespace bms_node_core
