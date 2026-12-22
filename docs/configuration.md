# Configuration

All configuration is loaded from a single JSON config file
(`config/config.json` by default, overridable via the
`ROBOTSIX_CONFIG_FILE` environment variable) using
:func:`robotsix_config.load_config`. The settings model lives at
`src/robotsix_calendar/settings/__init__.py`.

## Config file

::: robotsix_calendar.settings

## Settings reference

Every setting lives in `config/config.json` (all fields — including the
three required Radicale credentials) and is validated by the pydantic
`Settings` model, which uses `extra="forbid"` so unknown keys are
rejected. All optional fields have safe defaults, so a missing config
file means "all defaults".

| Setting | Type | Default | Description |
|---|---|---|---|
| `radicale_url` | `str` | *(required)* | Radicale server URL (e.g. `https://radicale.example.com`). |
| `radicale_username` | `str` | *(required)* | Radicale username for authentication. |
| `radicale_password` | `SecretStr` | *(required)* | Radicale password for authentication. |
| `radicale_default_calendar` | `str` | `Robotsix` | Default calendar name when no `calendar_id` is provided. |
| `caldav_timeout` | `int` | `30` | Timeout in seconds for CalDAV HTTP requests. |
| `caldav_healthcheck_timeout` | `int` | `5` | Timeout in seconds for the Docker HEALTHCHECK probe's CalDAV request. Keep this well under Docker's `--timeout=10s` so the probe exits before Docker kills it. |
| `langfuse` | `object` \| `null` | `null` | Langfuse observability credentials block (host + per-alias project keys). When omitted, Langfuse tracing is not initialised. See [Langfuse](#langfuse). |
| `openrouter` | `object` \| `null` | `null` | OpenRouter API credentials block (per-alias keys). When omitted, the LLM provider falls back to the `OPENROUTER_API_KEY` env var. See [OpenRouter](#openrouter). |
| `llm_level` | `enum` | `level1` | llmio capability level used for intent parsing — `level1` (cheap/frequent), `level2` (workhorse), `level3` (frontier). |
| `log_level` | `str` | `INFO` | Log level — one of `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`. |
| `json_logs` | `bool` | `false` | When `true`, emit logs as JSON for structured-log ingestion. |

A JSON example combining the required Radicale credentials and the
optional diagnostics keys:

```json
{
  "radicale_url": "https://radicale.example.com",
  "radicale_username": "your-username",
  "radicale_password": "your-password",
  "radicale_default_calendar": "Robotsix",
  "caldav_timeout": 30,
  "caldav_healthcheck_timeout": 5,
  "llm_level": "level1",
  "log_level": "INFO",
  "json_logs": false
}
```

### Web settings page

When the component's HTTP API is running, a schema-driven settings panel is
served at `/settings` (embedded via the shared `robotsix-ui` ConfigPanel). It
reads and persists the same `config/config.json` through the standard config
contract (`GET`/`PUT /config`), with secret fields masked. It sits behind the
central gateway like other component UIs — the component adds no auth.

### Schema

A JSON Schema (`config/config.schema.json`) is committed alongside the
config file and kept in sync by the `config-schema-drift` CI check.
When you change `Settings` fields, regenerate the schema:

```bash
python -c "
from robotsix_config import config_schema_json
from robotsix_calendar.settings import Settings
print(config_schema_json(Settings), end='')
" > config/config.schema.json
```

## Langfuse

The `langfuse` block provides Langfuse observability credentials as a
canonical block for the deployment engine.  It is optional — when
omitted (or set to ``null``), Langfuse tracing is not initialised.

```json
{
  "langfuse": {
    "host": "https://langfuse.example.com",
    "projects": {
      "robotsix-calendar": {
        "public_key": "pk-...",
        "secret_key": "sk-...",
        "project_id": ""
      }
    }
  }
}
```

The `projects` map uses the component alias as the key — currently
``robotsix-calendar``.  When set, the agent exports ``LANGFUSE_HOST``,
``LANGFUSE_PUBLIC_KEY``, and ``LANGFUSE_SECRET_KEY`` to the process
environment before calling ``setup_langfuse_tracing()``.  The canonical
block always wins: any pre-existing ``LANGFUSE_*`` environment variable is
overwritten, never used as a fallback.

## OpenRouter

The `openrouter` block provides OpenRouter API keys as a canonical block
for the deployment engine.  It is optional — when omitted (or set to
``null``), the LLM provider falls back to the ``OPENROUTER_API_KEY``
environment variable.

```json
{
  "openrouter": {
    "keys": {
      "robotsix-calendar": "sk-or-..."
    }
  }
}
```

The `keys` map uses the same component alias as ``langfuse.projects``.
When the key is set, it is exported as ``OPENROUTER_API_KEY``,
overwriting any pre-existing value in the process environment.
Currently the key is declared for future wiring (the
:class:`~robotsix_calendar.intent_parser.IntentParser` accepts
an ``api_key`` parameter for this purpose).

## LLM level

`llm_level` selects the llmio capability level used for intent parsing:
`level1` (cheap/frequent, the default), `level2` (workhorse) or `level3`
(frontier).  The level is always taken from this config field — it is
never hard-coded and never read from the environment.  Which model
backs each level is llmio's fleet-global tier configuration.

```json
{
  "llm_level": "level1"
}
```

!!! note "Component agent removed"
    The component-agent management package has been removed.  See
    [`agent/component_agent.md`](agent/component_agent.md) for details
    on the removed component-agent responder and its replacement plan.
