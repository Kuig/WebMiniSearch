"""MDN Web Docs pages through the site's own search API."""
from __future__ import annotations

from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.models import SearchHit
from webminisearch.sources.base import Source, SourceError
from webminisearch.text import SNIPPET_MAX_CHARS, plain_text

SITE = "https://developer.mozilla.org"


def parse_mdn(data: Any) -> list[SearchHit]:
    """Turn a ``/api/v1/search`` response into hits.

    Args:
        data: Decoded JSON.

    Returns:
        Hits in API order.

    Raises:
        SourceError: When the response has no document list, which means the
            undocumented API changed.
    """
    if not isinstance(data, dict) or not isinstance(data.get("documents"), list):
        raise SourceError("unexpected MDN search response: no document list (the API may have changed)")
    return [
        SearchHit(
            title=plain_text(doc.get("title")),
            url=f"{SITE}{doc.get('mdn_url', '')}",
            snippet=plain_text(doc.get("summary"), SNIPPET_MAX_CHARS),
            venue="MDN Web Docs",
        )
        for doc in data["documents"]
    ]


class MdnSource(Source):
    """MDN Web Docs in English: web APIs, HTML, CSS, JavaScript and HTTP.

    The search API is the one the MDN site uses itself; it is not documented
    as a public API, so a change in its format surfaces as a failure.
    """

    name = "mdn"
    kind = "technical"
    description = "MDN Web Docs pages (MDN site search)"
    upstream = "mdn"

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        data = self._get_json(
            f"{SITE}/api/v1/search",
            {"q": query, "locale": "en-US", "size": max_results},
            config,
        )
        return parse_mdn(data)
