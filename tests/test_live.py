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

    def test_each_reference_technical_and_standards_source_answers(self) -> None:
        config = SearchConfig.load()
        queries = {
            "wikidata": "Alan Turing", "wiktionary": "idempotent", "stackexchange": "git undo last commit",
            "github": "python http library", "hackernews": "sqlite", "mdn": "fetch",
            "ietf_rfc": "HTTP semantics", "nvd": "openssl heartbleed",
        }
        for name, query in queries.items():
            source = SOURCES[name]
            with self.subTest(source=name), source.throttle:
                hits = source.search(query, 3, config)
                self.assertTrue(hits)
                self.assertTrue(all(h.url.startswith("http") and h.title for h in hits))

    def test_duckduckgo_answers(self) -> None:
        source = SOURCES["duckduckgo"]
        with source.throttle:
            hits = source.search("retrieval augmented generation", 5, SearchConfig.load())
        self.assertEqual(len(hits), 5)
        self.assertTrue(all(h.url.startswith("http") and "duckduckgo.com" not in h.url for h in hits))

    def test_bibtex_from_crossref_and_datacite_dois(self) -> None:
        from webminisearch.bibtex import attach_bibtex
        from webminisearch.models import RankedResult

        def result(**fields: object) -> RankedResult:
            return RankedResult(key="k", global_rank=1, score=0.1, title="t", url="https://x.org", snippet="",
                                appearances=1, sources=["crossref"], per_query=[], **fields)

        article, preprint = result(doi="10.1038/nature14539"), result(arxiv_id="2005.11401")
        attach_bibtex([article, preprint], SearchConfig.load())
        self.assertEqual((article.bibtex.origin, article.bibtex.entry_type), ("doi", "article"), article.bibtex.note)
        self.assertIn("pages = {436--444}", article.bibtex.text)
        self.assertEqual(preprint.bibtex.origin, "doi", preprint.bibtex.note)
        self.assertIn("eprint = {2005.11401}", preprint.bibtex.text)

    def test_fused_search(self) -> None:
        report = search(["retrieval augmented generation", "RAG survey"], ["academic", "wikipedia"], 5)
        self.assertGreater(report.lists_ok, 0)
        self.assertTrue(report.results)


LIVE_AI = os.environ.get("WEBMINISEARCH_LIVE_AI") == "1"


@unittest.skipUnless(LIVE_AI, "set WEBMINISEARCH_LIVE_AI=1 to run one billed Gemini search")
class LiveAiTest(unittest.TestCase):
    def test_google_ai_answers_with_resolved_sources(self) -> None:
        from webminisearch.ai_client import apply_to_client, prepare_ai_process
        from webminisearch.sources.google_ai import REDIRECT_HOST

        prepare_ai_process()
        config = SearchConfig.load()
        apply_to_client(config)
        hits, answer = SOURCES["google_ai"].search_with_answer("retrieval augmented generation", 5, config)
        self.assertTrue(answer.text)
        self.assertTrue(hits)
        self.assertTrue(all(REDIRECT_HOST not in h.url for h in hits), [h.url for h in hits])


if __name__ == "__main__":
    unittest.main()
