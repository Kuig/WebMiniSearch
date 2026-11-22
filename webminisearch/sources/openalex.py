"""OpenAlex scholarly works through the OpenAlex API."""
from __future__ import annotations

from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.identity import normalize_doi
from webminisearch.models import SearchHit
from webminisearch.sources.base import (
    SNIPPET_MAX_CHARS,
    Source,
    abstract_text,
    clean_text,
    parse_count,
    parse_year,
)

_SELECT = (
    "id,doi,display_name,publication_year,primary_location,authorships,"
    "abstract_inverted_index,cited_by_count"
)


def abstract_from_inverted_index(index: dict[str, list[int]] | None) -> str:
    """Rebuild an abstract from OpenAlex's word-to-positions index.

    Args:
        index: Mapping from each word to the positions it occupies.

    Returns:
        The abstract text, or ``""``.
    """
    if not index:
        return ""
    positions = {pos: word for word, places in index.items() for pos in places}
    return " ".join(positions[pos] for pos in sorted(positions))


def parse_openalex(data: Any) -> list[SearchHit]:
    """Turn a ``/works?search=`` response into hits.

    Args:
        data: Decoded JSON.

    Returns:
        Hits in API order.
    """
    hits: list[SearchHit] = []
    for work in data.get("results") or []:
        location = work.get("primary_location") or {}
        venue = (location.get("source") or {}).get("display_name") or location.get("raw_source_name")
        abstract = abstract_text(abstract_from_inverted_index(work.get("abstract_inverted_index")))
        hits.append(SearchHit(
            title=clean_text(work.get("display_name")),
            url=location.get("landing_page_url") or work.get("doi") or work.get("id", ""),
            snippet=clean_text(abstract, SNIPPET_MAX_CHARS),
            abstract=abstract,
            doi=normalize_doi(work.get("doi")),
            authors=[
                a["author"]["display_name"]
                for a in work.get("authorships") or []
                if (a.get("author") or {}).get("display_name")
            ],
            year=parse_year(work.get("publication_year")),
            venue=venue or None,
            citation_count=parse_count(work.get("cited_by_count")),
        ))
    return hits


class OpenAlexSource(Source):
    """OpenAlex; works without a key on a small daily allowance, a free key raises it."""

    name = "openalex"
    kind = "academic"
    description = "OpenAlex scholarly works (OpenAlex API)"
    upstream = "openalex"
    key_field = "openalex_api_key"
    default_weight = 1.5

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        data = self._get_json(
            "https://api.openalex.org/works",
            {
                "search": query, "per-page": max_results, "select": _SELECT,
                "api_key": config.openalex_api_key,
            },
            config,
        )
        return parse_openalex(data)
