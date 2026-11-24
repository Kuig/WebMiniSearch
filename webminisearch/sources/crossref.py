"""Crossref DOI metadata through the Crossref REST API."""
from __future__ import annotations

from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.identity import normalize_doi
from webminisearch.models import SearchHit
from webminisearch.sources.base import Source
from webminisearch.text import abstract_fields, clean_text, csl_year_month, normalize_license, parse_count, scalar_text

_SELECT = (
    "DOI,title,URL,container-title,author,issued,abstract,is-referenced-by-count,"
    "type,volume,issue,page,publisher,license"
)

_TYPES = {
    "journal-article": "article", "proceedings-article": "conference-paper",
    "book": "book", "monograph": "book", "edited-book": "book", "reference-book": "book",
    "book-chapter": "chapter", "book-section": "chapter", "book-part": "chapter",
    "dissertation": "thesis", "report": "report", "posted-content": "preprint",
    "dataset": "dataset", "standard": "standard",
}
"""Crossref work types and ours."""


def _author(author: dict) -> str:
    return " ".join(p for p in (author.get("given"), author.get("family")) if p) or author.get("name", "")


def _license(item: dict) -> str | None:
    """Return the first licence that names a known licence, the published version's first.

    Publishers' text-mining terms (``tdm`` URLs) name no licence and are skipped.
    """
    licenses = [lic for lic in item.get("license") or [] if isinstance(lic, dict)]
    licenses.sort(key=lambda lic: lic.get("content-version") != "vor")
    return next((name for name in (normalize_license(lic.get("URL")) for lic in licenses) if name), None)


def parse_crossref(data: Any) -> list[SearchHit]:
    """Turn a ``/works?query=`` response into hits.

    Crossref's ``link`` PDFs are left out: they are deposited for text mining
    and usually need a subscription.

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
            license=_license(item),
            publication_type=_TYPES.get(str(item.get("type") or "")),
            volume=scalar_text(item.get("volume")),
            issue=scalar_text(item.get("issue")),
            pages=scalar_text(item.get("page")),
            publisher=scalar_text(item.get("publisher")),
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
