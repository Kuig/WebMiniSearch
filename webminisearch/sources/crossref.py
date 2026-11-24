"""Crossref DOI metadata through the Crossref REST API."""
from __future__ import annotations

from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.identity import normalize_doi
from webminisearch.models import SearchHit
from webminisearch.sources.base import Source
from webminisearch.text import abstract_fields, clean_text, csl_year_month, parse_count

_SELECT = "DOI,title,URL,container-title,author,issued,abstract,is-referenced-by-count"


def _author(author: dict) -> str:
    return " ".join(p for p in (author.get("given"), author.get("family")) if p) or author.get("name", "")


def parse_crossref(data: Any) -> list[SearchHit]:
    """Turn a ``/works?query=`` response into hits.

    Args:
        data: Decoded JSON.

    Returns:
        Hits in API order.
    """
    hits: list[SearchHit] = []
    for item in (data.get("message") or {}).get("items") or []:
        doi = normalize_doi(item.get("DOI"))
        titles = item.get("title") or []
        containers = item.get("container-title") or []
        hits.append(SearchHit(
            title=clean_text(titles[0]) if titles else (doi or ""),
            url=item.get("URL") or (f"https://doi.org/{doi}" if doi else ""),
            **abstract_fields(item.get("abstract")),
            doi=doi,
            authors=[name for name in (_author(a) for a in item.get("author") or []) if name],
            year=csl_year_month(item)[0],
            venue=clean_text(containers[0]) if containers else None,
            citation_count=parse_count(item.get("is-referenced-by-count")),
        ))
    return hits


class CrossrefSource(Source):
    """Crossref; its public pool allows one request per second, one at a time."""

    name = "crossref"
    kind = "academic"
    description = "Crossref DOI metadata (Crossref REST API)"
    upstream = "crossref"
    min_interval = 1.0

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        data = self._get_json(
            "https://api.crossref.org/works",
            {"query": query, "rows": max_results, "select": _SELECT},
            config,
        )
        return parse_crossref(data)
