"""OpenAlex scholarly works through the OpenAlex API."""
from __future__ import annotations

from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.identity import normalize_doi
from webminisearch.models import SearchHit
from webminisearch.sources.base import Source
from webminisearch.text import (
    abstract_fields, clean_text, normalize_license, page_range, parse_count, parse_flag, parse_year, scalar_text,
)

_SELECT = (
    "id,doi,display_name,publication_year,primary_location,authorships,"
    "abstract_inverted_index,cited_by_count,type,biblio,open_access,best_oa_location"
)

_TYPES = {
    "article": "article", "review": "article", "letter": "article", "editorial": "article",
    "conference-paper": "conference-paper", "book-chapter": "chapter", "book": "book",
    "dissertation": "thesis", "preprint": "preprint", "report": "report", "standard": "standard", "dataset": "dataset",
}
"""OpenAlex work types and ours; older records type conference papers ``article``."""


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

    Titles and abstracts can carry HTML (``<i>E. coli</i>``), so both are cleaned as markup.

    Args:
        data: Decoded JSON.

    Returns:
        Hits in API order.
    """
    hits: list[SearchHit] = []
    for work in data.get("results") or []:
        location = work.get("primary_location") or {}
        source = location.get("source") or {}
        venue = source.get("display_name") or location.get("raw_source_name")
        best_oa = work.get("best_oa_location") or {}
        biblio = work.get("biblio") or {}
        free = best_oa.get("is_oa") is not False
        pdf_url = ((best_oa.get("pdf_url") or "").strip() or None) if free else None
        hits.append(SearchHit(
            title=clean_text(work.get("display_name")),
            url=location.get("landing_page_url") or work.get("doi") or work.get("id", ""),
            **abstract_fields(abstract_from_inverted_index(work.get("abstract_inverted_index"))),
            doi=normalize_doi(work.get("doi")),
            authors=[
                a["author"]["display_name"]
                for a in work.get("authorships") or []
                if (a.get("author") or {}).get("display_name")
            ],
            year=parse_year(work.get("publication_year")),
            venue=venue or None,
            citation_count=parse_count(work.get("cited_by_count")),
            pdf_url=pdf_url,
            open_access=bool(pdf_url) or parse_flag((work.get("open_access") or {}).get("is_oa")),
            license=normalize_license(best_oa.get("license")),
            publication_type=_TYPES.get(str(work.get("type") or "")),
            volume=scalar_text(biblio.get("volume")),
            issue=scalar_text(biblio.get("issue")),
            pages=page_range(biblio.get("first_page"), biblio.get("last_page")),
            publisher=scalar_text(source.get("host_organization_name")),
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
                "api_key": self.api_key(config),
            },
            config,
        )
        return parse_openalex(data)
