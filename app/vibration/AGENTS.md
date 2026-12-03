# AGENTS.md — Vibration

Root rules in `/AGENTS.md` apply here as well. / Правила корневого `/AGENTS.md` действуют и здесь.

EN: Vibration (`app/vibration`, `docs/vibration.md`):
- Register map and scaling live only in `wtvb01_protocol.py`; keep them traceable to the manual and covered by `tests/test_vibration_protocol.py`.
- Sensor writes follow unlock -> write -> save; keep them in `vibration_bus.py` and test them against `tests/vibration_fakes.py`.

RU: Вибрация (`app/vibration`, `docs/vibration.md`):
- Карта регистров и масштабы — только в `wtvb01_protocol.py`; держать их сверенными с руководством и покрытыми `tests/test_vibration_protocol.py`.
- Запись в датчик идёт по схеме unlock -> write -> save; держать её в `vibration_bus.py` и тестировать на `tests/vibration_fakes.py`.
