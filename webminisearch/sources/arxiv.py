"""arXiv preprints through the arXiv query API (Atom feed)."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from webminisearch.config import SearchConfig
from webminisearch.identity import arxiv_id_from_url, arxiv_pdf_url, normalize_doi
from webminisearch.models import SearchHit
from webminisearch.sources.base import Source, SourceError
from webminisearch.text import abstract_fields, parse_year, plain_text, query_terms

_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


def build_arxiv_query(query: str) -> str:
    """Translate free text into an arXiv ``search_query`` matching every term.

    Stop words are dropped (see :func:`query_terms`): arXiv does not index
    them, so ``all:for`` in the AND chain would empty the list.

    Args:
        query: Free-text query.

    Returns:
        A query such as ``all:retrieval AND all:augmented``.

    Raises:
        SourceError: When the query has no searchable term.
    """
    terms = query_terms(query)
    if not terms:
        raise SourceError("query has no searchable term for arXiv")
    return " AND ".join(f"all:{term}" for term in terms)


def _text(entry: ET.Element, path: str) -> str:
    """Return an element's text; the feed is plain text (LaTeX included), not markup."""
    element = entry.find(path, _NS)
    return plain_text(element.text) if element is not None and element.text else ""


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
        summary = _text(entry, "atom:summary")
        if "/api/errors" in entry_id:
            raise SourceError(f"arXiv API error: {summary}")
        arxiv_id = arxiv_id_from_url(entry_id)
        hits.append(SearchHit(
            title=_text(entry, "atom:title"),
            url=f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else entry_id,
            **abstract_fields(summary, markup=False),
            doi=normalize_doi(_text(entry, "arxiv:doi")),
            arxiv_id=arxiv_id,
            authors=[_text(a, "atom:name") for a in entry.findall("atom:author", _NS)],
            year=parse_year(_text(entry, "atom:published")),
            venue=_text(entry, "arxiv:journal_ref") or "arXiv",
            # The feed links a versioned PDF; the versionless one follows the abstract URL.
            pdf_url=arxiv_pdf_url(arxiv_id),
            open_access=True,
            publication_type="preprint",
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
