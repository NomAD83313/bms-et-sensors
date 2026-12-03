# AGENTS.md — Scripts

Root rules in `/AGENTS.md` apply here as well. / Правила корневого `/AGENTS.md` действуют и здесь.

EN: Scripts (`scripts/`):
- Keep scripts idempotent and safe for repeated execution.
- Support missing optional hardware gracefully.
- Reuse shared logic in `scripts/lib/` when possible.

RU: Скрипты (`scripts/`):
- Делать скрипты идемпотентными и безопасными для повторного запуска.
- Корректно обрабатывать отсутствие опционального железа.
- По возможности переиспользовать общую логику из `scripts/lib/`.

EN: Some scripts are covered by area rules; read them before editing:
- `openthread-host-setup.sh`, `restart-openthread.sh`, `restart-matter-server.sh`, `rpi-nm-ap.sh` (AP IPv6) → `app/matter/AGENTS.md`
- `pyrometers-setup.sh` → `app/pyrometers/AGENTS.md`
- camera scripts (`*camera*`) → `app/cameras/AGENTS.md`; `build-node-*.sh` → `nodes/AGENTS.md`

RU: Для части скриптов действуют правила зон — прочитать перед правкой (список выше).
