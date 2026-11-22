"""Wikidata items through the MediaWiki full-text search, with their labels."""
from __future__ import annotations

from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.models import SearchHit
from webminisearch.sources.base import SNIPPET_MAX_CHARS, Source, SourceError, plain_text


def _first(terms: dict[str, Any], name: str) -> str:
    values = terms.get(name) or []
    return values[0] if values else ""


def parse_wikidata(data: Any) -> list[SearchHit]:
    """Turn a ``generator=search`` response with ``prop=entityterms`` into hits.

    The generator returns pages in no particular order, each with its search
    position in ``index``, so they are sorted back into ranking order. An item
    without a label in the requested language is titled by its id.

    Args:
        data: Decoded JSON (``formatversion=2``).

    Returns:
        Hits in search order.

    Raises:
        SourceError: When the API reports an error.
    """
    if isinstance(data, dict) and "error" in data:
        raise SourceError(f"Wikidata API error: {data['error'].get('info', data['error'])}")
    pages = sorted((data.get("query") or {}).get("pages", []), key=lambda p: p.get("index", 0))
    hits: list[SearchHit] = []
    for page in pages:
        item_id = page.get("title", "")
        terms = page.get("entityterms") or {}
        hits.append(SearchHit(
            title=plain_text(_first(terms, "label")) or item_id,
            url=f"https://www.wikidata.org/wiki/{item_id}",
            snippet=plain_text(_first(terms, "description"), SNIPPET_MAX_CHARS),
            venue="Wikidata",
        ))
    return hits


class WikidataSource(Source):
    """Wikidata items, labelled in the language set by ``wikipedia_language``.

    The full-text search matches labels, aliases and descriptions, so a
    descriptive query (``programming language Guido van Rossum``) finds the
    item; the label lookup API would only match names.
    """

    name = "wikidata"
    kind = "reference"
    description = "Wikidata items (MediaWiki search API)"
    upstream = "wikidata"
    default_weight = 0.5

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        data = self._get_json(
            "https://www.wikidata.org/w/api.php",
            {
                "action": "query", "generator": "search", "gsrsearch": query, "gsrlimit": max_results,
                "prop": "entityterms", "wbetterms": "label|description",
                "wbetlanguage": config.wikipedia_language, "format": "json", "formatversion": 2,
            },
            config,
        )
        return parse_wikidata(data)
