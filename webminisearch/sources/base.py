"""Common interface of every search source."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import replace
from typing import Any, Literal

from webminisearch._net import USER_AGENT, HttpError, Throttle, get, get_json
from webminisearch.config import SearchConfig
from webminisearch.models import ResultList, SearchHit

KeyState = Literal["none", "set", "optional_missing", "required_missing"]
"""State of a source's API key: it takes none, it is set, or it is missing."""

KEY_NOTES: dict[str, str] = {
    "none": "",
    "set": "API key set",
    "optional_missing": "no API key: optional, lower limits",
    "required_missing": "API key required, not found",
}
"""The readable note of each :data:`KeyState`, for source lists and warnings."""


class SourceError(RuntimeError):
    """A source could not produce a result list for a query."""


def collect_unique(batches: Iterable[list[SearchHit]], limit: int) -> list[SearchHit]:
    """Join the hits of successive requests, dropping repeated URLs, until ``limit`` are found.

    Pass a generator: the next request runs only when the earlier ones left
    room in the list.

    Args:
        batches: Hit lists, best first.
        limit: Hits wanted.

    Returns:
        At most ``limit`` hits, in batch order.
    """
    hits: list[SearchHit] = []
    seen: set[str] = set()
    for batch in batches:
        for hit in batch:
            if hit.url not in seen:
                seen.add(hit.url)
                hits.append(hit)
        if len(hits) >= limit:
            break
    return hits[:limit]


class Source(ABC):
    """A search backend that turns a query into a ranked list of hits.

    Every request goes through :meth:`_get` or :meth:`_get_json`, which hold
    the source's throttle for that request alone, so a source that makes two
    requests per query spaces them too, whoever calls it.

    Attributes:
        name: Name used to select the source.
        kind: ``web``, ``reference``, ``academic``, ``technical``, ``standards``
            or ``ai``; each kind is also a source group.
        description: One-line description.
        upstream: Where the results actually come from.
        key_field: :class:`SearchConfig` field holding the source's API key.
        key_required: Whether the source cannot work without that key.
        min_interval: Seconds between requests the source asks for.
        keyed_interval: Seconds between requests once the API key is set,
            when the key raises the rate limit; ``None`` keeps ``min_interval``.
        min_retries: Retries the source asks for, whatever ``max_retries`` says.
        keeps_all_results: Keep every hit even beyond ``max_results``, for
            sources whose hits are already paid for in full.
        default_weight: Fusion weight when ``source_weights`` does not set one.
        billed: Whether every query is a paid call.
        throttle: Spacing and serialisation of the requests to this source.
    """

    name: str
    kind: str
    description: str
    upstream: str
    key_field: str | None = None
    key_required: bool = False
    min_interval: float = 0.0
    keyed_interval: float | None = None
    min_retries: int = 0
    keeps_all_results: bool = False
    default_weight: float = 1.0
    billed: bool = False

    def __init__(self) -> None:
        self.throttle = Throttle(self.min_interval)

    @abstractmethod
    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        """Run one query.

        Args:
            query: The query text.
            max_results: Maximum number of hits to return.
            config: Search settings, API keys included.

        Returns:
            Hits in the source's own order, without source, query or rank;
            :meth:`run` fills those in.

        Raises:
            SourceError: When the source refuses or fails the request.
        """

    def run(self, query: str, max_results: int, config: SearchConfig) -> ResultList:
        """Run one query and return its ranked list, ready for fusion.

        The hits are cut to ``max_results`` (unless ``keeps_all_results``)
        and carry the source name, the query and their 1-based rank.

        Args:
            query: The query text.
            max_results: Maximum number of hits to keep.
            config: Search settings, API keys included.

        Returns:
            The list, with the written answer of an AI source.

        Raises:
            SourceError: When the source refuses or fails the request.
        """
        found = self._results(query, max_results, config)
        kept = found.hits if self.keeps_all_results else found.hits[:max_results]
        found.hits = [replace(hit, source=self.name, query=query, rank=position)
                      for position, hit in enumerate(kept, start=1)]
        found.kind = self.kind
        return found

    def _results(self, query: str, max_results: int, config: SearchConfig) -> ResultList:
        """Collect the raw list; a source that also writes an answer overrides this."""
        return ResultList(query=query, source=self.name, hits=self.search(query, max_results, config))

    def api_key(self, config: SearchConfig) -> str | None:
        """Return the source's API key, or ``None`` when it takes none or none is set."""
        return getattr(config, self.key_field) if self.key_field else None

    def key_state(self, config: SearchConfig) -> KeyState:
        """Return the state of the source's API key; :data:`KEY_NOTES` says it in words."""
        if not self.key_field:
            return "none"
        if self.api_key(config):
            return "set"
        return "required_missing" if self.key_required else "optional_missing"

    def usable(self, config: SearchConfig) -> bool:
        """Return whether a search can use the source: its API key is set when it needs one."""
        return self.key_state(config) != "required_missing"

    def weight(self, config: SearchConfig) -> float:
        """Return the fusion weight in use: ``source_weights``, else ``default_weight``."""
        return config.source_weights.get(self.name, self.default_weight)

    def interval(self, config: SearchConfig) -> float:
        """Return the seconds between requests: ``keyed_interval`` when the key is set, else ``min_interval``."""
        if self.keyed_interval is not None and self.api_key(config):
            return self.keyed_interval
        return self.min_interval

    def retries(self, config: SearchConfig) -> int:
        """Return the retries to use: the configured ones, but never fewer than the source requires."""
        return max(config.max_retries, self.min_retries)

    def _get_json(self, url: str, params: dict[str, Any], config: SearchConfig,
                  headers: dict[str, str] | None = None) -> dict[str, Any]:
        """GET a JSON API inside the throttle.

        Raises:
            SourceError: On a failed request, or an answer that is not a JSON object.
        """
        with self.throttle.hold(self.interval(config)):
            try:
                data = get_json(url, params, headers=headers, timeout=config.timeout,
                                max_retries=self.retries(config))
            except HttpError as exc:
                raise SourceError(str(exc)) from exc
        if not isinstance(data, dict):
            kind = "null" if data is None else type(data).__name__
            raise SourceError(f"unexpected response: JSON {kind} instead of an object")
        return data

    def _get(self, url: str, params: dict[str, Any], config: SearchConfig,
             user_agent: str = USER_AGENT) -> bytes:
        """GET a page or feed inside the throttle.

        Raises:
            SourceError: On a failed request.
        """
        with self.throttle.hold(self.interval(config)):
            try:
                return get(url, params, timeout=config.timeout, max_retries=self.retries(config),
                           user_agent=user_agent)
            except HttpError as exc:
                raise SourceError(str(exc)) from exc
