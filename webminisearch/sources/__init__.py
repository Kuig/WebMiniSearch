"""Registry of search sources and source groups."""
from __future__ import annotations

from webminisearch.config import SearchConfig
from webminisearch.models import SourceInfo
from webminisearch.sources.arxiv import ArxivSource
from webminisearch.sources.base import Source, SourceError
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
"""Group names usable wherever a source name is accepted; unavailable members are skipped.

There is one group per source kind, named after it, in registry order, plus ``all``.
"""


def resolve_sources(names: list[str]) -> list[Source]:
    """Expand group names and validate source names.

    Args:
        names: Source and group names, in the order to search them.

    Returns:
        The sources, deduplicated, in order. Unavailable members of a group
        are skipped.

    Raises:
        ValueError: On an unknown name, an unavailable source named
            explicitly, or when nothing usable remains.
    """
    resolved: list[Source] = []
    for name in names:
        key = name.strip().lower()
        if key in GROUPS:
            members = [SOURCES[m] for m in GROUPS[key] if SOURCES[m].unavailable_reason() is None]
        elif key in SOURCES:
            reason = SOURCES[key].unavailable_reason()
            if reason:
                raise ValueError(f"Source '{key}' is unavailable: {reason}")
            members = [SOURCES[key]]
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
    """Describe every source, its availability and the state of its API key.

    Args:
        config: Settings holding the API keys; ``None`` loads them.
        usable_only: List only the sources a search would try now.

    Returns:
        One entry per source, in registry order.
    """
    config = config or SearchConfig.load()
    defaults = _expand(config.default_sources)
    infos: list[SourceInfo] = []
    for source in SOURCES.values():
        reason = source.unavailable_reason()
        key_set = bool(getattr(config, source.key_field)) if source.key_field else None
        if reason:
            note = reason
        elif key_set is None:
            note = ""
        elif key_set:
            note = "API key set"
        elif source.key_required:
            note = "API key required, not found"
        else:
            note = "no API key: optional, lower limits"
        usable = reason is None and (key_set or not source.key_required)
        if usable_only and not usable:
            continue
        infos.append(SourceInfo(
            name=source.name,
            kind=source.kind,
            description=source.description,
            upstream=source.upstream,
            available=reason is None,
            note=note,
            usable=usable,
            key_required=source.key_required,
            key_set=key_set,
            billed=source.billed,
            default_weight=source.default_weight,
            weight=config.source_weights.get(source.name, source.default_weight),
            in_default=source.name in defaults,
            groups=[group for group, members in GROUPS.items() if source.name in members],
        ))
    return infos


def usable_sources(config: SearchConfig | None = None) -> list[str]:
    """Return the names of the sources a search would try now.

    A source is usable when the installed packages support it and its API key
    is set, if it needs one.

    Args:
        config: Settings holding the API keys; ``None`` loads them.

    Returns:
        Source names, in registry order.
    """
    return [info.name for info in list_sources(config, usable_only=True)]


__all__ = [
    "GROUPS", "SOURCES", "Source", "SourceError", "list_sources", "resolve_sources", "usable_sources",
]
