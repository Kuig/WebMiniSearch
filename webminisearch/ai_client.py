"""Process set-up for the AI client, and the Gemini model list."""
from __future__ import annotations

import logging

from webminisearch.logger import log_error, log_info, log_warning

_AI_LOGGER = "unified_ai_client"
_AI_CONFIG_LOGGER = "unified_ai_client.config"
_prepared = False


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


def quiet_client_config() -> None:
    """Keep only the errors of the AI client's configuration logger.

    ``secrets.json`` also holds the Semantic Scholar and OpenAlex keys, which
    the client reports as unread on every call. Only that logger's level is
    changed, so a library caller's own logging set-up is left alone.
    """
    logging.getLogger(_AI_CONFIG_LOGGER).setLevel(logging.ERROR)


def prepare_ai_process() -> None:
    """Silence the provider SDKs and show the AI client's warnings, once per process.

    Called by the CLI and the GUI, which own their process; a library caller
    gets only :func:`quiet_client_config`, applied by the AI source itself.
    """
    global _prepared
    if _prepared:
        return
    from unified_ai_client import silence_sdks

    silence_sdks()
    client_logger = logging.getLogger(_AI_LOGGER)
    client_logger.addHandler(_LogBridge())
    client_logger.setLevel(logging.WARNING)
    client_logger.propagate = False
    quiet_client_config()
    _prepared = True


def list_google_models() -> list[str]:
    """List the Gemini models the Google key can use to generate text.

    Embedding-only models and models without ``generateContent`` are left out;
    a model whose capabilities the listing does not report is kept, since
    unknown is not unsupported. Listing models is not a billed call.

    Returns:
        Model ids, sorted and unique, in the form ``call_ai()`` accepts.

    Raises:
        ValueError: If no Google API key is set.
        Exception: Whatever the provider raises; errors are not swallowed,
            since an empty list would look like an account without models.
    """
    from unified_ai_client import list_models

    return sorted({
        model.id for model in list_models("google")
        if model.file_types is not None or model.embeddings is None
    })
