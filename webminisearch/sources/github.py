"""GitHub repositories through the GitHub search API."""
from __future__ import annotations

from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.models import SearchHit
from webminisearch.sources.base import Source
from webminisearch.text import fact_snippet, parse_count, parse_year


def parse_github(data: Any) -> list[SearchHit]:
    """Turn a ``/search/repositories`` response into hits.

    The snippet opens with the stars and the main language, then the
    repository description.

    Args:
        data: Decoded JSON.

    Returns:
        Hits in API order.
    """
    hits: list[SearchHit] = []
    for repo in data.get("items") or []:
        stars = parse_count(repo.get("stargazers_count"))
        facts = [f"{stars} stars" if stars is not None else "", repo.get("language") or ""]
        full_name = repo.get("full_name", "")
        owner = full_name.split("/")[0] if "/" in full_name else ""
        hits.append(SearchHit(
            title=full_name,
            url=repo.get("html_url", ""),
            snippet=fact_snippet(facts, repo.get("description")),
            authors=[owner] if owner else [],
            year=parse_year(repo.get("created_at")),
            venue="GitHub",
        ))
    return hits


class GitHubSource(Source):
    """GitHub repositories, in GitHub's best-match order.

    Anonymous search allows 10 requests a minute, hence one request every
    6 seconds; a token raises the limit to 30, one every 2 seconds.
    """

    name = "github"
    kind = "technical"
    description = "GitHub repositories (GitHub search API)"
    upstream = "github"
    key_field = "github_token"
    default_weight = 0.75
    min_interval = 6.0
    keyed_interval = 2.0

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        token = self.api_key(config)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = self._get_json(
            "https://api.github.com/search/repositories",
            {"q": query, "per_page": max_results},
            config,
            headers=headers,
        )
        return parse_github(data)
