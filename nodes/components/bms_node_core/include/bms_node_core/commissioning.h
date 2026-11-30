#pragma once

#include <lib/support/Span.h>

namespace bms_node_core {

void install_commissioning_provider();
chip::ByteSpan air_reboot_key();

} // namespace bms_node_core
