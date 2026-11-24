from __future__ import annotations

import unittest
from unittest.mock import patch

from _support import FakeSource, hit, offline_config, setUpModule, tearDownModule  # noqa: F401

from webminisearch.engine import SearchError, _plan, describe_error, normalize_queries, search
from webminisearch.logger import log_warning
from webminisearch.models import SearchHit
from webminisearch.sources import SOURCES, SourceError


class EngineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.alpha = FakeSource("alpha", {
            "q1": [hit("https://a.org"), hit("https://shared.org")],
            "q2": [hit("https://shared.org")],
        })
        self.beta = FakeSource("beta", {"q1": [hit("https://shared.org"), hit("https://b.org")]})
        self.broken = FakeSource("broken", error="HTTP 429: rate limited")
        self.keyed = FakeSource("keyed", {"q1": [hit("https://k.org")]}, key_field="github_token", key_required=True)
        patcher = patch.dict(SOURCES, {s.name: s for s in (self.alpha, self.beta, self.broken, self.keyed)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_fuses_lists_and_reports_failures(self) -> None:
        report = search(["q1", "q2"], ["alpha", "beta", "broken"], config=offline_config())
        self.assertEqual(report.queries, ["q1", "q2"])
        self.assertEqual(report.sources, ["alpha", "beta", "broken"])
        self.assertEqual((report.lists_ok, report.lists_total), (4, 6))
        self.assertEqual(report.results[0].url, "https://shared.org")
        self.assertEqual(report.results[0].appearances, 3)
        self.assertEqual(report.results[0].kinds, ["web"])
        self.assertEqual([(f.source, f.query) for f in report.failures], [("broken", "q1"), ("broken", "q2")])
        self.assertEqual(report.failures[0].error, "HTTP 429: rate limited")

    def test_bibtex_only_when_asked(self) -> None:
        plain = search("q1", ["alpha"], config=offline_config())
        self.assertTrue(all(r.bibtex is None for r in plain.results))
        with patch("webminisearch.bibtex.head_location") as head:
            report = search("q1", ["alpha"], config=offline_config(), bibtex="entries")
        head.assert_not_called()  # web results without a DOI need no lookup
        self.assertEqual([r.bibtex.origin for r in report.results], ["web", "web"])
        self.assertTrue(report.results[0].bibtex.text.startswith("@misc{"))
        self.alpha.answers["q1"][0].snippet = "An excerpt."
        with_abstracts = search("q1", ["alpha"], config=offline_config(), bibtex="abstracts")
        self.assertIn("annote = {An excerpt.}", with_abstracts.results[0].bibtex.text)
        with self.assertRaisesRegex(ValueError, "bibtex must be one of"):
            search("q1", ["alpha"], config=offline_config(), bibtex="yes")
        self.assertEqual(len(self.alpha.calls), 3)  # the bad mode is refused before any request

    def test_ranks_are_assigned_and_lists_truncated(self) -> None:
        report = search("q1", ["alpha"], max_results=1, config=offline_config())
        self.assertEqual(self.alpha.calls, [("q1", 1)])
        self.assertEqual(len(report.results), 1)
        self.assertEqual(report.results[0].per_query[0].source_ranks, {"alpha": 1})
        self.assertEqual(report.max_results, 1)

    def test_all_failed_raises(self) -> None:
        with self.assertRaisesRegex(SearchError, "rate limited"):
            search("q1", ["broken"], config=offline_config())

    def test_unexpected_exception_is_a_failure_with_its_type(self) -> None:
        with patch.object(self.alpha, "search", side_effect=KeyError("x")):
            report = search("q1", ["alpha", "beta"], config=offline_config())
        self.assertEqual(report.failures[0].error, "KeyError: 'x'")

    def test_default_sources_come_from_config(self) -> None:
        report = search("q1", None, config=offline_config(default_sources=["beta"]))
        self.assertEqual(report.sources, ["beta"])

    def test_one_source_name_as_a_string(self) -> None:
        self.assertEqual(search("q1", "beta", config=offline_config()).sources, ["beta"])

    def test_source_without_its_required_key(self) -> None:
        with patch.dict("webminisearch.sources.GROUPS", {"mine": ["alpha", "keyed"]}):
            self.assertEqual(search("q1", ["mine"], config=offline_config()).sources, ["alpha"])
            self.assertEqual(search("q1", ["mine"], config=offline_config(github_token="t")).sources,
                             ["alpha", "keyed"])
        with self.assertRaisesRegex(ValueError, "needs an API key"):
            search("q1", ["keyed"], config=offline_config())
        self.assertEqual(self.keyed.calls, [("q1", 10)])

    def test_invalid_input(self) -> None:
        with self.assertRaises(ValueError):
            search(["  ", ""], ["alpha"], config=offline_config())
        with self.assertRaises(ValueError):
            search("q1", ["nope"], config=offline_config())
        with self.assertRaises(ValueError):
            search("q1", ["alpha"], max_results=0, config=offline_config())
        self.assertEqual(self.alpha.calls, [])

    def test_normalize_queries(self) -> None:
        self.assertEqual(normalize_queries([" a ", "b", "a", ""]), ["a", "b"])
        self.assertEqual(normalize_queries("x"), ["x"])

    def test_throttled_sources_get_one_job_for_every_query(self) -> None:
        slow = FakeSource("slow", min_interval=5.0)
        jobs = _plan([slow, self.alpha], ["q1", "q2"], offline_config())
        self.assertEqual([(s.name, queries) for s, queries in jobs],
                         [("slow", ["q1", "q2"]), ("alpha", ["q1"]), ("alpha", ["q2"])])

    def test_worker_logs_are_replayed_on_the_calling_thread(self) -> None:
        def noisy(query: str, max_results: int, config: object) -> list[SearchHit]:
            log_warning(f"note about {query}")
            return [hit("https://n.org")]

        emitted: list[str] = []
        with patch.object(self.alpha, "search", side_effect=noisy), \
                patch("webminisearch.logger._emit", side_effect=lambda emoji, msg, color: emitted.append(msg)):
            search(["q1", "q2"], ["alpha"], config=offline_config())
        self.assertIn("note about q1", emitted)
        self.assertLess(emitted.index("note about q1"), emitted.index("note about q2"))

    def test_describe_error(self) -> None:
        self.assertEqual(describe_error(SourceError("HTTP 503")), "HTTP 503")
        self.assertEqual(describe_error(SearchError("Every source failed.")), "Every source failed.")
        self.assertEqual(describe_error(ValueError("bad")), "ValueError: bad")


if __name__ == "__main__":
    unittest.main()
