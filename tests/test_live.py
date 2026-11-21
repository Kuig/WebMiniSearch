"""Live searches against the real sources; run only with WEBMINISEARCH_LIVE=1."""
from __future__ import annotations

import os
import unittest

from _support import setUpModule, tearDownModule  # noqa: F401

from webminisearch.config import SearchConfig
from webminisearch.engine import search
from webminisearch.sources import SOURCES

LIVE = os.environ.get("WEBMINISEARCH_LIVE") == "1"


@unittest.skipUnless(LIVE, "set WEBMINISEARCH_LIVE=1 to run live searches")
class LiveTest(unittest.TestCase):
    def test_each_api_source_answers(self) -> None:
        config = SearchConfig.load()
        for name in ("wikipedia", "arxiv", "semantic_scholar", "openalex", "crossref", "europe_pmc"):
            source = SOURCES[name]
            if source.key_field and not getattr(config, source.key_field):
                continue  # anonymous access to these APIs is throttled hard and fails often
            with self.subTest(source=name), source.throttle:
                hits = source.search("retrieval augmented generation", 3, config)
                self.assertTrue(hits)
                self.assertTrue(all(h.url and h.title for h in hits))
                if name in ("semantic_scholar", "openalex", "crossref", "europe_pmc"):
                    self.assertTrue(any(h.citation_count is not None for h in hits))

    def test_duckduckgo_answers(self) -> None:
        source = SOURCES["duckduckgo"]
        with source.throttle:
            hits = source.search("retrieval augmented generation", 5, SearchConfig.load())
        self.assertEqual(len(hits), 5)
        self.assertTrue(all(h.url.startswith("http") and "duckduckgo.com" not in h.url for h in hits))

    def test_fused_search(self) -> None:
        report = search(["retrieval augmented generation", "RAG survey"], ["academic", "wikipedia"], 5)
        self.assertGreater(report.lists_ok, 0)
        self.assertTrue(report.results)


if __name__ == "__main__":
    unittest.main()
