"""Text and value helpers shared by the sources and the BibTeX builder.

Sources report text in two forms: plain text, possibly with HTML entities
(arXiv, Semantic Scholar, MDN titles such as ``<use>``), and markup (HTML or
JATS, sometimes escaped once more). :func:`plain_text` keeps every character
of the first; :func:`clean_text` strips the tags of the second while keeping
the comparisons and generics it contains (``p &lt; 0.05``, ``List&lt;String&gt;``).
"""
from __future__ import annotations

import html
import re
from typing import Any

SNIPPET_MAX_CHARS = 500

_INLINE_TAGS = (
    r"span|b|i|em|strong|sup|sub|a|mark|u|code|tt|kbd|var|small|"
    r"jats:(?:italic|bold|sup|sub|sc|monospace|underline)|mml:\w+"
)
_BLOCK_TAGS = r"p|div|h[1-6]|li|ul|ol|pre|blockquote|title|jats:\w+"
_INLINE_NAME_RE = re.compile(rf"(?:{_INLINE_TAGS})", re.IGNORECASE)
# A real tag starts with a letter: "p < 0.05" and "HbA1c <7%" are left alone.
_TAG_RE = re.compile(r"</?[A-Za-z][\w:.-]*(?:\s[^<>]*)?/?>")
_INLINE_TAG_RE = re.compile(rf"</?(?:{_INLINE_TAGS})(?:\s[^<>]*)?/?>", re.IGNORECASE)
# Markup that reappears once entities are decoded (Crossref's "&lt;strong&gt;")
# is stripped only as a known tag closed by its own end tag, so decoded text
# such as "List<String>", "a <b and c> d" or "the <div> element" survives.
_ESCAPED_PAIR_RE = re.compile(
    rf"<({_INLINE_TAGS}|{_BLOCK_TAGS})(?:\s+[\w:.-]+\s*=\s*(?:\"[^\"]*\"|'[^']*'))*\s*>(.*?)</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_SPACE_RE = re.compile(r"\s+")
_TERM_RE = re.compile(r"[\w\-.]+", re.UNICODE)
_ABSTRACT_HEADING_RE = re.compile(r"^abstract\s*[:.\-]?\s+", re.IGNORECASE)

STOP_WORDS = frozenset(
    "a an and are as at be but by for if in into is it no not of on or such "
    "that the their then there these they this to was will with".split()
)
"""Lucene's English stop words, which Lucene-based APIs such as arXiv do not index."""


def single_line(text: str, max_chars: int | None = None) -> str:
    """Collapse whitespace and optionally clip, ending with an ellipsis.

    Args:
        text: Any text.
        max_chars: Clip to this many characters.

    Returns:
        Single-line text.
    """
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
    return single_line(html.unescape(value or ""), max_chars)


def clean_text(value: str | None, max_chars: int | None = None) -> str:
    """Strip markup, unescape entities and collapse whitespace.

    Tags are removed before entities are decoded, so an escaped ``&lt;`` in
    the text stays a ``<``. Some APIs escape their markup once more
    (``&lt;strong&gt;``): after decoding, a known HTML or JATS tag is
    removed too, but only together with its end tag. Inline tags vanish
    without a trace, so a highlighted word stays attached to its neighbours;
    block tags become a space. Use :func:`plain_text` for text that is not
    markup.

    Args:
        value: Text that may contain HTML or JATS tags.
        max_chars: Clip to this many characters, ending with an ellipsis.

    Returns:
        Plain single-line text.
    """
    text = html.unescape(_TAG_RE.sub(" ", _INLINE_TAG_RE.sub("", value or "")))
    while True:
        stripped = _ESCAPED_PAIR_RE.sub(_unwrap, text)
        if stripped == text:
            return single_line(text, max_chars)
        text = stripped


def _unwrap(match: re.Match[str]) -> str:
    inner = match.group(2)
    return inner if _INLINE_NAME_RE.fullmatch(match.group(1)) else f" {inner} "


def abstract_text(value: str | None, markup: bool = True) -> str:
    """Return a whole abstract as single-line text, without a leading "Abstract" heading.

    Crossref deposits the heading as ``<jats:title>Abstract</jats:title>``.

    Args:
        value: Abstract text.
        markup: Whether ``value`` is markup (cleaned with :func:`clean_text`)
            or plain text (:func:`plain_text`).

    Returns:
        The abstract, never clipped, or ``""``.
    """
    text = clean_text(value) if markup else plain_text(value)
    return _ABSTRACT_HEADING_RE.sub("", text)


def abstract_fields(value: str | None, markup: bool = True) -> dict[str, str]:
    """Return the ``abstract`` and ``snippet`` of a hit from one abstract.

    The snippet is the start of the same cleaned abstract, so both agree for
    every source.

    Args:
        value: Abstract text as the source reported it.
        markup: As in :func:`abstract_text`.

    Returns:
        ``{"abstract": ..., "snippet": ...}``, for ``SearchHit(**fields)``.
    """
    abstract = abstract_text(value, markup)
    return {"abstract": abstract, "snippet": single_line(abstract, SNIPPET_MAX_CHARS)}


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
    return single_line(f"[{header}] {body}" if header else body, SNIPPET_MAX_CHARS)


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
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and re.match(r"^\d{4}", value):
        return int(value[:4])
    return None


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


def parse_flag(value: Any) -> bool | None:
    """Read a yes/no flag given as a bool or as ``Y``/``N`` (Europe PMC).

    Args:
        value: A bool, or a string such as ``Y``, ``N``, ``true``, ``false``.

    Returns:
        The flag, or ``None`` when the source gave none.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return {"y": True, "yes": True, "true": True, "n": False, "no": False, "false": False}.get(
            value.strip().lower())
    return None


def scalar_text(value: Any) -> str | None:
    """Read a short bibliographic value, such as a volume, given as text or a number.

    Args:
        value: A string or an int.

    Returns:
        The value as single-line text, or ``None`` when it is empty or of another type.
    """
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return (plain_text(value) or None) if isinstance(value, str) else None


def page_range(first: Any, last: Any = None) -> str | None:
    """Join a first and a last page into ``45-67``.

    Args:
        first: The first page, as text or a number.
        last: The last page, when known.

    Returns:
        ``first-last``, ``first`` alone when the last page is missing or the
        same, or ``None`` without a first page.
    """
    start, end = scalar_text(first), scalar_text(last)
    if not start:
        return None
    return f"{start}-{end}" if end and end != start else start


_CC_URL_RE = re.compile(r"creativecommons\.org/(?:licenses/([a-z-]+)|publicdomain/(zero|mark))", re.IGNORECASE)
_CC_PARTS_RE = re.compile(r"by|nc|nd|sa")


def normalize_license(value: Any) -> str | None:
    """Reduce a licence to OpenAlex's form, such as ``cc-by-nc-nd``.

    Sources spell licences differently: ``CCBYNC`` (Semantic Scholar),
    ``cc by`` (Europe PMC), ``cc-by`` (OpenAlex), a Creative Commons URL
    (Crossref). Other names, such as ``publisher-specific-oa``, are kept in
    lowercase with hyphens.

    Args:
        value: The licence as the source reported it.

    Returns:
        The normalised licence, or ``None`` for an empty value or a URL that
        is not a Creative Commons licence (a publisher's terms of use).
    """
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().lower()
    if "://" in text or text.startswith("www."):
        match = _CC_URL_RE.search(text)
        if not match:
            return None
        if match.group(2):
            return "cc0" if match.group(2) == "zero" else "public-domain"
        text = "cc-" + match.group(1)
    compact = re.sub(r"[\s_-]+", "", text)
    if compact in ("cc0", "cczero"):
        return "cc0"
    if compact.startswith("cc") and len(compact) > 2:
        parts = _CC_PARTS_RE.findall(compact[2:])
        if "".join(parts) == compact[2:]:
            return "cc-" + "-".join(parts)
    return re.sub(r"[\s_]+", "-", text)


_CSL_DATE_KEYS = ("issued", "published-print", "published-online", "published")


def csl_year_month(record: dict) -> tuple[int | None, int | None]:
    """Read the publication year and month of a CSL or Crossref record.

    ``issued`` comes first, then the print, online and generic publication
    dates. A part that is not a number, or a month outside 1-12, is ignored.

    Args:
        record: A CSL-JSON object or a Crossref work.

    Returns:
        ``(year, month)``, either of them ``None`` when unknown.
    """
    for key in _CSL_DATE_KEYS:
        date = record.get(key)
        parts = date.get("date-parts") if isinstance(date, dict) else None
        first = parts[0] if isinstance(parts, list) and parts and isinstance(parts[0], list) else []
        try:
            year = int(first[0]) if first and first[0] is not None else None
            month = int(first[1]) if len(first) > 1 and first[1] is not None else None
        except (TypeError, ValueError):
            continue
        if year:
            return year, month if month and 1 <= month <= 12 else None
    return None, None
