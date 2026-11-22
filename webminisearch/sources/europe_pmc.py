"""Europe PMC life-science literature through the Europe PMC REST API."""
from __future__ import annotations

from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.identity import normalize_doi
from webminisearch.models import SearchHit
from webminisearch.sources.base import SNIPPET_MAX_CHARS, Source, clean_text, parse_count, parse_year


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
        hits.append(SearchHit(
            title=clean_text(item.get("title")),
            url=_url(item, doi),
            snippet=clean_text(item.get("abstractText"), SNIPPET_MAX_CHARS),
            doi=doi,
            authors=[a["fullName"] for a in authors if a.get("fullName")],
            year=parse_year(item.get("pubYear") or item.get("firstPublicationDate")),
            venue=_venue(item),
            citation_count=parse_count(item.get("citedByCount")),
        ))
    return hits


class EuropePmcSource(Source):
    """Europe PMC: PubMed, PMC full texts, preprints and patents in life sciences."""

    name = "europe_pmc"
    kind = "academic"
    description = "Europe PMC life-science literature (Europe PMC REST API)"
    upstream = "europe_pmc"
    default_weight = 0.75

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        data = self._get_json(
            "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
            {"query": query, "format": "json", "pageSize": max_results, "resultType": "core"},
            config,
        )
        return parse_europe_pmc(data)
