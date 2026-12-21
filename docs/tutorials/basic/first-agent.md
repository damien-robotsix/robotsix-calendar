# Your First Agent

This tutorial walks you through installing the agent, configuring your
Radicale credentials, and sending your first natural-language instruction.

**Prerequisites:** Python 3.14+, a running
[Radicale](https://radicale.org/) CalDAV server, and `uv` (the Python
package manager used throughout these docs).

---

## 1. Install

Clone the repository and install dependencies:

```bash
git clone https://github.com/damien-robotsix/robotsix-calendar.git
cd robotsix-calendar
uv sync
```

---

## 2. Configure Radicale access

The agent reads credentials from `config/config.json`.  Edit (or create)
that file with your Radicale server details:

```json
{
  "radicale_url": "https://radicale.example.com",
  "radicale_username": "your-username",
  "radicale_password": "your-password"
}
```

The config file path can be customised via the `ROBOTSIX_CONFIG_FILE`
environment variable.  For a full reference of every supported setting, see
[Configuration](../../configuration.md).

!!! tip "No Radicale server handy?"
    The project's test suite includes a CalDAV test server fixture
    (``tests/caldav_client/caldav_test_server.py``) that runs an
    ephemeral Radicale server entirely in-process via ``wsgiref`` —
    no container or docker-compose needed.  The fixture manages the
    server lifecycle automatically and tears down after the test
    session.

---

## 3. Write a minimal script

Create `hello_calendar.py`:

```python
from robotsix_calendar import CalendarAgent

# -- instantiate the calendar agent -------------------------------------
agent = CalendarAgent()

# -- send a natural-language instruction --------------------------------
with agent:
    result = agent.run("list my calendars")
    print("Result:", result)
```

Run it:

```bash
uv run python hello_calendar.py
```

---

## 4. What just happened?

1. **End-to-end agent** — `agent.run(text)` parses a natural-language
   instruction through the bundled `IntentParser` and dispatches the
   resulting intent to the appropriate CalDAV operation.  No manual
   wiring of the parser and client is required.

2. **`with agent:`** — the context manager provides a clean
   entry/exit scope for the agent.  The CalDAV client and intent
   parser remain accessible as attributes outside the block as well.

3. **Returns reply + structured result** — `run()` returns a dict with
   two keys: `"reply"` (a human-readable reply string rendered from the
   dispatch result) and `"result"` (the raw structured CalDAV result —
   a list of items, a dict of the created/updated/deleted record,
   etc.).

!!! tip "Direct CalDAV access"
    If you need the typed methods directly (bypassing NL parsing), the
    `CalDavClient` remains available as `agent._caldav` and the parser as
    `agent._parser`.

---

## 5. When things go wrong

Calls to `run()` (and the underlying CalDAV client) can raise
exceptions — for example when a resource is missing, credentials are
rejected, or the server is unreachable. `IntentParseError` is raised
when the instruction can't be parsed, while CalDAV failures raise a
`CalendarError` subclass such as `NotFoundError` or `AuthError`. See
[Error Handling](../../error-handling.md) for the full hierarchy,
error codes, and recovery strategies.

---

## 6. Next steps

- [Managing Calendar Events](manage-events.md) — create, update, and delete
  events.
- [Configuration](../../configuration.md) — complete configuration reference.
