# AGENTS.md — Matter / Thread

Root rules in `/AGENTS.md` apply here as well. / Правила корневого `/AGENTS.md` действуют и здесь.

EN: Matter/Thread (`scripts/openthread-host-setup.sh`, `scripts/restart-openthread.sh`, `scripts/restart-matter-server.sh`, `docs/openthread.md`):
- Both services run under Compose profiles (`thread`, `matter`) and must not affect the default stack.
- `runtime/openthread/`, `runtime/matter-server/`, and `runtime/matter-collector/` are runtime state — never commit.
- Never log or expose `ot-ctl dataset active -x` output; it contains Thread network credentials.
- `openthread-host-setup.sh --apply` is safe to rerun; it is idempotent.
- The RPi AP must have `ipv6.method link-local` (set by `rpi-nm-ap.sh`) for Matter/Thread discovery to work.
- The collector path is `matter-server -> matter-collector -> InfluxDB`.

RU: Matter/Thread (`scripts/openthread-host-setup.sh`, `scripts/restart-openthread.sh`, `scripts/restart-matter-server.sh`, `docs/openthread.md`):
- Оба сервиса работают под Compose-профилями (`thread`, `matter`) и не должны влиять на дефолтный стек.
- `runtime/openthread/`, `runtime/matter-server/` и `runtime/matter-collector/` — runtime-состояние, никогда не коммитить.
- Никогда не логировать и не раскрывать вывод `ot-ctl dataset active -x` — он содержит учётные данные Thread-сети.
- `openthread-host-setup.sh --apply` безопасен для повторного запуска, идемпотентен.
- AP на RPi должен иметь `ipv6.method link-local` (устанавливается `rpi-nm-ap.sh`) для обнаружения Matter/Thread.
- Путь коллектора: `matter-server -> matter-collector -> InfluxDB`.
