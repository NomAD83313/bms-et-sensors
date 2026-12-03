# AGENTS.md — Dashboard / UI

Root rules in `/AGENTS.md` apply here as well. / Правила корневого `/AGENTS.md` действуют и здесь.

EN: Dashboard/UI (`dashboard/simple-dash`, `app/graf`):
- Preserve low-resource friendliness and fast load behavior.
- Keep links/probes in sync with actual exposed routes.
- When frontend behavior changes after a rebuild, remember that browser hard refresh may be required to validate the real shipped assets.

RU: Dashboard/UI (`dashboard/simple-dash`, `app/graf`):
- Сохранять ориентацию на низкие ресурсы и быструю загрузку.
- Держать ссылки/probe в синхронизации с реально доступными маршрутами.
- Если поведение фронтенда меняется после пересборки, учитывать, что для проверки реально отгруженных ассетов может потребоваться hard refresh браузера.

EN: Do not put files here under `simple-dash/` that must not be public: nginx serves it as the web root.
RU: Не класть в `simple-dash/` файлы, которые не должны быть публичными: nginx отдаёт её как корень сайта.
