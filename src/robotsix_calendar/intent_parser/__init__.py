"""llmio-based intent parser for calendar/contact/task instructions.

Converts natural-language text into a structured :class:`ParsedIntent`
with one of several operation types and extracted parameters.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field
from robotsix_llmio.config import TierLevel

logger = logging.getLogger(__name__)

__all__ = [
    "CalendarOperation",
    "ContactOperation",
    "IntentParseError",
    "IntentParser",
    "ParsedIntent",
    "TaskOperation",
]


class CalendarOperation(StrEnum):
    """Calendar (CalDAV) operation types."""

    LIST_EVENTS = "list_events"
    LIST_CALENDARS = "list_calendars"
    CREATE_EVENT = "create_event"
    UPDATE_EVENT = "update_event"
    DELETE_EVENT = "delete_event"


class ContactOperation(StrEnum):
    """Contacts (CardDAV) operation types."""

    LIST_CONTACTS = "list_contacts"
    LIST_ADDRESSBOOKS = "list_addressbooks"
    CREATE_CONTACT = "create_contact"
    UPDATE_CONTACT = "update_contact"
    DELETE_CONTACT = "delete_contact"


class TaskOperation(StrEnum):
    """Tasks (CalDAV VTODO) operation types."""

    LIST_TASKS = "list_tasks"
    CREATE_TASK = "create_task"
    UPDATE_TASK = "update_task"
    DELETE_TASK = "delete_task"


@dataclass(kw_only=True)
class ParsedIntent:
    """Result of parsing a user instruction.

    Attributes:
        operation: The classified operation.
        params: Operation-specific arguments (dates, uids, fields, ...).
        original_text: The raw instruction string, preserved for logging.
    """

    operation: CalendarOperation | ContactOperation | TaskOperation
    params: dict[str, Any] = field(default_factory=dict)
    original_text: str = ""


class IntentParseError(Exception):
    """Raised when intent parsing fails (llmio error or unclassifiable input)."""

    def __init__(self, message: str) -> None:
        super().__init__(message)


class IntentParser:
    """Parser that uses ``robotsix-llmio`` to classify instructions.

    Args:
        model_config: Forwarded to the llmio provider for model
            selection/temperature/etc.  If ``None``, llmio defaults apply.
        api_key: OpenRouter API key passed as ``provider_kwargs``.  When
            both *api_key* and *model_config* are set, *api_key* takes
            precedence (it replaces any existing ``api_key`` key in
            *model_config*).
        level: llmio capability level used for intent parsing.  Callers
            pass the ``llm_level`` config field; the default
            (``TierLevel.LEVEL1``, llmio's cheap/frequent tier) mirrors
            that field's default.
    """

    def __init__(
        self,
        model_config: dict[str, Any] | None = None,
        api_key: str | None = None,
        *,
        level: TierLevel = TierLevel.LEVEL1,
    ) -> None:
        self._model_config = dict(model_config) if model_config else {}
        self._level = TierLevel(level)
        if api_key is not None:
            self._model_config["api_key"] = api_key

    def parse(self, text: str) -> ParsedIntent:
        """Parse natural-language *text* into a :class:`ParsedIntent`.

        Raises:
            IntentParseError: If the llmio call fails or the model cannot
                produce a valid structured result.
        """
        try:
            from robotsix_llmio.core import build_agent_for_level, run_agent

            # The level comes from the ``llm_level`` config field (never
            # hard-coded, never from env). The claudeSDK path wraps raw
            # structured output in PromptedOutput at every level, so passing
            # _IntentOutput directly is safe on both slots.
            handle = build_agent_for_level(
                int(self._level.value.removeprefix("level")),
                provider_kwargs=self._model_config or None,
                system_prompt=_build_system_prompt(),
                output_type=_IntentOutput,
            )

            def _run() -> _IntentOutput:
                # AgentHandle delegates attribute access to the wrapped
                # pydantic-ai Agent, so call run_sync on the handle directly.
                # pydantic-ai >=1.0 exposes the result on ``.output``.
                result = handle.run_sync(text)
                return result.output  # type: ignore[no-any-return]

            output = run_agent(
                handle,
                _run,
                label="intent-parse",
                what="intent parsing",
            )
            if not isinstance(output, _IntentOutput):
                _msg = f"Unexpected output type from llmio: {type(output)}"
                raise IntentParseError(_msg)

            result = ParsedIntent(
                operation=output.operation,
                params=output.params or {},
                original_text=text,
            )
            # Never log the raw instruction text (LLM02): log its length only.
            logger.info(
                "Parsed intent: operation=%r text_len=%d", result.operation, len(text)
            )
            return result
        except IntentParseError:
            logger.exception("Intent parse error (text_len=%d)", len(text))
            raise
        except Exception as exc:
            logger.exception(
                "Unexpected error during intent parsing (text_len=%d)", len(text)
            )
            _msg = f"Intent parsing failed: {exc}"
            raise IntentParseError(_msg) from exc


# ---------------------------------------------------------------------------
# Internal pydantic model for structured output
# ---------------------------------------------------------------------------


class _IntentOutput(BaseModel):
    """Structured output from the llmio model — not part of the public API."""

    operation: Literal[  # type: ignore[valid-type]
        *CalendarOperation,
        *ContactOperation,
        *TaskOperation,
    ]
    params: dict[str, Any] = Field(
        default_factory=dict,
        description="Operation-specific parameters as key-value pairs.",
    )


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------


def _build_system_prompt() -> str:
    """Return the system prompt with the current UTC date injected."""
    today = datetime.now(tz=UTC).strftime("%Y-%m-%d")
    return _INTENT_SYSTEM_PROMPT_TEMPLATE.replace("{current_date}", today)


_INTENT_SYSTEM_PROMPT_TEMPLATE = """\
Today's date is {current_date} (UTC).

You are an intent classifier for a calendar, tasks, and contacts management agent.

Given a natural-language instruction, classify it into exactly one of these
operations and extract structured parameters:

Calendar operations:
- list_events: params = {start, end, calendar_id?}  (ISO 8601 dates)
- list_calendars: params = {}
  List the names of the user's available calendars.
- create_event: params = {summary, dtstart, dtend, description?, location?,calendar_id?}
- update_event: params = {uid, summary, description, location, dtstart, dtend,
  calendar_id?}
  Always emit the COMPLETE field set (summary, description, location, dtstart,
  dtend). The stored event is overwritten wholesale, so any field you omit is
  cleared on the server — treat the update as a full rewrite of the event.
- delete_event: params = {uid, calendar_id?}

Tasks operations:
- list_tasks: params = {calendar_id?}
  Use this for any instruction asking to list, show, or retrieve to-do items,
  tasks, or VTODO entries. Do NOT use list_events for task requests.
- create_task: params = {summary, description?, dtstart?, due?, status?, calendar_id?}
- update_task: params = {uid, summary, description, dtstart, due, status, calendar_id?}
  Always emit the COMPLETE field set (summary, description, dtstart, due,
  status). The stored task is overwritten wholesale, so any field you omit is
  cleared on the server — treat the update as a full rewrite of the task.
- delete_task: params = {uid, calendar_id?}

Contacts operations:
- list_contacts: params = {addressbook_id?}
- list_addressbooks: params = {}
  List the names of the user's available address books.
- create_contact: params = {full_name, email?, phone?, address?, addressbook_id?}
- update_contact: params = {uid, full_name, email, phone, address, addressbook_id?}
  Always emit the COMPLETE field set (full_name, email, phone, address). The
  stored contact is deleted and recreated, so any field you omit is cleared on
  the server — treat the update as a full rewrite of the contact.
- delete_contact: params = {uid, addressbook_id?}

Rules:
- For date expressions like "next Tuesday at 3pm", compute ISO 8601 datetimes
  relative to the current date.
- For "this week", set start to Monday 00:00 and end to Sunday 23:59 of the
  current week.
- If a UID is not provided but needed (update/delete), omit the uid key
  entirely — the system will detect the missing UID and respond with a
  prompt for clarification.
- When the user asks which calendars they have, use list_calendars.
  Calendar names can be obtained via list_calendars — a calendar_id value
  for other operations must be one of those names.
- Return only the operation and params — no extra commentary.
"""
