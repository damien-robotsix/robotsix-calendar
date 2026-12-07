# robotsix-calendar — agent guidance

This repo follows the [robotsix stack standards](https://github.com/damien-robotsix/robotsix-standards).

## Scope & design

**Stateless agent** that brokers natural-language calendar/contact
instructions to a Radicale CalDAV/CardDAV server. Entry points:

| Entry point | Module | Description |
|---|---|---|
| Long-lived in-process service | `entrypoint.main` | Blocks until SIGTERM/SIGINT |
| In-process agent | `agent.CalendarAgent` | Constructs its own in-process `Agent` (used in tests / single-process mode) |

**No local data persistence** — there is no `data_dir_audit` and no
filesystem state. All state lives in the Radicale server.

**LLM operations always go through `robotsix_llmio`** — never call
provider SDKs directly. Intent parsing (`intent_parser.IntentParser`)
uses llmio with the `openrouter` provider extra. Tracing
requires the `tracing` extra (see Tracing below).

## Configuration conventions

All configuration lives in a single JSON config file
(`config/config.json`, overridable via `ROBOTSIX_CONFIG_FILE`) loaded
via **`robotsix_config.load_config(Settings)`** from
`src/robotsix_calendar/settings/__init__.py`. Every field is documented
in `docs/configuration.md` with its type, default, and description.

**Rule:** When you add, remove, or change a `Settings` field in
`settings/__init__.py`, update `docs/configuration.md`,
`config/config.json`, and regenerate `config/config.schema.json`
in the same change. The `config-schema-drift` CI job enforces that
the committed schema stays in sync with the model and that the
default config contains every expected key — it compares
`config_schema_json(Settings)` against the schema file and validates
`config/config.json`'s keys against the model, blocking merges that
drift.

**Settings loaded at import/construction time** — `Settings()` is
instantiated inside `CalendarAgent.__init__` and `main()`, not at module
level. Tests use the `clean_env` autouse fixture (`tests/conftest.py`)
to prevent env-var leakage.

## Testing conventions

**Tests never touch the network.** Every external dependency is mocked:

| Dependency | Mock seam | How tests inject it |
|---|---|---|
| CalDAV library (`caldav`) | `sys.modules["caldav"]` | `tests/caldav_client/test_caldav_client.py` — `reset_mock_caldav` autouse fixture swaps in a `MagicMock` |
| LLM (`robotsix_llmio`) | `unittest.mock.patch` on `IntentParser` | `tests/conftest.py` — `calendar_agent` fixture patches `IntentParser` with `autospec=True` |
**Test layout mirrors source modules** — one test directory per source
module under `tests/` (e.g. `tests/agent/`, `tests/caldav_client/`).
Shared fixtures live in `tests/conftest.py`.

**Integration test**: `tests/caldav_client/test_caldav_integration.py`
uses a session-scoped `caldav_client` fixture from
`tests/caldav_client/caldav_test_server.py`. This fixture builds an
in-process wsgiref server wrapping ``radicale.app.Application`` on an
ephemeral port with a daemon thread — a real ``caldav.DAVClient``
pointed at an in-process Radicale. The CI integration job runs these
tests unconditionally and does not depend on a pre-provisioned Radicale
server or docker-compose.

## Tracing

Langfuse tracing is initialised inside `_setup_tracing()`
(`src/robotsix_calendar/agent/__init__.py`), which is called
from `CalendarAgent.__init__()`. The `setup_langfuse_tracing()` call
was moved from module level to this helper, so importing
`CalendarAgent` (or any module that imports it) no longer activates
OpenTelemetry/OTLP export. The canonical `langfuse` config block must
be populated with host/projects for tracing to work. The
`robotsix-llmio[tracing]` extra provides the required OTLP
dependencies.

Two periodic workflows operate on tracing data:

- **`trace_review`** — surfaces anomalous traces for human review (repo-specific, see `.robotsix-mill/periodic/trace_review.yaml`).
- **`langfuse_cleanup`** — prunes stale trace sessions (framework-level; does not require a per-repo presence file).

Both are active and must not be disabled without coordination.

## Module layout

```
src/robotsix_calendar/
├── __init__.py
├── agent/                     # CalendarAgent — wires everything together
│   ├── __init__.py             # CalendarAgent class, re-exports
│   ├── _dispatch.py            # dispatch table & handler functions
│   └── _reply.py               # reply rendering & formatting
├── api/                        # FastAPI HTTP server — structured CRUD endpoints + settings page
│   ├── __init__.py             # FastAPI app, Pydantic models, endpoint handlers, /settings + /config surface
│   └── static/                 # shared robotsix-ui ConfigPanel assets served by /settings
├── caldav_client/              # typed CalDAV/CardDAV wrapper with retry logic via robotsix-http
│   ├── __init__.py
│   ├── _shared.py              # shared helpers
│   ├── calendar_ops.py         # calendar operations
│   ├── contact_ops.py          # contact operations
│   ├── exceptions.py           # CalDAV exception types
│   └── task_ops.py             # task (VTODO) operations
├── entrypoint/                 # main() — long-lived in-process service
│   ├── __init__.py
│   └── __main__.py
├── healthcheck/               # Docker HEALTHCHECK probe
│   └── __init__.py
├── intent_parser/
│   └── __init__.py             # IntentParser — llmio-based NL → ParsedIntent
├── py.typed                    # PEP 561 marker
└── settings/                   # BaseModel — loaded via robotsix_config.load_config from config.json
    └── __init__.py
```

> **Rule:** When adding a module-level import from an internal module to any file under `src/robotsix_calendar/`, ensure the imported module appears in that file's `dependencies` list in `docs/modules.yaml`. Module-level `from .<module> import (...)` statements always require a corresponding `dependencies` entry — this is enforced by the periodic `module_curator` agent and violations will be flagged as draft tickets.

**Rationale:** Tickets such as `20260710T195032Z-...` (added `caldav_client` to `init.dependencies` after `__init__.py` imported `caldav_client.exceptions` at module level) and prior corrections `#255` and `#275` demonstrate that this convention is not obvious and has caused repeated drift in `docs/modules.yaml`.

**Provenance:** proposed by retrospect from 20260710T195032Z-docs-modules-yaml-init-depends-on-missin-7e16

## Project layout

> **Rule:** Every new tracked file, including repo-root config files, must be listed under a module's paths in `docs/modules.yaml`; the baseline `Modules drift` check fails otherwise.

**Rationale:** Ticket 20261103T103001Z-robotsix-calendar-add-the-standards-mand-f9f2 (PR #605): the new `.secrets-patterns-excluded` file failed `Modules drift` until fixing_ci added it to the `repo-config` module. A human adding a root file would hit the same check.

**Provenance:** proposed by retrospect from 20261103T103001Z-robotsix-calendar-add-the-standards-mand-f9f2

## Dependencies


- **`robotsix-llmio[openrouter,tracing]`** — LLM intent parsing + Langfuse OTLP export
- **`caldav`** — CalDAV/CardDAV client library
- **`pydantic` / `robotsix-config`** — configuration & data models
- **`robotsix-http`** — HTTP client with retry logic
- **`fastapi` / `uvicorn`** — HTTP API server for structured CRUD endpoints

## Dependency management

> **Rule:** Never pin `[tool.uv] exclude-newer` to a fixed date. Use a relative window such as `exclude-newer = "3 days"` (uv >= 0.9 syntax). A fixed cutoff freezes the lock and blocks later releases such as robotsix-llmio bumps that need newer transitive dependencies.

**Rationale:** robotsix-calendar ticket 20261026T123208Z-exclude-newer-2026-08-06-blocks-every-ro-7fe1: the fixed 2026-08-06 cutoff blocked robotsix-llmio 0.10 (openai>=3) and forced per-package exemptions. The rolling window matches robotsix-board policy.

**Provenance:** proposed by retrospect from 20261026T123208Z-exclude-newer-2026-08-06-blocks-every-ro-7fe1

## Dockerfile / container build

> **Rule:** When digest-pinning a base image in the Dockerfile, inline the SHA-256 directly on the `FROM` line (`FROM python:3.14-slim-bookworm@sha256:...`). Never reference the digest through an `ARG` (`FROM ...@${BASE_DIGEST}`) — Dependabot's docker updater cannot rewrite `@${VAR}` references and fails with `unknown_error in DependencyChangeBuilder#generate_dependency_files`.

**Rationale:** Ticket 20261207T150057Z-ci-failure-docker-in-for-python-update-1-abb9 (PR #645): the prior digest-pin ticket (commit 5faf732, PR #633) used an ARG-based digest reference that broke Dependabot's docker updater; the fix inlined the digest directly on the FROM lines.

**Provenance:** proposed by retrospect from 20261207T150057Z-ci-failure-docker-in-for-python-update-1-abb9

## Python language conventions

> **Rule:** `except A, B:` (no parentheses, no `as`) is valid PEP 758 syntax on our py314 target (`requires-python = ">=3.14"`, ruff `target-version = "py314"`) and is `ruff format`'s canonical output. Do not file or "fix" it as Python 2 syntax — converting it to `except (A, B):` is reverted by the formatter / fails the CI format check. Only the `as` form still needs parentheses: `except (A, B) as e:`.

**Rationale:** the same false positive (e.g. `caldav_client/calendar_ops.py`, `caldav_client/__init__.py`) was filed three times (`20260928T204959Z-...-bc7f`, `20261012T185243Z-...-b812`, `20261013T010237Z-...-3b0b`) and each closed as no change needed. Triagers should decline such tickets as "not a bug" instead of routing them to implement.

**Provenance:** triage boilerplate gap `pep758-except-comma-false-positive` (20261026T203323Z-triage-boilerplate-decline-python-2-exce-e736)

## Periodic workflows

This repo is targeted by **17 periodic agent workflows**, plus one
framework-level workflow (`langfuse_cleanup`) that requires no per-repo
stub. Key ones referenced above:

- `trace_review` — surfaces anomalous traces

When making changes, consider whether any periodic workflow's
expectations would be violated (e.g. changing a `Settings` field
without updating `config/config.schema.json` will cause the
`config-schema-drift` CI job to fail).
