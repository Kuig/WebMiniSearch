"""Hacker News stories through the Algolia search API."""
from __future__ import annotations

from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.models import SearchHit
from webminisearch.sources.base import Source
from webminisearch.text import fact_snippet, parse_count, parse_year, plain_text

ITEM_URL = "https://news.ycombinator.com/item?id="


def parse_hackernews(data: Any) -> list[SearchHit]:
    """Turn a ``/search`` response into hits.

    A story links to the page it shares, so it can merge with the same page
    found elsewhere; the snippet gives the points, the comments and the
    discussion link. A text post (Ask HN) links to its discussion.

    Args:
        data: Decoded JSON.

    Returns:
        Hits in API order.
    """
    hits: list[SearchHit] = []
    for story in data.get("hits") or []:
        discussion = f"{ITEM_URL}{story.get('objectID', '')}"
        points = parse_count(story.get("points"))
        comments = parse_count(story.get("num_comments"))
        facts = [f"{points} points" if points is not None else "",
                 f"{comments} comments" if comments is not None else ""]
        hits.append(SearchHit(
            title=plain_text(story.get("title")),
            url=story.get("url") or discussion,
            snippet=fact_snippet(facts, f"Discussion: {discussion}"),
            year=parse_year(story.get("created_at")),
            venue="Hacker News",
        ))
    return hits


class HackerNewsSource(Source):
    """Hacker News stories, ranked by Algolia's relevance and popularity."""

    name = "hackernews"
    kind = "technical"
    description = "Hacker News stories (Algolia HN search API)"
    upstream = "hackernews"
    default_weight = 1.5

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        data = self._get_json(
            "https://hn.algolia.com/api/v1/search",
            {"query": query, "tags": "story", "hitsPerPage": max_results},
            config,
        )
        return parse_hackernews(data)
