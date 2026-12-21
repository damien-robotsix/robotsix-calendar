# Managing Calendar Events

This tutorial covers the four calendar-event operations —
**create**, **list**, **update**, and **delete** — using the
CalDAV client and intent parser directly.

We assume you've completed [Your First Agent](first-agent.md) and have
`config/config.json` configured with your Radicale credentials.

---

## Setup

Save this as `manage_events.py`:

```python
from robotsix_calendar import CalendarAgent

agent = CalendarAgent()
```

We'll add each operation to the bottom of this script.  When you're done,
the `with agent:` context manager handles cleanup automatically.

---

## 1. Create an event

```python
from robotsix_calendar.caldav_client import CalendarEvent

event = CalendarEvent(
    summary="Dentist appointment",
    dtstart="2026-06-09T15:00:00",
    dtend="2026-06-09T16:00:00",
)
created = agent._caldav.create_event(event)
uid = created.uid
print(f"Created: {created.summary} — uid={uid}")
```

---

## 2. List events

```python
events = agent._caldav.list_events(
    start="2026-06-01",
    end="2026-06-30",
)
print(f"Found {len(events)} event(s):")
for ev in events:
    print(f"  {ev.uid}  {ev.summary}  {ev.dtstart}")
```

---

## 3. Update an event

Use the `uid` from step 1:

```python
updated_event = CalendarEvent(
    summary="Dentist appointment (rescheduled)",
    dtstart="2026-06-09T16:00:00",
    dtend="2026-06-09T17:00:00",
)
result = agent._caldav.update_event(uid, updated_event)
print(f"Updated: {result.uid} — new start: {result.dtstart}")
```

---

## 4. Delete an event

```python
agent._caldav.delete_event(uid=uid)
print("Deleted.")
```

---

## Handling errors

CalDAV operations can fail — the event may have been deleted already,
or another client may have modified it since you last read it. Wrap
the calls in `try`/`except` and handle the specific error types you
care about. All exception classes are importable from
`robotsix_calendar.caldav_client`:

```python
from robotsix_calendar.caldav_client import NotFoundError, ConflictError

try:
    result = agent._caldav.update_event(uid, updated_event)
    print(f"Updated: {result.uid}")
except NotFoundError:
    print("That event no longer exists — nothing to update.")
except ConflictError:
    # Someone else changed the event first (ETag mismatch).
    # Re-read the current state, re-apply your change, then retry.
    print("Conflict: the event was modified concurrently; re-read and retry.")
```

For the full exception hierarchy, error codes, retry semantics, and
recovery strategies, see [Error Handling](../../error-handling.md).

---

## Natural-language intent parsing

The agent bundles an LLM-based intent parser that converts free-form
instructions into structured operations.  Use the `run()` method to
parse and dispatch in one step:

```python
result = agent.run("add a dentist appointment next Tuesday at 3pm")
# internally: parses the text, then dispatches to create_event
```

`run()` returns a dict with two keys: `"reply"` (a human-readable reply
string rendered from the dispatched result) and `"result"` (the raw
structured CalDAV result).  If you want just the parsed intent (without
executing it), use the parser directly via `agent._parser`:

```python
parsed = agent._parser.parse("add a dentist appointment next Tuesday at 3pm")
# parsed.operation → "create_event"
# parsed.params → {"summary": "Dentist appointment", "dtstart": "...", ...}
```

---

## Contacts too

The same pattern works for contacts — use `agent._caldav.create_contact`,
`list_contacts`, `update_contact`, and `delete_contact`.

---

## Next steps

- [Configuration](../../configuration.md) — complete config-file
  reference.
