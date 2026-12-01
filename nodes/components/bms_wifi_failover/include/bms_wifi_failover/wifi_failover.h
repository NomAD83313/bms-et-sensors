#pragma once

namespace bms_wifi_failover {

bool bootstrap_enabled();

// Call on the Matter stack after esp_matter::start().
void start();

// Call on the Matter stack before opening a local commissioning window.
// Returns true if the component will call retry after its current operation.
bool defer_commissioning(void (*retry)());

} // namespace bms_wifi_failover
