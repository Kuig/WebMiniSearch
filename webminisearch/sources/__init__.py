"""Registry of search sources and source groups."""
from __future__ import annotations

from webminisearch.config import SearchConfig
from webminisearch.models import SourceInfo
from webminisearch.sources.arxiv import ArxivSource
from webminisearch.sources.base import KEY_NOTES, Source, SourceError
from webminisearch.sources.crossref import CrossrefSource
from webminisearch.sources.duckduckgo import DuckDuckGoSource
from webminisearch.sources.europe_pmc import EuropePmcSource
from webminisearch.sources.github import GitHubSource
from webminisearch.sources.google_ai import GoogleAiSource
from webminisearch.sources.hackernews import HackerNewsSource
from webminisearch.sources.ietf_rfc import IetfRfcSource
from webminisearch.sources.mdn import MdnSource
from webminisearch.sources.nvd import NvdSource
from webminisearch.sources.openalex import OpenAlexSource
from webminisearch.sources.semantic_scholar import SemanticScholarSource
from webminisearch.sources.stackexchange import StackExchangeSource
from webminisearch.sources.wikidata import WikidataSource
from webminisearch.sources.wikipedia import WikipediaSource
from webminisearch.sources.wiktionary import WiktionarySource

SOURCES: dict[str, Source] = {
    source.name: source
    for source in [
        DuckDuckGoSource(),
        WikipediaSource(),
        WikidataSource(),
        WiktionarySource(),
        ArxivSource(),
        SemanticScholarSource(),
        OpenAlexSource(),
        CrossrefSource(),
        EuropePmcSource(),
        StackExchangeSource(),
        GitHubSource(),
        HackerNewsSource(),
        MdnSource(),
        IetfRfcSource(),
        NvdSource(),
        GoogleAiSource(),
    ]
}
"""Every source by name. Instances are shared so their throttles apply process-wide."""


GROUPS: dict[str, list[str]] = {
    **{kind: [name for name, s in SOURCES.items() if s.kind == kind]
       for kind in dict.fromkeys(s.kind for s in SOURCES.values())},
    "all": list(SOURCES),
}
"""Group names usable wherever a source name is accepted; members that are not usable are skipped.

There is one group per source kind, named after it, in registry order, plus ``all``.
"""


def _names(names: str | list[str]) -> list[str]:
    return [names] if isinstance(names, str) else list(names)


def resolve_sources(names: str | list[str], config: SearchConfig) -> list[Source]:
    """Expand group names and check source names against the configuration.

    Args:
        names: One source or group name, or several, in the order to search them.
        config: Settings holding the API keys.

    Returns:
        The sources, deduplicated, in order. Members of a group that are not
        usable (a required API key is missing) are skipped.

    Raises:
        ValueError: On an unknown name, a source named explicitly that is not
            usable, or when nothing usable remains.
    """
    resolved: list[Source] = []
    for name in _names(names):
        key = name.strip().lower()
        if key in GROUPS:
            members = [SOURCES[m] for m in GROUPS[key] if SOURCES[m].usable(config)]
        elif key in SOURCES:
            source = SOURCES[key]
            if not source.usable(config):
                raise ValueError(f"Source '{key}' needs an API key ({source.key_field}), which is not set")
            members = [source]
        else:
            valid = ", ".join([*SOURCES, *GROUPS])
            raise ValueError(f"Unknown source '{name}'. Valid names: {valid}")
        resolved.extend(m for m in members if m not in resolved)
    if not resolved:
        raise ValueError("No usable source selected")
    return resolved


def _expand(names: list[str]) -> set[str]:
    """Return the source names that source and group names stand for, ignoring unknown names."""
    expanded: set[str] = set()
    for name in names:
        key = name.strip().lower()
        expanded.update(GROUPS.get(key, [key] if key in SOURCES else []))
    return expanded


def list_sources(config: SearchConfig | None = None, usable_only: bool = False) -> list[SourceInfo]:
    """Describe every source and the state of its API key.

    Args:
        config: Settings holding the API keys; ``None`` loads them.
        usable_only: List only the sources a search can use now.

    Returns:
        One entry per source, in registry order.
    """
    config = config or SearchConfig.load()
    defaults = _expand(config.default_sources)
    infos: list[SourceInfo] = []
    for source in SOURCES.values():
        state = source.key_state(config)
        usable = source.usable(config)
        if usable_only and not usable:
            continue
        infos.append(SourceInfo(
            name=source.name,
            kind=source.kind,
            description=source.description,
            upstream=source.upstream,
            note=KEY_NOTES[state],
            usable=usable,
            key_required=source.key_required,
            key_set=None if state == "none" else state == "set",
            billed=source.billed,
            default_weight=source.default_weight,
            weight=source.weight(config),
            in_default=source.name in defaults,
            groups=[group for group, members in GROUPS.items() if source.name in members],
        ))
    return infos


def usable_sources(config: SearchConfig | None = None) -> list[str]:
    """Return the names of the sources a search can use now: their API key is set if they need one.

    Args:
        config: Settings holding the API keys; ``None`` loads them.

    Returns:
        Source names, in registry order.
    """
    return [info.name for info in list_sources(config, usable_only=True)]


__all__ = [
    "GROUPS", "SOURCES", "Source", "SourceError", "list_sources", "resolve_sources", "usable_sources",
]
