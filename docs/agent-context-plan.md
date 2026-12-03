# Agent context reduction plan (Claude Code, Codex)

Status as of 2026-12-03. Sizes are bytes; tokens ≈ bytes / 3.5 for English text and code.

## Where tokens go

| Cost | When | Lever |
| :--- | :--- | :--- |
| Rule files loaded at session start (Claude: `CLAUDE.md` + `AGENTS.md` + memory index; Codex: `AGENTS.md`; Codex start prompt is ~20 KB in total) | every session | short root files, area rules in nested `AGENTS.md` |
| Reading a file to edit it | per task | keep markup, styles, scripts and logic in separate files |
| Recursive search output | per search | `.ignore`, search with a path |
| Command output | per run | quiet flags (`-b -q` for unittest) |
| Overview docs read "to get oriented" | early in a task | one source per topic |

## Results

| Item | Before | After |
| :--- | ---: | ---: |
| Root `AGENTS.md` (every session, all agents) | 20 129 | 4 071 |
| `CLAUDE.md` (every Claude session) | — | 3 515 |
| `ANTIGRAVITY.md` (pointer only) | 10 834 | 312 |
| `app/cameras/AGENTS.md` (loaded in `app/cameras`) | 7 302 | 3 097 |
| `README.md` | 37 031 | 26 762 |
| `rg -n function .` output | 1 180 241 | 58 382 |
| Full test run output | 5 347 | 114 |
| `app/redlab/templates/index.html` | 61 169 | 6 126 |
| `dashboard/simple-dash/health.html` | 35 732 | 3 151 |
| `app/graf/templates/index.html` | 37 178 | 15 144 |
| `app/pyrometers/ui.html` | 18 637 | 7 347 |
| `app/mscl/templates/mscl_web_config.html` | 31 807 | 21 211 |
| `app/matter/thread_topology.py` | 49 748 | 14 699 |
| `app/messkluppe/messkluppe_app.py` | 53 581 | 35 547 |
| `app/ap/app.py` | 15 722 | 2 092 |

## Done

1. **Rule files.**
   - Area rules live in `app/<area>/AGENTS.md`, `scripts/`, `dashboard/` and `nodes/`, each with a one-line `CLAUDE.md` (`@AGENTS.md`).
   - `CLAUDE.md` keeps only commands and cross-file notes, and points to `docs/ARCHITECTURE.md`.
   - Unique facts from `ANTIGRAVITY.md` (Messkluppe radio pins, Matter BLE policy, camera cpuset/memory/credentials) were moved to ARCHITECTURE §6.
   - The camera architecture and module map moved verbatim to `docs/cameras.md`.
2. **README.**
   - The cameras section moved to `docs/cameras.md`.
   - The Matter BLE policy moved to `docs/openthread.md#matter-server-ble-policy`.
   - "Collector module boundaries" moved to ARCHITECTURE §8.
3. **Search and output.**
   - `.ignore` keeps vendored assets and full-text manuals out of ripgrep. A path named explicitly is still searched.
   - `scripts/test-local.sh` uses `-b`.
   - Claude local deny rules also cover `legacy_host/static` and webfonts.
4. **UI assets out of Python and HTML.**
   - messkluppe and ap HTML now live in `ui.html` files.
   - CSS and JS extracted from:
     - redlab: `static/redlab.css` and `static/redlab.js`; only `tcTypes` stays inline because it is Jinja data;
     - simple-dash: `health.css` and `health.js`;
     - graf: `static/graf.css` with `?v=`;
     - pyrometers: `ui.css` with its own no-store route;
     - mscl: `static/mscl_web_config.css`.
   - nginx sends `Cache-Control: no-cache` for the static start page, so split files never mix versions. It takes effect after an nginx reload or a dashboard restart.
5. **`thread_topology.py`** split into `thread_topology_parse.py` (Matter/OTBR parsing), `thread_topology_infer.py` (parent/neighbor inference) and `thread_topology.py` (assembly). Output was checked to be identical to the previous version on all test inputs.
6. **Fixed a stale test.** In `tests/cameras_health_ui.js`, the row count is now derived from `controllableTargets`; it had been failing since `vibration`/`grafana` became controllable.

Verification:
- 1024 Python tests pass and all Node UI tests pass.
- Images built and assets served in containers: messkluppe, ap-ui, redlab, graf-app, pyrometers, mscl.
- `nginx -t` passes on the new config.

## Deliberately not done

- **`vibration_app.py`, `pyrometers_app.py` splits.** Tests patch module globals (`CONFIG`, `BUS`, `SENSOR_STATE`, …). Moving functions to another module would silently stop those patches from taking effect, and the code drives real hardware. Do it only together with a test refactor (pass state explicitly) and on-device checks.
- **Splitting large JS files** (`mscl_web_config.js`, `matter.js`, `cameras/web/app.js`, `vibration/ui.js`). There is no bundler: the files share globals and depend on `<script>` order, and the Node tests load them whole. This needs a browser check per page.
- **`app/messkluppe/legacy_host/`** (105 files, 3.8 MB). It is still a migration reference for the active Messkluppe work. Search tools and Claude reads already skip its static assets. Archive it once the migration is finished.

## Deployed and configured (2026-12-03)

- **Deployed.**
  - Rebuilt and restarted redlab-collector, graf-lite, pyrometer-collector, ap-control and matter-collector.
  - Restarted mscl-collector (bind-mounted code).
  - Reloaded nginx.
  - All pages and new assets return 200 through nginx, and the Matter topology API works on live data.
  - messkluppe-collector was not running; its new `ui.html` ships with the next build.
- **Codex (`~/.codex`).**
  - `model_reasoning_effort = "medium"` by default; `codex -p deep` loads `deep.config.toml` with `high`.
  - `visualize@openai-bundled` is disabled.
  - `memories/memory_summary.md` pruned from 5.4 KB to 2.1 KB; the original is in that directory's git. The `memories` feature is off, so the summary is not injected into sessions today; the pruning only matters if it is enabled.

## Open items for the owner

- **Claude Code**: turn off claude.ai connectors and plugins not needed for this repo (`/mcp`, `/plugin`). Each adds tool definitions to every session.
- **Remaining long inline blocks:**
  - `app/graf/templates/index.html` script, 52 lines;
  - `app/mscl/templates/mscl_web_config.html` markup, 21 KB, mostly forms.

## Working habits

- **Start the agent in the area directory** for local tasks, e.g. `cd app/vibration && codex`. Claude Code loads area rules on its own when it reads files there.
- **Run targeted tests first**, e.g. `./scripts/test-local.sh tests.test_vibration_bus`, and the full suite before finishing.
- **Always give `rg` a path**, e.g. `rg -n XON app/almemo`. Without one, `rg` in a non-interactive shell reads stdin and hangs.
- **Read line ranges** of large files.
- **Separate tasks.** Start a new session or `/clear` between unrelated tasks. In Claude Code, use the Explore subagent for wide searches.
- **New rules go into the area `AGENTS.md`.** Keep the root `AGENTS.md` ≤ 4 KB.
- **New UI pages** keep HTML, CSS and JS in separate files, not in Python strings.

## Measuring

```bash
wc -c AGENTS.md CLAUDE.md app/*/AGENTS.md scripts/AGENTS.md dashboard/AGENTS.md nodes/AGENTS.md
rg -n function . < /dev/null | wc -c
git ls-files '*.py' '*.js' '*.html' '*.css' | xargs wc -c | sort -rn | head -15
```
