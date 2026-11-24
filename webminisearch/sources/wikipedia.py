"""Wikipedia full-text search through the MediaWiki API."""
from __future__ import annotations

import urllib.parse
from abc import abstractmethod
from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.models import SearchHit
from webminisearch.sources.base import Source, SourceError
from webminisearch.text import SNIPPET_MAX_CHARS, clean_text


def raise_mediawiki_error(data: dict[str, Any], venue: str) -> None:
    """Raise the error a MediaWiki API reports in its answer, if any.

    Args:
        data: Decoded JSON of any MediaWiki API call.
        venue: Name of the site, for the message.

    Raises:
        SourceError: When the answer holds an ``error`` object.
    """
    error = data.get("error")
    if error:
        info = error.get("info", error) if isinstance(error, dict) else error
        raise SourceError(f"{venue} API error: {info}")


def parse_mediawiki_search(data: Any, site: str, venue: str) -> list[SearchHit]:
    """Turn a MediaWiki ``list=search`` response into hits.

    Args:
        data: Decoded JSON (``formatversion=2``).
        site: Host the response came from, such as ``en.wikipedia.org``.
        venue: Name shown as the hits' venue.

    Returns:
        Hits in API order.

    Raises:
        SourceError: When the API reports an error.
    """
    raise_mediawiki_error(data, venue)
    hits: list[SearchHit] = []
    for item in (data.get("query") or {}).get("search") or []:
        title = item.get("title", "")
        path = urllib.parse.quote(title.replace(" ", "_"), safe="/:()_,'-")
        hits.append(SearchHit(
            title=title,
            url=f"https://{site}/wiki/{path}",
            snippet=clean_text(item.get("snippet"), SNIPPET_MAX_CHARS),
            venue=venue,
        ))
    return hits


class MediaWikiSource(Source):
    """Full-text search on a MediaWiki site, in the language set by ``wikimedia_language``.

    Attributes:
        venue: Name shown as the hits' venue.
    """

    venue: str

    @abstractmethod
    def site(self, config: SearchConfig) -> str:
        """Return the host to query, such as ``en.wikipedia.org``."""

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        site = self.site(config)
        data = self._get_json(
            f"https://{site}/w/api.php",
            {
                "action": "query", "list": "search", "srsearch": query, "srlimit": max_results,
                "srprop": "snippet", "format": "json", "formatversion": 2,
            },
            config,
        )
        return parse_mediawiki_search(data, site, self.venue)


class WikipediaSource(MediaWikiSource):
    """Wikipedia articles."""

    name = "wikipedia"
    kind = "reference"
    description = "Wikipedia articles (MediaWiki search API)"
    upstream = "wikipedia"
    venue = "Wikipedia"
    default_weight = 0.5

    def site(self, config: SearchConfig) -> str:
        return f"{config.wikimedia_language}.wikipedia.org"
