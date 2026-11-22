from __future__ import annotations

import unittest
from unittest.mock import patch

from _support import FakeSource, hit, offline_config, setUpModule, tearDownModule  # noqa: F401

from webminisearch.engine import SearchError, normalize_queries, search
from webminisearch.sources import SOURCES


class EngineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.alpha = FakeSource("alpha", {
            "q1": [hit("https://a.org"), hit("https://shared.org")],
            "q2": [hit("https://shared.org")],
        })
        self.beta = FakeSource("beta", {"q1": [hit("https://shared.org"), hit("https://b.org")]})
        self.broken = FakeSource("broken", error="HTTP 429: rate limited")
        patcher = patch.dict(SOURCES, {s.name: s for s in (self.alpha, self.beta, self.broken)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_fuses_lists_and_reports_failures(self) -> None:
        report = search(["q1", "q2"], ["alpha", "beta", "broken"], config=offline_config())
        self.assertEqual(report.queries, ["q1", "q2"])
        self.assertEqual(report.sources, ["alpha", "beta", "broken"])
        self.assertEqual((report.lists_ok, report.lists_total), (4, 6))
        self.assertEqual(report.results[0].url, "https://shared.org")
        self.assertEqual(report.results[0].appearances, 3)
        self.assertEqual({(f.source, f.query) for f in report.failures}, {("broken", "q1"), ("broken", "q2")})
        self.assertEqual(report.failures[0].error, "HTTP 429: rate limited")

    def test_bibtex_only_when_asked(self) -> None:
        plain = search("q1", ["alpha"], config=offline_config())
        self.assertTrue(all(r.bibtex is None for r in plain.results))
        with patch("webminisearch.bibtex.head_location") as head:
            report = search("q1", ["alpha"], config=offline_config(), bibtex=True)
        head.assert_not_called()  # web results without a DOI need no lookup
        self.assertEqual([r.bibtex.origin for r in report.results], ["web", "web"])
        self.assertTrue(report.results[0].bibtex.text.startswith("@misc{"))
        self.alpha.answers["q1"][0].snippet = "An excerpt."
        with_abstracts = search("q1", ["alpha"], config=offline_config(), bibtex_abstracts=True)
        self.assertIn("annote = {An excerpt.}", with_abstracts.results[0].bibtex.text)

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


if __name__ == "__main__":
    unittest.main()
