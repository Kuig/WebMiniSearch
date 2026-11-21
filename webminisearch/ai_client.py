"""Process set-up and provider registration for the AI client."""
from __future__ import annotations

import logging

from webminisearch.config import SearchConfig
from webminisearch.logger import log_error, log_info, log_warning

_AI_LOGGER = "unified_ai_client"
_AI_CONFIG_LOGGER = "unified_ai_client.config"
_prepared = False
_applied: tuple | None = None


class _LogBridge(logging.Handler):
    """Route the AI client's logging records into the selected log backend."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = f"{record.name}: {record.getMessage()}"
            if record.levelno >= logging.ERROR:
                log_error(msg)
            elif record.levelno >= logging.WARNING:
                log_warning(msg)
            else:
                log_info(msg)
        except Exception:
            self.handleError(record)


def prepare_ai_process() -> None:
    """Silence the provider SDKs and show the AI client's warnings, once per process."""
    global _prepared
    if _prepared:
        return
    from unified_ai_client import silence_sdks

    silence_sdks()
    client_logger = logging.getLogger(_AI_LOGGER)
    client_logger.addHandler(_LogBridge())
    client_logger.setLevel(logging.WARNING)
    client_logger.propagate = False
    # secrets.json also holds the Semantic Scholar and OpenAlex keys, which the
    # client reports as unread on every call; only its errors matter here.
    logging.getLogger(_AI_CONFIG_LOGGER).setLevel(logging.ERROR)
    _prepared = True


def apply_to_client(config: SearchConfig) -> None:
    """Register the Google provider settings with the AI client, at most once per distinct value.

    Args:
        config: Settings holding the Google AI timeout.
    """
    global _applied
    settings = (config.google_ai_timeout,)
    if settings == _applied:
        return
    from unified_ai_client import configure_provider

    configure_provider("google", timeout=config.google_ai_timeout)
    _applied = settings
