"""WebMiniSearch: multi-source search with per-list and fused global ranking."""
from __future__ import annotations

import io
import sys

# Ensure UTF-8 output on Windows (cp1252 cannot encode emoji)
if sys.stdout and sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout = io.TextIOWrapper(
        sys.stdout.buffer, encoding="utf-8", errors="replace", line_buffering=True
    )
if sys.stderr and sys.stderr.encoding and sys.stderr.encoding.lower() != "utf-8":
    sys.stderr = io.TextIOWrapper(
        sys.stderr.buffer, encoding="utf-8", errors="replace", line_buffering=True
    )

from webminisearch.bibtex import attach_bibtex
from webminisearch.config import SearchConfig, load_secrets
from webminisearch.engine import SearchError, search
from webminisearch.models import (
    BibEntry,
    QueryRanking,
    RankedResult,
    SearchHit,
    SearchReport,
    SourceFailure,
    SourceInfo,
)
from webminisearch.render import render_bibtex, render_markdown, render_sources, render_sources_json
from webminisearch.sources import GROUPS, list_sources, usable_sources

__all__ = [
    "BibEntry",
    "GROUPS",
    "QueryRanking",
    "RankedResult",
    "SearchConfig",
    "SearchError",
    "SearchHit",
    "SearchReport",
    "SourceFailure",
    "SourceInfo",
    "attach_bibtex",
    "list_sources",
    "load_secrets",
    "render_bibtex",
    "render_markdown",
    "render_sources",
    "render_sources_json",
    "search",
    "usable_sources",
]
