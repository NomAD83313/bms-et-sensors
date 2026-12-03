# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Repository-wide rules (answer in Russian, code/comments in English; install-time vs runtime; commits; serial
ports; compose) are shared with Codex/Antigravity in `AGENTS.md`:

@AGENTS.md

Area rules are `AGENTS.md` files next to the code, each imported by a one-line `CLAUDE.md` that loads when you
work there (`app/{mscl,almemo,pyrometers,vibration,matter,cameras,graf}/`, `scripts/`, `dashboard/`, `nodes/`).
`scripts/AGENTS.md` maps scripts to their area. Put new rules into `AGENTS.md`, not `CLAUDE.md`.

[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) is the full reference (services, ports, profiles, measurements,
nginx routing, svcctl guards, serial ownership, config/state, host units, tests). Read the relevant section
before changing compose wiring, routing or cross-service behavior, and update it when such a change lands.

## Commands

```bash
./scripts/setup-local-python.sh                      # one-time: .venv with requirements-dev.txt
./scripts/test-local.sh                              # full suite via .venv (unittest discover -b -q -s tests)
./scripts/test-local.sh tests.test_vibration_bus     # one module (or tests.module.Class.test)
python3 -m unittest discover -b -q -s tests          # system Python when .venv is missing
node tests/cameras_roi_ui.js                         # browser-UI tests are plain Node scripts
node --test tests/test_graf_zoom_state.js            # node:test based
```

Vendor libs (`uldaq`, `mscl`, `onnxruntime`, `faiss`, RF24) are faked in tests (`tests/*_fakes.py`,
`tests/isolated_import.py::load_isolated_module`). No linter. Stack: `./scripts/restart-local.sh` (default
stack only), `./scripts/build-local-<service>.sh`, `./scripts/restart-<profile>.sh`, `./scripts/logs.sh [svc]`.

## Cross-file notes

- **Dual import layout.** Tests import `app.<pkg>.<module>`; containers run flat in `/app`. Modules use
  `try: from . import x` / `except ImportError: import x`. When adding a module, shared helper or UI asset,
  check the Dockerfile COPY list: `Dockerfile.vibration` and `Dockerfile.messkluppe` list files explicitly,
  and each app copies only the `app/shared/` files it needs.
- **Compose layering.** `docker-compose.yml` (prebuilt `nomad375/bms-*` images) + `docker-compose.override.yml`
  (local builds), always combined via `scripts/lib/compose-common.sh` (`COMPOSE` array). New services or build
  targets go there and in `setup-common.sh`, not in ad-hoc `docker compose` calls.
- **MSCL dev loop.** `./app/mscl` is bind-mounted, so `./scripts/restart-mscl-dev.sh` is enough for code
  changes. Every other service must be rebuilt.
- **Service names** appear in compose, svcctl `TARGET_MAP`, nginx locations and `/probe/<name>` entries;
  renaming means updating all of them (ARCHITECTURE §4–5).
- **Frontends** use relative URLs (they run on their own port and behind nginx subpaths). UI pages load
  HTML/CSS/JS from files (`ui.html`, `static/`), not from Python strings. After a UI change in a rebuilt
  image, a browser hard refresh is needed.
- **InfluxDB** org/token in `.env` must match the running InfluxDB, or writes stop silently.

## Context hygiene

- `.ignore` keeps vendored assets and manuals out of Grep/Glob; name a path explicitly to search them.
- Large files: read line ranges. Targeted tests first, the full suite before finishing.
- In Bash, always give `rg` a path (`rg -n X app/almemo`); without one it reads stdin and hangs.
- The token-reduction plan and its status: `docs/agent-context-plan.md`.
