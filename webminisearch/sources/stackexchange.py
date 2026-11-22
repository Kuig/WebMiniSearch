"""Stack Exchange questions through the Stack Exchange API."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.models import SearchHit
from webminisearch.sources.base import Source, SourceError, clean_text, fact_snippet, parse_count, plain_text


def _year(timestamp: Any) -> int | None:
    if isinstance(timestamp, bool) or not isinstance(timestamp, int) or timestamp <= 0:
        return None
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).year


def parse_stackexchange(data: Any, site: str) -> list[SearchHit]:
    """Turn a ``/search/advanced`` response into hits.

    The snippet opens with the question's votes and answers, then its body.

    Args:
        data: Decoded JSON, requested with the ``withbody`` filter.
        site: Site the response came from, shown as the venue.

    Returns:
        Hits in API order.

    Raises:
        SourceError: When the API reports an error.
    """
    if isinstance(data, dict) and "error_id" in data:
        raise SourceError(f"Stack Exchange API error {data['error_id']}: {data.get('error_message', '')}")
    hits: list[SearchHit] = []
    for item in data.get("items") or []:
        votes = item.get("score")
        answers = parse_count(item.get("answer_count"))
        facts = [
            f"{votes} votes" if isinstance(votes, int) and not isinstance(votes, bool) else "",
            f"{answers} answers" if answers is not None else "",
            "answered" if item.get("is_answered") else "",
        ]
        hits.append(SearchHit(
            title=plain_text(item.get("title")),
            url=item.get("link", ""),
            snippet=fact_snippet(facts, clean_text(item.get("body"))),
            year=_year(item.get("creation_date")),
            venue=site,
        ))
    return hits


class StackExchangeSource(Source):
    """Questions on one Stack Exchange site, set by ``stackexchange_site``.

    Without a key the API allows 300 requests a day per IP address; a free
    app key raises that to 10,000. When a response asks the client to back
    off, the search sleeps that many seconds before returning; it runs inside
    the source's throttle, so the next request to the site waits too.
    """

    name = "stackexchange"
    kind = "technical"
    description = "Stack Exchange questions (Stack Exchange API)"
    upstream = "stackexchange"
    key_field = "stackexchange_api_key"
    min_interval = 0.5

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        data = self._get_json(
            "https://api.stackexchange.com/2.3/search/advanced",
            {
                "q": query, "site": config.stackexchange_site, "order": "desc", "sort": "relevance",
                "pagesize": max_results, "filter": "withbody", "key": config.stackexchange_api_key,
            },
            config,
        )
        hits = parse_stackexchange(data, config.stackexchange_site)
        backoff = parse_count(data.get("backoff"))
        if backoff:
            time.sleep(backoff)
        return hits
