"""CalendarAgent — calendar/contacts management agent.

Wires together :class:`IntentParser`, :class:`CalDavClient` into a
single runnable agent.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from opentelemetry import trace

from ..caldav_client import (
    CalDavClient,
    CalendarEvent,
    Contact,
    Task,
)
from ..caldav_client.exceptions import AgentLogicError
from ..intent_parser import (
    CalendarOperation,
    ContactOperation,
    IntentParseError,
    IntentParser,
    ParsedIntent,
    TaskOperation,
)
from ..settings import COMPONENT_ALIAS, Settings


def _setup_tracing(settings: Settings | None = None) -> None:
    """Initialise Langfuse tracing from the canonical config block.

    Exports ``LANGFUSE_HOST``, ``LANGFUSE_PUBLIC_KEY`` and
    ``LANGFUSE_SECRET_KEY`` into the process environment (the
    OpenTelemetry SDK reads these at span-export time) **before**
    calling ``setup_langfuse_tracing``.

    When *settings* is ``None`` (module-load-time fallback), the
    function is a no-op — the canonical config is not available until
    :class:`CalendarAgent` is instantiated.
    """
    if settings is None or settings.langfuse is None:
        return

    langfuse_host = settings.langfuse.host
    if not isinstance(langfuse_host, str):
        return  # guard against MagicMock in test environments

    project = settings.langfuse.projects.get(COMPONENT_ALIAS)
    if project is None:
        return

    # Unconditional assignment (not ``setdefault``): the canonical config
    # block is the only credential source — a pre-existing deploy-plane
    # environment variable must never silently win over it.
    os.environ["LANGFUSE_HOST"] = langfuse_host
    os.environ["LANGFUSE_PUBLIC_KEY"] = project.public_key.get_secret_value()
    os.environ["LANGFUSE_SECRET_KEY"] = project.secret_key.get_secret_value()

    try:
        from robotsix_llmio.core import setup_langfuse_tracing  # pragma: no cover

        setup_langfuse_tracing()
    except ImportError:  # pragma: no cover
        pass


def _setup_openrouter_key(settings: Settings | None = None) -> None:
    """Export the canonical OpenRouter key into the process environment.

    The llmio OpenRouter provider reads ``OPENROUTER_API_KEY`` at
    construction time, so exporting it before any :class:`IntentParser`
    use ensures LLM calls use the canonical key from the config block.

    When *settings* is ``None`` the function is a no-op — the canonical
    config is not available.
    """
    if settings is None or settings.openrouter is None:
        return

    key = settings.openrouter.keys.get(COMPONENT_ALIAS)
    if key is None:
        return

    secret = key.get_secret_value()
    if not isinstance(secret, str):
        return  # guard against MagicMock in test environments

    # Unconditional assignment: the canonical block always wins over any
    # pre-existing environment value (no silent env fallback).
    os.environ["OPENROUTER_API_KEY"] = secret


def _setup_runtime_credentials(settings: Settings | None = None) -> None:
    """Initialise runtime LLM credentials before any llmio/SDK use.

    Exports the canonical Langfuse and OpenRouter credentials into the
    process environment and starts Langfuse tracing.  The deployed
    service entrypoint must invoke this before any :class:`IntentParser`
    (or other llmio/SDK) use — not only when :class:`CalendarAgent` is
    constructed.
    """
    _setup_tracing(settings)
    _setup_openrouter_key(settings)


logger = logging.getLogger(__name__)

_tracer = trace.get_tracer(__name__)

__all__ = [
    "_DISPATCH",
    "_OPERATION_NOUN",
    "_OPERATION_VERB",
    "AgentLogicError",
    "CalDavClient",
    "CalendarAgent",
    "CalendarEvent",
    "CalendarOperation",
    "Contact",
    "ContactOperation",
    "IntentParseError",
    "IntentParser",
    "ParsedIntent",
    "Task",
    "TaskOperation",
    "_render_reply",
    "_summarize_item",
]


class CalendarAgent:
    """Top-level agent that provides calendar/contact operations.

    Creates a :class:`CalDavClient` and :class:`IntentParser`.  The
    dispatch table (:func:`_dispatch`) maps parsed intents to CalDAV
    operations; callers can use it directly.

    Args:
        agent_id: Agent ID (default ``"calendar"``).
        root_settings: An existing :class:`Settings` instance.  When
            ``None`` (default), settings are loaded from the config
            file on construction.

    Raises:
        ValueError: If Radicale credentials are missing in the config file.
    """

    def __init__(
        self,
        agent_id: str = "calendar",
        root_settings: Settings | None = None,
    ) -> None:
        if root_settings is None:
            from robotsix_config import load_config

            from ..settings import Settings as _Settings

            settings = load_config(_Settings)
        else:
            settings = root_settings

        # -- Initialise runtime credentials from the canonical block ---
        _setup_runtime_credentials(settings)

        self._agent_id = agent_id

        url = settings.radicale_url
        username = settings.radicale_username
        password = settings.radicale_password.get_secret_value()

        if not url or not username or not password:
            _missing_credentials_msg = (
                "Radicale credentials are required. "
                "Provide radicale_url, radicale_username, and "
                "radicale_password in config/config.json."
            )
            raise ValueError(_missing_credentials_msg)

        self._caldav = CalDavClient(
            url,
            username,
            password,
            default_calendar=settings.radicale_default_calendar,
            timeout=settings.caldav_timeout,
        )

        self._parser = IntentParser(level=settings.llm_level)

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------

    def run(self, text: str) -> Any:
        """Parse a natural-language instruction and dispatch it.

        Args:
            text: Natural-language calendar/contact instruction.

        Returns:
            A dict with two keys: ``"reply"`` (the human-readable reply
            string rendered from the dispatch result) and ``"result"``
            (the raw structured result of the CalDAV operation, retained
            for programmatic consumers).

        Raises:
            IntentParseError: If the LLM cannot parse the instruction.
            NotFoundError: If a referenced calendar/event/contact/task
                does not exist.
            AuthError: If Radicale authentication or authorization fails.
            RateLimitError: If the server rate-limits the request (HTTP 429).
            ConflictError: If a concurrent modification causes an ETag
                mismatch.
            CalDAVError: For any other CalDAV protocol/transport error.
            AgentLogicError: If the parsed operation is unknown or a
                required parameter is missing.
        """
        parsed = self._parser.parse(text)
        result = self._dispatch(parsed)
        # Generic consumers (e.g. robotsix-chat) read the human-readable reply
        # via the "reply" key; the structured dispatch "result" is retained
        # for programmatic consumers. Without this, those consumers see an
        # empty reply and fall back to their default message.
        return {
            "reply": _render_reply(parsed.operation, result),
            "result": result,
        }

    # ------------------------------------------------------------------
    # dispatch
    # ------------------------------------------------------------------

    def _dispatch(self, parsed: ParsedIntent) -> Any:
        """Route a parsed intent to the appropriate CalDavClient method."""
        op = parsed.operation
        params: dict[str, Any] = parsed.params

        # Log only parameter names — values are raw model output derived
        # from the user's instruction and must never reach a log call.
        logger.debug("Dispatching operation=%r param_keys=%r", op, sorted(params))

        handler = _DISPATCH.get(op)
        if handler is None:
            raise AgentLogicError(
                f"Unknown operation: {op}",
            )

        with _tracer.start_as_current_span("agent.dispatch") as span:
            span.set_attribute("agent.operation", op)
            span.set_attribute("agent.agent_id", self._agent_id)
            return handler(self._caldav, params)

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    def __enter__(self) -> CalendarAgent:
        return self

    def __exit__(self, *args: Any) -> None:
        pass


# Re-export private symbols from submodules so that tests and other
# consumers can continue importing from ``robotsix_calendar.agent``.
from ._dispatch import _DISPATCH  # noqa: E402
from ._reply import (  # noqa: E402
    _OPERATION_NOUN,
    _OPERATION_VERB,
    _render_reply,
    _summarize_item,
)
