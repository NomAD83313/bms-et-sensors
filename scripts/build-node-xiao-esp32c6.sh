#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

source "${SCRIPT_DIR}/lib/build-node.sh" \
  "xiaoEsp32C6/matter-wifi-node" "XIAO ESP32-C6 Matter Wi-Fi" \
  "xiao_esp32c6_matter_wifi_node.bin" "xiao_esp32c6_matter_wifi_node-ota.bin" "$@"
