import re
import time


def run_wifi_commissioning(client, pin, stop_event, log, refresh):
    if not re.fullmatch(r"[0-9]{8}", pin) or not 1 <= int(pin) <= 99999998:
        log("Wi-Fi auto-commissioning requires an eight-digit setup PIN")
        return

    retry_after = {}
    while not stop_event.is_set():
        try:
            response = client.request("discover_commissionable_nodes", {}, timeout_sec=35)
            devices = response.get("result")
            if not isinstance(devices, list):
                raise ValueError("Invalid discovery response")
            now = time.monotonic()
            retry_after = {key: deadline for key, deadline in retry_after.items() if deadline > now}
            candidates = {}
            for device in devices:
                if not isinstance(device, dict):
                    continue
                discriminator = device.get("long_discriminator")
                if type(discriminator) is int and 0 <= discriminator <= 4095:
                    candidates.setdefault(discriminator, []).append(device)

            for discriminator, matches in candidates.items():
                if stop_event.is_set():
                    return
                if len(matches) != 1 or discriminator in retry_after:
                    continue
                device = matches[0]
                if (
                    device.get("commissioning_mode") != 1
                    or device.get("vendor_id") != 0xFFF1
                    or device.get("product_id") not in (0x8008, 0x8009)
                ):
                    continue
                try:
                    response = client.request(
                        "commission_on_network",
                        {"setup_pin_code": int(pin), "filter_type": 2, "filter": discriminator},
                        timeout_sec=90,
                    )
                    if "error_code" in response or "result" not in response:
                        raise ValueError("Commissioning rejected")
                except Exception:
                    retry_after[discriminator] = time.monotonic() + 120
                    log(f"Wi-Fi commissioning failed for discriminator {discriminator}")
                else:
                    retry_after[discriminator] = time.monotonic() + 180
                    log(f"Wi-Fi commissioning succeeded for discriminator {discriminator}")
                    refresh()
                # Rediscover after each request because commissioning windows may expire.
                break
        except Exception:
            log("Wi-Fi commissioning discovery unavailable")
        stop_event.wait(10)
