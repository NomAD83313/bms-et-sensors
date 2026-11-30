# DOA Radio Nodes Agent Notes

This repository contains firmware projects for BMS DOA Matter nodes.

## Repo Layout

- `esp32c6DevKitC/matter-node` - Matter over Thread for `ESP32-C6-DevKitC`
- `lilygoTEnergyS3/matter-wifi-node` - Matter over Wi-Fi for `LILYGO T-Energy-S3`
- `xiaoEsp32C6/matter-wifi-node` - Matter over Wi-Fi for Seeed Studio `XIAO ESP32-C6`
- root `README.md` and board-specific `*.md` files are the canonical docs

## Documentation Rules

- Keep documentation at repo root in:
  - `README.md`
  - `ESP32-C6-DevKitC.md`
  - `LILYGO-T-Energy-S3.md`
  - `XIAO-ESP32-C6.md`
- Do not reintroduce ad hoc files like `*-HELP.md`, `*-QUICKREF.html`, or duplicate per-board READMEs unless explicitly requested.
- The onboarding card PNG is the operator quick reference; do not maintain a parallel HTML quick reference.

## Language Preference

- The user wants answers in Russian language.
- All code listings, including code comments, must remain in English only.

## Firmware Rules

- A future battery-powered Thread node should use a separate low-power profile or separate firmware target.

## Pairing / Flashing Rules

- Normal app flashing should preserve NVS and keep existing pairing.
- `erase-flash`, NVS wipe, or factory reset require fresh commissioning.
- Call out clearly when a change does or does not require re-pairing.

## Git Hygiene

- Do not commit generated build output, local SDK churn, or runtime-only files unless explicitly requested.
- Keep `.vscode/` local to the user workspace.
