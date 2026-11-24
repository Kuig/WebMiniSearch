"""Shared test helpers: silent logger, fixture loading, offline configuration and fake sources."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
INPUT_DIR = Path(__file__).resolve().parent / "Input"
OUTPUT_DIR = Path(__file__).resolve().parent / "Output"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from webminisearch import logger  # noqa: E402
from webminisearch.config import SearchConfig  # noqa: E402
from webminisearch.models import RankedResult, SearchHit  # noqa: E402
from webminisearch.sources.base import Source, SourceError  # noqa: E402


def setUpModule() -> None:
    """Silence the logger for the test module."""
    logger.set_backend("silent")


def tearDownModule() -> None:
    """Restore the console logger."""
    logger.set_backend("console")


def load_json(name: str) -> Any:
    """Load a JSON fixture from ``tests/Input``."""
    return json.loads((INPUT_DIR / name).read_text(encoding="utf-8"))


def load_bytes(name: str) -> bytes:
    """Load a raw fixture from ``tests/Input``."""
    return (INPUT_DIR / name).read_bytes()


def offline_config(**overrides: Any) -> SearchConfig:
    """A configuration that ignores any config.json or secrets.json on disk."""
    return SearchConfig(**overrides)


def use_offline_config(test: unittest.TestCase, config: SearchConfig | None = None) -> None:
    """Make every ``SearchConfig.load()`` during the test return ``config`` (the defaults when ``None``).

    For code that loads the configuration itself: the CLI, the MCP tools and the GUI.
    """
    loader = patch("webminisearch.config.SearchConfig.load", return_value=config or SearchConfig())
    loader.start()
    test.addCleanup(loader.stop)


def no_throttle_waits(test: unittest.TestCase) -> None:
    """Skip the sleeps of every throttle during the test, so real sources can be called back to back."""
    sleeper = patch("webminisearch._net.time.sleep")
    sleeper.start()
    test.addCleanup(sleeper.stop)


def hit(url: str, title: str = "", **fields: Any) -> SearchHit:
    """Build a hit with a default title derived from the URL."""
    return SearchHit(title=title or url, url=url, **fields)


def ranked_result(url: str, title: str = "A title", **fields: Any) -> RankedResult:
    """Build a fused result found by DuckDuckGo, unless ``sources`` and ``kinds`` say otherwise."""
    fields.setdefault("urls", [url])
    fields.setdefault("sources", ["duckduckgo"])
    fields.setdefault("kinds", ["web"])
    return RankedResult(key=f"url:{url}", global_rank=fields.pop("global_rank", 1), score=fields.pop("score", 0.1),
                        title=title, url=url, snippet=fields.pop("snippet", ""),
                        appearances=fields.pop("appearances", 1), per_query=fields.pop("per_query", []), **fields)


class FakeSource(Source):
    """A source that answers from a dict of query to hits, or raises.

    Args:
        name: Source name.
        answers: Hits per query; a missing query returns no hits.
        error: When set, every search raises ``SourceError`` with it.
        kind: Source kind.
        key_field: Config field of its API key.
        key_required: Whether the key is required.
        min_interval: Seconds between its requests.
    """

    upstream = "fake"
    description = "Fake source"

    def __init__(self, name: str, answers: dict[str, list[SearchHit]] | None = None,
                 error: str | None = None, kind: str = "web", key_field: str | None = None,
                 key_required: bool = False, min_interval: float = 0.0) -> None:
        self.name = name
        self.kind = kind
        self.key_field = key_field
        self.key_required = key_required
        self.min_interval = min_interval
        self.answers = answers or {}
        self.error = error
        self.calls: list[tuple[str, int]] = []
        super().__init__()

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        self.calls.append((query, max_results))
        if self.error:
            raise SourceError(self.error)
        return list(self.answers.get(query, []))
