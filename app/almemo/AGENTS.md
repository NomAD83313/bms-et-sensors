# AGENTS.md — ALMEMO

Root rules in `/AGENTS.md` apply here as well. / Правила корневого `/AGENTS.md` действуют и здесь.

EN: ALMEMO (`app/almemo`, `docs/almemo`, `tests/`):
- Treat serial stability as the first priority; performance work must not reintroduce device freeze/dropout behavior.
- Prefer server-side batching for multi-step UI/device actions over many independent serial requests.
- Be explicit about serial flow-control assumptions (`XON/XOFF`) and test the smallest risky change first.

RU: ALMEMO (`app/almemo`, `docs/almemo`, `tests/`):
- Считать стабильность последовательного канала приоритетом номер один; оптимизация скорости не должна возвращать зависания/отвалы прибора.
- Для многошаговых UI/device-действий предпочитать серверный batching вместо множества независимых serial-запросов.
- Явно учитывать допущения по flow-control (`XON/XOFF`) и сначала проверять минимально рискованное изменение.
