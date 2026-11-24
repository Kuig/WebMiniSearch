"""Semantic Scholar papers through the Academic Graph API."""
from __future__ import annotations

from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.identity import normalize_arxiv_id, normalize_doi
from webminisearch.models import SearchHit
from webminisearch.sources.base import Source
from webminisearch.text import (
    abstract_fields, normalize_license, parse_count, parse_flag, parse_year, plain_text, scalar_text,
)

_FIELDS = (
    "title,url,abstract,year,venue,authors,externalIds,citationCount,"
    "openAccessPdf,isOpenAccess,publicationTypes,journal"
)

_TYPES = (
    ("Conference", "conference-paper"), ("BookSection", "chapter"), ("Book", "book"),
    ("JournalArticle", "article"), ("Review", "article"), ("MetaAnalysis", "article"),
    ("CaseReport", "article"), ("ClinicalTrial", "article"), ("Study", "article"),
    ("Editorial", "article"), ("LettersAndComments", "article"), ("Dataset", "dataset"),
)
"""Semantic Scholar's publication types, most specific first: a paper often lists
``JournalArticle`` next to ``Conference``."""


def _publication_type(types: object) -> str | None:
    listed = set(types) if isinstance(types, list) else set()
    return next((ours for theirs, ours in _TYPES if theirs in listed), None)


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
        pdf = paper.get("openAccessPdf") or {}
        journal = paper.get("journal") or {}
        if str(journal.get("name") or "").strip().lower() == "arxiv":
            journal = {}  # its "volume" is the arXiv id: abs/2005.11401
        # A closed paper comes with an empty URL and a disclaimer; its status says so too.
        closed = str(pdf.get("status") or "").upper() == "CLOSED"
        pdf_url = None if closed else (pdf.get("url") or "").strip() or None
        hits.append(SearchHit(
            title=plain_text(paper.get("title")),
            url=paper.get("url") or f"https://www.semanticscholar.org/paper/{paper_id}",
            **abstract_fields(paper.get("abstract"), markup=False),
            doi=normalize_doi(external.get("DOI")),
            arxiv_id=normalize_arxiv_id(external.get("ArXiv")),
            authors=[a.get("name", "") for a in paper.get("authors") or [] if a.get("name")],
            year=parse_year(paper.get("year")),
            venue=paper.get("venue") or None,
            citation_count=parse_count(paper.get("citationCount")),
            pdf_url=pdf_url,
            open_access=bool(pdf_url) or parse_flag(paper.get("isOpenAccess")),
            license=normalize_license(pdf.get("license")),
            publication_type=_publication_type(paper.get("publicationTypes")),
            volume=scalar_text(journal.get("volume")),
            pages=scalar_text(journal.get("pages")),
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
        key = self.api_key(config)
        headers = {"x-api-key": key} if key else None
        data = self._get_json(
            "https://api.semanticscholar.org/graph/v1/paper/search",
            {"query": query, "limit": max_results, "fields": _FIELDS},
            config,
            headers=headers,
        )
        return parse_semantic_scholar(data)
