"""Semantic Scholar papers through the Academic Graph API."""
from __future__ import annotations

from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.identity import normalize_arxiv_id, normalize_doi
from webminisearch.models import SearchHit
from webminisearch.sources.base import (
    SNIPPET_MAX_CHARS,
    Source,
    abstract_text,
    clean_text,
    parse_count,
    parse_year,
)

_FIELDS = "title,url,abstract,year,venue,authors,externalIds,citationCount"


def parse_semantic_scholar(data: Any) -> list[SearchHit]:
    """Turn a ``/paper/search`` response into hits.

    Args:
        data: Decoded JSON.

    Returns:
        Hits in API order.
    """
    hits: list[SearchHit] = []
    for paper in data.get("data") or []:
        external = paper.get("externalIds") or {}
        paper_id = paper.get("paperId", "")
        hits.append(SearchHit(
            title=clean_text(paper.get("title")),
            url=paper.get("url") or f"https://www.semanticscholar.org/paper/{paper_id}",
            snippet=clean_text(paper.get("abstract"), SNIPPET_MAX_CHARS),
            abstract=abstract_text(paper.get("abstract")),
            doi=normalize_doi(external.get("DOI")),
            arxiv_id=normalize_arxiv_id(external.get("ArXiv")),
            authors=[a.get("name", "") for a in paper.get("authors") or [] if a.get("name")],
            year=parse_year(paper.get("year")),
            venue=paper.get("venue") or None,
            citation_count=parse_count(paper.get("citationCount")),
        ))
    return hits


class SemanticScholarSource(Source):
    """Semantic Scholar; without a key requests share a public, often exhausted, rate limit.

    Semantic Scholar asks clients for at most one request per second and for
    retries with exponential backoff (1, 2, 4 s), keyed or not.
    """

    name = "semantic_scholar"
    kind = "academic"
    description = "Semantic Scholar papers (Academic Graph API)"
    upstream = "semantic_scholar"
    key_field = "semantic_scholar_api_key"
    min_interval = 1.0
    default_weight = 1.5
    min_retries = 3

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        headers = {"x-api-key": config.semantic_scholar_api_key} if config.semantic_scholar_api_key else None
        data = self._get_json(
            "https://api.semanticscholar.org/graph/v1/paper/search",
            {"query": query, "limit": max_results, "fields": _FIELDS},
            config,
            headers=headers,
        )
        return parse_semantic_scholar(data)
