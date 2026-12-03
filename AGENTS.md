# AGENTS.md — BMS ET Sensors Stack
EN: User wants answers in Russian. All code and comments must be in English.

## Non-negotiable rules / Обязательные правила

- EN Do not commit runtime state or local secrets.
  RU Не коммитить runtime-состояние и локальные секреты.
- EN Keep install-time templates tracked; keep runtime-generated files local.
  RU Шаблоны для установки хранить в Git, runtime-файлы держать только локально.
- EN Do not break Raspberry Pi workflows when changing compose/scripts.
  RU Не ломать workflow для Raspberry Pi при изменениях compose/скриптов.
- EN Prefer minimal, scoped changes over broad refactors.
  RU Предпочитать минимальные и локальные изменения вместо широких рефакторингов.
- EN Preserve existing service names and compose wiring unless migration is explicitly required.
  RU Сохранять текущие имена сервисов и связность в compose, если миграция не требуется явно.

## Install-time vs runtime policy / Политика install-time и runtime

EN: Tracked templates (install-time):
- `.env.example`

RU: Отслеживаемые шаблоны (install-time):
- `.env.example`

EN: Local runtime files (never commit):
- `.env`
- runtime artifacts under `runtime/`

RU: Локальные runtime-файлы (никогда не коммитить):
- `.env`
- runtime-артефакты в `runtime/`

EN: When adding a new mounted config/data path:
1. Classify it immediately as install-time or runtime.
2. Update `.gitignore` in the same change if runtime.
3. If install-time, provide a template and bootstrap path in scripts.

RU: При добавлении нового монтируемого пути config/data:
1. Сразу классифицировать путь как install-time или runtime.
2. В том же изменении обновить `.gitignore`, если это runtime.
3. Если это install-time, добавить шаблон и bootstrap-логику в скриптах.

## Commits / Коммиты

- EN Commit title is the release version (`vX.Y.Z`); the body describes the change in prose.
  RU Заголовок коммита — версия релиза (`vX.Y.Z`), в теле — описание изменений.

## Cross-app rules / Общие правила для нескольких приложений

EN: Serial ports (vibration, MSCL, ALMEMO):
- Never auto-select the serial port: other USB serial collectors share the host. Keep the CH340 ID (`1a86:7523`) in the MSCL/ALMEMO USB exclusion defaults.

RU: Последовательные порты (вибрация, MSCL, ALMEMO):
- Никогда не выбирать последовательный порт автоматически: на хосте есть другие USB-serial коллекторы. CH340 (`1a86:7523`) должен оставаться в исключениях MSCL/ALMEMO по умолчанию.

EN: Compose/infrastructure:
- Keep service dependency intent explicit.
- Avoid introducing host-specific assumptions without feature flags or env vars.

RU: Compose/инфраструктура:
- Явно фиксировать смысл зависимостей между сервисами.
- Не добавлять host-специфичные допущения без feature-флагов или env-переменных.

## Where rules live / Где лежат правила

- `app/{mscl,almemo,pyrometers,vibration,matter}/AGENTS.md`; Matter/Thread also covers OTBR/Matter
  scripts, `runtime/openthread/`, `docs/openthread.md`, AP IPv6 for `nodes/`
- `scripts/AGENTS.md`, `dashboard/AGENTS.md` (also `app/graf`), `app/cameras/AGENTS.md`, `nodes/AGENTS.md`
- `docs/ARCHITECTURE.md` — architecture; Appendix A: services, repository map, commands, agent workflow,
  definition of done
