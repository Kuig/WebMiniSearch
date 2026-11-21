"""Shared test helpers: silent logger, fixture loading and fake sources."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
INPUT_DIR = Path(__file__).resolve().parent / "Input"
OUTPUT_DIR = Path(__file__).resolve().parent / "Output"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from webminisearch import logger  # noqa: E402
from webminisearch.config import SearchConfig  # noqa: E402
from webminisearch.models import SearchHit  # noqa: E402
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


def hit(url: str, title: str = "", **fields: Any) -> SearchHit:
    """Build a hit with a default title derived from the URL."""
    return SearchHit(title=title or url, url=url, **fields)


class FakeSource(Source):
    """A source that answers from a dict of query to hits, or raises.

    Args:
        name: Source name.
        answers: Hits per query; a missing query returns no hits.
        error: When set, every search raises ``SourceError`` with it.
        kind: Source kind.
    """

    upstream = "fake"
    description = "Fake source"

    def __init__(self, name: str, answers: dict[str, list[SearchHit]] | None = None,
                 error: str | None = None, kind: str = "web", key_field: str | None = None) -> None:
        self.name = name
        self.kind = kind
        self.key_field = key_field
        self.answers = answers or {}
        self.error = error
        self.calls: list[tuple[str, int]] = []
        super().__init__()

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        self.calls.append((query, max_results))
        if self.error:
            raise SourceError(self.error)
        return list(self.answers.get(query, []))
