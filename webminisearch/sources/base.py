"""Common interface of every search source."""
from __future__ import annotations

import html
import re
from abc import ABC, abstractmethod
from typing import Any

from webminisearch._net import USER_AGENT, HttpError, Throttle, get, get_json
from webminisearch.config import SearchConfig
from webminisearch.models import AiAnswer, SearchHit

SNIPPET_MAX_CHARS = 500
_INLINE_TAG_RE = re.compile(r"</?(?:span|b|i|em|strong|sup|sub|a|mark|u)(?:\s[^>]*)?>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
_TERM_RE = re.compile(r"[\w\-.]+", re.UNICODE)

STOP_WORDS = frozenset(
    "a an and are as at be but by for if in into is it no not of on or such "
    "that the their then there these they this to was will with".split()
)
"""Lucene's English stop words, which Lucene-based APIs such as arXiv do not index."""


class SourceError(RuntimeError):
    """A source could not produce a result list for a query."""


def _single_line(text: str, max_chars: int | None) -> str:
    text = _SPACE_RE.sub(" ", text).strip()
    if max_chars is not None and len(text) > max_chars:
        text = text[: max_chars - 1].rstrip() + "…"
    return text


def plain_text(value: str | None, max_chars: int | None = None) -> str:
    """Unescape entities and collapse whitespace in text that is not markup.

    Angle brackets are kept, so a title such as ``<use>`` survives.

    Args:
        value: Plain text, possibly with HTML entities.
        max_chars: Clip to this many characters, ending with an ellipsis.

    Returns:
        Single-line text.
    """
    return _single_line(html.unescape(value or ""), max_chars)


def clean_text(value: str | None, max_chars: int | None = None) -> str:
    """Strip markup, unescape entities and collapse whitespace.

    Entities are decoded before tags are removed, because some APIs return
    escaped markup (``&lt;b&gt;``). Inline tags vanish without a trace, so a
    highlighted word stays attached to its neighbours; block tags become a space.
    Use :func:`plain_text` for text that is not markup.

    Args:
        value: Text that may contain HTML or JATS tags.
        max_chars: Clip to this many characters, ending with an ellipsis.

    Returns:
        Plain single-line text.
    """
    return _single_line(_TAG_RE.sub(" ", _INLINE_TAG_RE.sub("", html.unescape(value or ""))), max_chars)


_ABSTRACT_HEADING_RE = re.compile(r"^abstract\s*[:.\-]?\s+", re.IGNORECASE)


def abstract_text(value: str | None) -> str:
    """Return a whole abstract as plain single-line text.

    Markup is stripped as :func:`clean_text` does, without clipping, and a
    leading "Abstract" heading (Crossref deposits ``<jats:title>Abstract</jats:title>``)
    is dropped.

    Args:
        value: Abstract text, possibly with HTML or JATS markup.

    Returns:
        The abstract, or ``""``.
    """
    return _ABSTRACT_HEADING_RE.sub("", clean_text(value))


def fact_snippet(facts: list[str], text: str | None) -> str:
    """Build a snippet that opens with short facts in brackets, then the text.

    Args:
        facts: Facts such as ``12 votes``; empty strings are skipped.
        text: The rest of the snippet, as plain text; strip markup first
            with :func:`clean_text`.

    Returns:
        ``[fact, fact] text``, clipped to :data:`SNIPPET_MAX_CHARS`; without
        facts, just the text.
    """
    header = ", ".join(f for f in facts if f)
    body = plain_text(text)
    return _single_line(f"[{header}] {body}" if header else body, SNIPPET_MAX_CHARS)


def query_words(query: str) -> list[str]:
    """Split free text into words, dropping punctuation and query syntax.

    Args:
        query: Free-text query.

    Returns:
        Words made of letters, digits, hyphens and dots, in query order.
    """
    return _TERM_RE.findall(query)


def query_terms(query: str) -> list[str]:
    """Return the words of a query worth matching one by one.

    Args:
        query: Free-text query.

    Returns:
        The words without :data:`STOP_WORDS`, or every word when the query
        has nothing else (``to be or not``).
    """
    words = query_words(query)
    return [w for w in words if w.lower() not in STOP_WORDS] or words


def parse_year(value: Any) -> int | None:
    """Read a four-digit year from an int or a date-like string.

    Args:
        value: An int year, or a string starting with ``YYYY``.

    Returns:
        The year, or ``None``.
    """
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and re.match(r"^\d{4}", value):
        return int(value[:4])
    return None


_CHALLENGE_MARKERS = (
    "captcha", "complete this challenge", "complete the following challenge",
    "unusual traffic", "are you a robot", "verifying your request", "bots use duckduckgo",
)


def raise_unreadable_page(page: str) -> None:
    """Explain why a scraped results page yielded no hits.

    A real web query practically never has zero hits, so an empty first page
    is either a bot challenge or a page layout the parser no longer knows.

    Args:
        page: The page body.

    Raises:
        SourceError: Always, naming the likely cause.
    """
    lowered = page.lower()
    if any(marker in lowered for marker in _CHALLENGE_MARKERS):
        raise SourceError("blocked by a bot challenge (captcha)")
    raise SourceError("no results could be read from the page (blocked, or the page layout changed)")


def parse_count(value: Any) -> int | None:
    """Read a non-negative count, such as a citation count.

    Args:
        value: An int, or a string of digits.

    Returns:
        The count, or ``None`` when the source gave none.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


class Source(ABC):
    """A search backend that turns a query into a ranked list of hits.

    Attributes:
        name: Name used to select the source.
        kind: ``web``, ``reference``, ``academic``, ``technical``, ``standards``
            or ``ai``; each kind is also a source group.
        description: One-line description.
        upstream: Where the results actually come from.
        key_field: :class:`SearchConfig` field holding the source's API key.
        key_required: Whether the source cannot work without that key.
        min_interval: Seconds between requests the source asks for.
        min_retries: Retries the source asks for, whatever ``max_retries`` says.
        keeps_all_results: Keep every hit even beyond ``max_results``, for
            sources whose hits are already paid for in full.
        default_weight: Fusion weight when ``source_weights`` does not set one.
        billed: Whether every query is a paid call.
        throttle: Spacing and serialisation of the requests to this source.
    """

    name: str
    kind: str
    description: str
    upstream: str
    key_field: str | None = None
    key_required: bool = False
    min_interval: float = 0.0
    min_retries: int = 0
    keeps_all_results: bool = False
    default_weight: float = 1.0
    billed: bool = False

    def __init__(self) -> None:
        self.throttle = Throttle(self.min_interval)

    def unavailable_reason(self) -> str | None:
        """Return why the source cannot be used, or ``None`` when it can."""
        return None

    @abstractmethod
    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        """Run one query.

        Args:
            query: The query text.
            max_results: Maximum number of hits to return.
            config: Search settings, API keys included.

        Returns:
            Hits in the source's own order; source, query and rank are filled
            in by the caller.

        Raises:
            SourceError: When the source refuses or fails the request.
        """

    def search_with_answer(
        self, query: str, max_results: int, config: SearchConfig
    ) -> tuple[list[SearchHit], AiAnswer | None]:
        """Run one query, also returning a written answer when the source produces one.

        Args:
            query: The query text.
            max_results: Maximum number of hits to return.
            config: Search settings, API keys included.

        Returns:
            The hits as :meth:`search` returns them, and the answer or ``None``.
        """
        return self.search(query, max_results, config), None

    def retries(self, config: SearchConfig) -> int:
        """Return the retries to use: the configured ones, but never fewer than the source requires."""
        return max(config.max_retries, self.min_retries)

    def _get_json(self, url: str, params: dict[str, Any], config: SearchConfig,
                  headers: dict[str, str] | None = None) -> Any:
        try:
            return get_json(url, params, headers=headers, timeout=config.timeout,
                            max_retries=self.retries(config))
        except HttpError as exc:
            raise SourceError(str(exc)) from exc

    def _get(self, url: str, params: dict[str, Any], config: SearchConfig,
             user_agent: str = USER_AGENT) -> bytes:
        try:
            return get(url, params, timeout=config.timeout, max_retries=self.retries(config),
                       user_agent=user_agent)
        except HttpError as exc:
            raise SourceError(str(exc)) from exc
