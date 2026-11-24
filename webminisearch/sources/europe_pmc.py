"""Europe PMC life-science literature through the Europe PMC REST API."""
from __future__ import annotations

from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.identity import normalize_doi
from webminisearch.models import SearchHit
from webminisearch.sources.base import Source, SourceError, collect_unique
from webminisearch.text import (
    abstract_fields, clean_text, normalize_license, parse_count, parse_flag, parse_year, query_terms, query_words,
    scalar_text,
)

_SEARCH_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
_FREE_CODES = frozenset({"OA", "F"})
"""``fullTextUrl`` availability codes of a copy anyone can read: open access, free."""
_PREFERRED_SITE = "Europe_PMC"

_TYPES = (
    ("preprint", "preprint"), ("book chapter", "chapter"), ("chapter", "chapter"), ("book", "book"),
    ("dissertation", "thesis"), ("thesis", "thesis"), ("technical report", "report"), ("report", "report"),
    ("dataset", "dataset"),
    ("journal article", "article"), ("research-article", "article"), ("review-article", "article"),
    ("review", "article"), ("systematic review", "article"), ("meta-analysis", "article"),
    ("case reports", "article"), ("letter", "article"), ("editorial", "article"), ("comment", "article"),
)
"""Europe PMC publication types, lowercase, and ours; the first one an article lists wins."""


def build_europe_pmc_query(query: str) -> str:
    """Translate free text into a Europe PMC query over title, abstract and authors.

    Every term must appear in the title or abstract, or name an author, so
    a full-text mention is not enough and an author name can be mixed with
    title words (``jumper alphafold``). Terms are quoted, so hyphens and dots
    stay literal.

    Args:
        query: Free-text query.

    Returns:
        A query such as ``(TITLE_ABS:"gut" OR AUTH:"gut") AND (TITLE_ABS:"depression" OR AUTH:"depression")``.

    Raises:
        SourceError: When the query has no searchable term.
    """
    terms = query_terms(query)
    if not terms:
        raise SourceError("query has no searchable term for Europe PMC")
    return " AND ".join(f'(TITLE_ABS:"{term}" OR AUTH:"{term}")' for term in terms)


def build_europe_pmc_title_query(query: str) -> str | None:
    """Return a title-phrase query, or ``None`` for a query of fewer than two words.

    Args:
        query: Free-text query.

    Returns:
        A query such as ``TITLE:"gut microbiome and depression"``.
    """
    words = query_words(query)
    return f'TITLE:"{" ".join(words)}"' if len(words) >= 2 else None


def _url(item: dict, doi: str | None) -> str:
    if doi:
        return f"https://doi.org/{doi}"
    if item.get("pmcid"):
        return f"https://europepmc.org/article/PMC/{item['pmcid']}"
    if item.get("pmid"):
        return f"https://europepmc.org/article/MED/{item['pmid']}"
    return f"https://europepmc.org/article/{item.get('source', '')}/{item.get('id', '')}"


def _venue(item: dict) -> str | None:
    journal = ((item.get("journalInfo") or {}).get("journal") or {}).get("title")
    return journal or item.get("journalTitle") or (item.get("bookOrReportDetails") or {}).get("publisher")


def _publication_type(item: dict) -> str | None:
    if item.get("source") == "PPR":
        return "preprint"
    listed = (item.get("pubTypeList") or {}).get("pubType") or []
    names = {t.strip().lower() for t in listed if isinstance(t, str)}
    return next((ours for theirs, ours in _TYPES if theirs in names), None)


def _free_pdf(item: dict) -> str | None:
    """Return a PDF anyone can read, Europe PMC's own copy first."""
    links = [
        link for link in (item.get("fullTextUrlList") or {}).get("fullTextUrl") or []
        if isinstance(link, dict) and link.get("documentStyle") == "pdf"
        and link.get("availabilityCode") in _FREE_CODES and link.get("url")
    ]
    links.sort(key=lambda link: link.get("site") != _PREFERRED_SITE)
    return links[0]["url"] if links else None


def _author(author: dict) -> str:
    """Return ``Given Family``; Europe PMC's ``fullName`` (``Dil C``) only when the parts are missing."""
    first, last = (author.get("firstName") or "").strip(), (author.get("lastName") or "").strip()
    if first and last:
        return f"{first} {last}"
    return (author.get("fullName") or author.get("collectiveName") or last or "").strip()


def parse_europe_pmc(data: Any) -> list[SearchHit]:
    """Turn a ``search`` response (``resultType=core``) into hits.

    Args:
        data: Decoded JSON.

    Returns:
        Hits in API order.
    """
    hits: list[SearchHit] = []
    for item in (data.get("resultList") or {}).get("result") or []:
        doi = normalize_doi(item.get("doi"))
        authors = ((item.get("authorList") or {}).get("author")) or []
        journal = item.get("journalInfo") or {}
        pdf_url = _free_pdf(item)
        hits.append(SearchHit(
            title=clean_text(item.get("title")),
            url=_url(item, doi),
            **abstract_fields(item.get("abstractText")),
            doi=doi,
            authors=[name for name in (_author(a) for a in authors if isinstance(a, dict)) if name],
            year=parse_year(item.get("pubYear") or item.get("firstPublicationDate")),
            venue=_venue(item),
            citation_count=parse_count(item.get("citedByCount")),
            pdf_url=pdf_url,
            open_access=bool(pdf_url) or parse_flag(item.get("isOpenAccess")),
            license=normalize_license(item.get("license")),
            publication_type=_publication_type(item),
            volume=scalar_text(journal.get("volume")),
            issue=scalar_text(journal.get("issue")),
            pages=scalar_text(item.get("pageInfo")),
            publisher=scalar_text((item.get("bookOrReportDetails") or {}).get("publisher")),
        ))
    return hits


class EuropePmcSource(Source):
    """Europe PMC: PubMed, PMC full texts, preprints and patents in life sciences.

    The API lists matches newest first, so a known paper would sink below
    this year's articles. A query of two or more words therefore makes two
    requests: the title phrase first, then every term in title, abstract or
    authors; the phrase hits lead the list.
    """

    name = "europe_pmc"
    kind = "academic"
    description = "Europe PMC life-science literature (Europe PMC REST API)"
    upstream = "europe_pmc"
    default_weight = 0.75

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        requests = (build_europe_pmc_title_query(query), build_europe_pmc_query(query))
        return collect_unique((self._fetch(request, max_results, config) for request in requests if request),
                              max_results)

    def _fetch(self, request: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        data = self._get_json(
            _SEARCH_URL,
            {"query": request, "format": "json", "pageSize": max_results, "resultType": "core"},
            config,
        )
        return parse_europe_pmc(data)
