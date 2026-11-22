"""arXiv preprints through the arXiv query API (Atom feed)."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from webminisearch.config import SearchConfig
from webminisearch.identity import arxiv_id_from_url, normalize_doi
from webminisearch.models import SearchHit
from webminisearch.sources.base import SNIPPET_MAX_CHARS, Source, SourceError, clean_text, parse_year

_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
_TERM_RE = re.compile(r"[\w\-.]+", re.UNICODE)
_STOP_WORDS = frozenset(
    "a an and are as at be but by for if in into is it no not of on or such "
    "that the their then there these they this to was will with".split()
)
"""Lucene's English stop words. arXiv does not index them, so ``all:for`` in an
AND chain empties the result list (``attention is all you need`` found nothing)."""


def build_arxiv_query(query: str) -> str:
    """Translate free text into an arXiv ``search_query`` matching every term.

    Stop words are dropped, unless the query has nothing else.

    Args:
        query: Free-text query.

    Returns:
        A query such as ``all:retrieval AND all:augmented``.

    Raises:
        SourceError: When the query has no searchable term.
    """
    terms = _TERM_RE.findall(query)
    if not terms:
        raise SourceError("query has no searchable term for arXiv")
    terms = [t for t in terms if t.lower() not in _STOP_WORDS] or terms
    return " AND ".join(f"all:{term}" for term in terms)


def _text(entry: ET.Element, path: str) -> str:
    element = entry.find(path, _NS)
    return clean_text(element.text) if element is not None and element.text else ""


def parse_arxiv(body: bytes) -> list[SearchHit]:
    """Turn an arXiv Atom feed into hits.

    Args:
        body: Raw feed.

    Returns:
        Hits in feed order.

    Raises:
        SourceError: When the feed is malformed or reports a query error.
    """
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise SourceError(f"Invalid arXiv feed: {exc}") from exc
    hits: list[SearchHit] = []
    for entry in root.findall("atom:entry", _NS):
        entry_id = _text(entry, "atom:id")
        if "/api/errors" in entry_id:
            raise SourceError(f"arXiv API error: {_text(entry, 'atom:summary')}")
        arxiv_id = arxiv_id_from_url(entry_id)
        hits.append(SearchHit(
            title=_text(entry, "atom:title"),
            url=f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else entry_id,
            snippet=clean_text(_text(entry, "atom:summary"), SNIPPET_MAX_CHARS),
            doi=normalize_doi(_text(entry, "arxiv:doi")),
            arxiv_id=arxiv_id,
            authors=[_text(a, "atom:name") for a in entry.findall("atom:author", _NS)],
            year=parse_year(_text(entry, "atom:published")),
            venue=_text(entry, "arxiv:journal_ref") or "arXiv",
        ))
    return hits


class ArxivSource(Source):
    """arXiv preprints, ranked by relevance; arXiv asks for 3 s between requests."""

    name = "arxiv"
    kind = "academic"
    description = "arXiv preprints (arXiv query API)"
    upstream = "arxiv"
    min_interval = 3.0

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        body = self._get(
            "https://export.arxiv.org/api/query",
            {
                "search_query": build_arxiv_query(query), "max_results": max_results,
                "sortBy": "relevance", "sortOrder": "descending",
            },
            config,
        )
        return parse_arxiv(body)
