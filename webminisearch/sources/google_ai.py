"""Google AI: Gemini answering with Google Search grounding.

Each query is one Gemini call with the provider's search tool switched on. The
pages the answer drew on become the ranked list, in order of first citation,
and the answer itself is kept as an :class:`AiAnswer`. Google reports each page
as a redirect link titled with the site's domain, so the links are resolved
(one HEAD request each, the page itself is never fetched) to let the results
merge with those of the other sources.
"""
from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from webminisearch._net import resolve_redirect
from webminisearch.ai_client import quiet_client_config
from webminisearch.config import SearchConfig
from webminisearch.identity import host
from webminisearch.logger import log_warning
from webminisearch.models import AiAnswer, ResultList, SearchHit
from webminisearch.sources.base import Source, SourceError

REDIRECT_HOST = "vertexaisearch.cloud.google.com"
_RESOLVE_TIMEOUT = 10
_RESOLVE_WORKERS = 8
_SYSTEM_PROMPT = (
    "You are a web search assistant. Use Google Search to find the most relevant and "
    "authoritative web pages for the user's query, then answer it briefly and factually, "
    "drawing on what you found."
)


def resolve_source_url(url: str, timeout: float = _RESOLVE_TIMEOUT) -> str:
    """Resolve a Google grounding redirect; leave any other URL untouched.

    Args:
        url: A source URL as Gemini reported it.
        timeout: Timeout of the HEAD request.

    Returns:
        The page URL, or the redirect link itself when it cannot be resolved.
    """
    if host(url) != REDIRECT_HOST:
        return url
    return resolve_redirect(url, timeout)


def hits_from_grounding(grounding: Any, resolve: Callable[[str], str] = resolve_source_url) -> list[SearchHit]:
    """Turn the grounding sources of a Gemini answer into hits, in citation order.

    The title is left empty: Google gives only the site's domain, which fusion
    falls back to anyway when no other source supplies a real title. A link
    that could not be resolved keeps Google's domain as its title, since the
    redirect host would otherwise title every such hit.

    Args:
        grounding: An ``AiResponse.grounding`` value, or ``None``.
        resolve: Maps a reported URL to the page URL.

    Returns:
        One hit per source, every one of them.
    """
    if grounding is None:
        return []
    reported = [source for source in grounding.sources if source.url]
    if not reported:
        return []
    with ThreadPoolExecutor(max_workers=min(_RESOLVE_WORKERS, len(reported))) as pool:
        urls = list(pool.map(resolve, [source.url for source in reported]))
    return [
        SearchHit(title=(source.title or "") if host(url) == REDIRECT_HOST else "", url=url)
        for source, url in zip(reported, urls)
    ]


class GoogleAiSource(Source):
    """Gemini with Google Search; every query is a billed model call.

    Its hits are all kept, even beyond ``max_results``, and weigh twice as
    much as other sources unless ``source_weights`` says otherwise.
    """

    name = "google_ai"
    kind = "ai"
    description = "Gemini with Google Search grounding (billed per query)"
    upstream = "google"
    key_field = "google_api_key"
    key_required = True
    keeps_all_results = True
    default_weight = 2.0
    billed = True

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        return self._results(query, max_results, config).hits

    def _results(self, query: str, max_results: int, config: SearchConfig) -> ResultList:
        from unified_ai_client import call_ai

        quiet_client_config()
        try:
            response = call_ai(
                provider="google",
                model=config.google_ai_model,
                prompt=f"Search the web for: {query}",
                system_prompt=_SYSTEM_PROMPT,
                web_search=True,
                timeout=config.google_ai_timeout,
                max_retries=self.retries(config),
            )
        except Exception as exc:
            raise SourceError(f"{type(exc).__name__}: {exc}") from exc
        grounding = response.grounding
        hits = hits_from_grounding(grounding)
        if not hits:
            log_warning(f"{self.name}: the model answered '{query}' without citing any page")
        answer = AiAnswer(
            query=query,
            source=self.name,
            text=response.text.strip(),
            search_queries=list(grounding.queries) if grounding else [],
            search_suggestions=grounding.search_suggestions if grounding else None,
        )
        return ResultList(query=query, source=self.name, hits=hits, answer=answer)
