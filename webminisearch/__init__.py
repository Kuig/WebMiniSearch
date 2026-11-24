"""WebMiniSearch: multi-source search with per-list and fused global ranking."""
from __future__ import annotations

from webminisearch.bibtex import BibtexMode, attach_bibtex
from webminisearch.config import SearchConfig, load_secrets
from webminisearch.engine import SearchError, describe_error, search
from webminisearch.models import (
    AiAnswer,
    BibEntry,
    QueryRanking,
    RankedResult,
    SearchReport,
    SourceFailure,
    SourceInfo,
)
from webminisearch.render import (
    render_bibtex,
    render_json,
    render_markdown,
    render_report,
    render_source_list,
    render_sources,
    render_sources_json,
)
from webminisearch.sources import GROUPS, list_sources, usable_sources

__all__ = [
    "AiAnswer",
    "BibEntry",
    "BibtexMode",
    "GROUPS",
    "QueryRanking",
    "RankedResult",
    "SearchConfig",
    "SearchError",
    "SearchReport",
    "SourceFailure",
    "SourceInfo",
    "attach_bibtex",
    "describe_error",
    "list_sources",
    "load_secrets",
    "render_bibtex",
    "render_json",
    "render_markdown",
    "render_report",
    "render_source_list",
    "render_sources",
    "render_sources_json",
    "search",
    "usable_sources",
]
