"""IETF RFCs through the Datatracker API."""
from __future__ import annotations

import re
from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.models import SearchHit
from webminisearch.sources.base import SNIPPET_MAX_CHARS, Source, SourceError, parse_count, plain_text, query_words

_SEARCH_URL = "https://datatracker.ietf.org/api/v1/doc/document/"
_PAGE_SIZE = 100
_FIELDS = (("title__icontains", "title"), ("abstract__icontains", "abstract"))


def build_rfc_phrase(query: str) -> str:
    """Return the phrase the Datatracker matches, the query's words joined by spaces.

    Args:
        query: Free-text query.

    Returns:
        The phrase.

    Raises:
        SourceError: When the query has no words.
    """
    phrase = " ".join(query_words(query))
    if not phrase:
        raise SourceError(f"no searchable words in query {query!r}")
    return phrase


def phrase_pattern(phrase: str) -> re.Pattern[str]:
    """Return a case-insensitive pattern matching the phrase as whole words.

    The Datatracker matches substrings, so ``QUIC`` also finds ``Quick-Start``;
    this pattern keeps only the real matches.

    Args:
        phrase: Words separated by single spaces.

    Returns:
        The compiled pattern; any whitespace may separate the words.
    """
    words = r"\s+".join(re.escape(w) for w in phrase.split())
    return re.compile(rf"(?<!\w){words}(?!\w)", re.IGNORECASE)


def parse_ietf_rfc(data: Any) -> list[SearchHit]:
    """Turn a Datatracker document list into hits.

    Every RFC has a DOI (``10.17487/rfcNNNN``), so the same RFC found by
    Crossref or OpenAlex merges with it.

    Args:
        data: Decoded JSON.

    Returns:
        Hits in API order.
    """
    hits: list[SearchHit] = []
    for doc in data.get("objects") or []:
        number = parse_count(doc.get("rfc_number"))
        if number is None:
            continue
        hits.append(SearchHit(
            title=f"RFC {number}: {plain_text(doc.get('title'))}",
            url=f"https://www.rfc-editor.org/rfc/rfc{number}",
            snippet=plain_text(doc.get("abstract"), SNIPPET_MAX_CHARS),
            abstract=plain_text(doc.get("abstract")),
            doi=f"10.17487/rfc{number}",
            venue="IETF RFC",
        ))
    return hits


def select_rfcs(data: Any, field: str, pattern: re.Pattern[str]) -> list[dict[str, Any]]:
    """Keep the documents whose field matches the phrase, in RFC number order.

    Args:
        data: Decoded JSON document list.
        field: ``title`` or ``abstract``.
        pattern: The phrase pattern from :func:`phrase_pattern`.

    Returns:
        The matching documents, lowest RFC number first.
    """
    docs = [d for d in data.get("objects") or [] if pattern.search(d.get(field) or "")]
    return sorted(docs, key=lambda d: parse_count(d.get("rfc_number")) or 0)


class IetfRfcSource(Source):
    """IETF RFCs whose title, or failing that abstract, contains the query as a phrase.

    The Datatracker API matches substrings and cannot rank by relevance. The
    source therefore fetches up to 100 substring matches, keeps those holding
    the phrase as whole words, and lists them oldest RFC first, so the base
    specification (RFC 6749 for ``OAuth 2.0``) leads its extensions. Title
    matches come first; the abstract is searched only when the titles leave
    room in the list.
    """

    name = "ietf_rfc"
    kind = "standards"
    description = "IETF RFCs (Datatracker API)"
    upstream = "ietf"
    default_weight = 1.25
    min_interval = 0.5

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        phrase = build_rfc_phrase(query)
        pattern = phrase_pattern(phrase)
        hits: list[SearchHit] = []
        seen: set[str] = set()
        for filter_name, field in _FIELDS:
            data = self._get_json(
                _SEARCH_URL,
                {"type": "rfc", filter_name: phrase, "order_by": "id", "limit": _PAGE_SIZE, "format": "json"},
                config,
            )
            for hit in parse_ietf_rfc({"objects": select_rfcs(data, field, pattern)}):
                if hit.url not in seen:
                    seen.add(hit.url)
                    hits.append(hit)
            if len(hits) >= max_results:
                break
        return hits[:max_results]
