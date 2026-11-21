"""Web search engines, scraped through the ``ddgs`` engine adapters.

Each engine is queried on its own, page by page, so a list keeps the order
the engine itself returned. ``DDGS.text()`` is not used because it re-sorts
results with its own heuristic, which would erase the engine's ranking.
"""
from __future__ import annotations

from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.models import SearchHit
from webminisearch.sources.base import (
    SNIPPET_MAX_CHARS,
    Source,
    SourceError,
    clean_text,
    raise_unreadable_page,
)

WEB_ENGINES: tuple[str, ...] = ("bing", "brave", "google", "mojeek", "startpage", "yandex")
"""Engines exposed through ddgs; those the installed ddgs disables are listed as unavailable.

DuckDuckGo is not among them: it has its own source, because the ddgs adapter
POSTs its form, which DuckDuckGo answers with a bot challenge far more often
than a plain GET.
"""

_MAX_PAGES = 5
_BLOCKED_STATUS_HINT = {
    202: "blocked by a bot challenge",
    403: "access refused, probably a bot challenge",
    429: "rate limited",
}


def _engine_classes() -> dict[str, Any]:
    from ddgs.engines import ENGINES

    return ENGINES.get("text", {})


class WebEngineSource(Source):
    """One web search engine.

    Args:
        engine: The ddgs engine name.
    """

    kind = "web"

    def __init__(self, engine: str) -> None:
        self.name = engine
        self.description = f"{engine.capitalize()} web search (scraped)"
        super().__init__()

    @property
    def upstream(self) -> str:
        engine_class = _engine_classes().get(self.name)
        return getattr(engine_class, "provider", self.name) if engine_class else self.name

    def unavailable_reason(self) -> str | None:
        if self.name not in _engine_classes():
            return "disabled in the installed ddgs version"
        return None

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        reason = self.unavailable_reason()
        if reason:
            raise SourceError(reason)
        engine = _engine_classes()[self.name](timeout=config.timeout)
        hits: list[SearchHit] = []
        seen: set[str] = set()
        for page in range(1, _MAX_PAGES + 1):
            results = self._fetch_page(engine, query, page, config)
            fresh = [r for r in results if r.href and r.href not in seen]
            if not fresh:
                break
            for result in fresh:
                seen.add(result.href)
                hits.append(SearchHit(
                    title=clean_text(result.title),
                    url=result.href,
                    snippet=clean_text(result.body, SNIPPET_MAX_CHARS),
                ))
            if len(hits) >= max_results:
                break
        return hits[:max_results]

    @staticmethod
    def _fetch_page(engine: Any, query: str, page: int, config: SearchConfig) -> list[Any]:
        from ddgs.exceptions import DDGSException

        payload = engine.build_payload(
            query=query, region=config.region, safesearch=config.safesearch,
            timelimit=None, page=page,
        )
        key = "params" if engine.search_method == "GET" else "data"
        try:
            response = engine.http_client.request(engine.search_method, engine.search_url, **{key: payload})
        except DDGSException as exc:
            raise SourceError(str(exc)) from exc
        if response.status_code != 200:
            hint = _BLOCKED_STATUS_HINT.get(response.status_code, "unexpected response")
            raise SourceError(f"HTTP {response.status_code}: {hint}")
        results = engine.post_extract_results(engine.extract_results(response.text))
        if not results and page == 1:
            raise_unreadable_page(response.text)
        return results
