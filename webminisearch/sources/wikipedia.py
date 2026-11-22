"""Wikipedia full-text search through the MediaWiki API."""
from __future__ import annotations

import urllib.parse
from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.models import SearchHit
from webminisearch.sources.base import SNIPPET_MAX_CHARS, Source, SourceError, clean_text


def parse_wikipedia(data: Any, language: str) -> list[SearchHit]:
    """Turn a ``list=search`` response into hits.

    Args:
        data: Decoded JSON (``formatversion=2``).
        language: Language edition the response came from.

    Returns:
        Hits in API order.
    """
    if isinstance(data, dict) and "error" in data:
        raise SourceError(f"Wikipedia API error: {data['error'].get('info', data['error'])}")
    hits: list[SearchHit] = []
    for item in (data.get("query") or {}).get("search", []):
        title = item.get("title", "")
        path = urllib.parse.quote(title.replace(" ", "_"), safe="/:()_,'-")
        hits.append(SearchHit(
            title=title,
            url=f"https://{language}.wikipedia.org/wiki/{path}",
            snippet=clean_text(item.get("snippet"), SNIPPET_MAX_CHARS),
            venue="Wikipedia",
        ))
    return hits


class WikipediaSource(Source):
    """Wikipedia articles, in the language edition set by ``wikipedia_language``."""

    name = "wikipedia"
    kind = "encyclopedia"
    description = "Wikipedia articles (MediaWiki search API)"
    upstream = "wikipedia"
    default_weight = 0.5

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        language = config.wikipedia_language
        data = self._get_json(
            f"https://{language}.wikipedia.org/w/api.php",
            {
                "action": "query", "list": "search", "srsearch": query, "srlimit": max_results,
                "srprop": "snippet", "format": "json", "formatversion": 2,
            },
            config,
        )
        return parse_wikipedia(data, language)
