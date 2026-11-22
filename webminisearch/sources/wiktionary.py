"""Wiktionary entries through the MediaWiki API."""
from __future__ import annotations

from webminisearch.config import SearchConfig
from webminisearch.sources.wikipedia import MediaWikiSource


class WiktionarySource(MediaWikiSource):
    """Wiktionary entries: definitions, etymologies and translations."""

    name = "wiktionary"
    kind = "reference"
    description = "Wiktionary entries (MediaWiki search API)"
    upstream = "wiktionary"
    venue = "Wiktionary"
    default_weight = 0.5

    def site(self, config: SearchConfig) -> str:
        return f"{config.wikipedia_language}.wiktionary.org"
