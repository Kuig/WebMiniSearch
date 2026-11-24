from __future__ import annotations

import unittest

from _support import hit, setUpModule, tearDownModule  # noqa: F401

from webminisearch.identity import (
    arxiv_doi,
    arxiv_id_from_doi,
    arxiv_id_from_url,
    arxiv_pdf_url,
    doi_from_path,
    doi_from_url,
    hit_identifiers,
    host,
    normalize_arxiv_id,
    normalize_doi,
    normalize_url,
)


class NormalizeUrlTest(unittest.TestCase):
    def test_scheme_www_slash_and_fragment_are_ignored(self) -> None:
        self.assertEqual(normalize_url("https://www.Example.org/a/b/#top"), "example.org/a/b")
        self.assertEqual(normalize_url("http://example.org/a/b"), "example.org/a/b")

    def test_tracking_parameters_are_dropped_and_others_sorted(self) -> None:
        self.assertEqual(
            normalize_url("https://example.org/p?utm_source=x&b=2&fbclid=y&a=1"),
            "example.org/p?a=1&b=2",
        )

    def test_wikipedia_mobile_host_matches_desktop(self) -> None:
        self.assertEqual(
            normalize_url("https://en.m.wikipedia.org/wiki/Retrieval-augmented_generation"),
            normalize_url("https://en.wikipedia.org/wiki/Retrieval-augmented_generation"),
        )

    def test_percent_encoding_and_default_port(self) -> None:
        self.assertEqual(normalize_url("https://example.org:443/caf%C3%A9"), "example.org/café")
        self.assertEqual(normalize_url("https://example.org:8443/x"), "example.org:8443/x")

    def test_escaped_reserved_characters_stay_escaped(self) -> None:
        self.assertEqual(normalize_url("https://x.org/a%3fb=1"), "x.org/a%3Fb=1")
        self.assertNotEqual(normalize_url("https://x.org/a%3Fb=1"), normalize_url("https://x.org/a?b=1"))
        self.assertEqual(normalize_url("https://x.org/a%2Fb%20c%23d"), "x.org/a%2Fb c%23d")

    def test_host(self) -> None:
        self.assertEqual(host("https://WWW.Example.org/x"), "example.org")
        self.assertEqual(host("https://en.m.wikipedia.org/wiki/X"), "en.wikipedia.org")
        self.assertEqual(host("not a url"), "")


class DoiAndArxivTest(unittest.TestCase):
    def test_normalize_doi_forms(self) -> None:
        for value in ("10.1000/ABC.1", "https://doi.org/10.1000/abc.1", "doi:10.1000/abc.1"):
            self.assertEqual(normalize_doi(value), "10.1000/abc.1")
        self.assertIsNone(normalize_doi("not a doi"))
        self.assertIsNone(normalize_doi(None))

    def test_doi_from_resolver_url_only(self) -> None:
        self.assertEqual(doi_from_url("https://dx.doi.org/10.1145/3777378"), "10.1145/3777378")
        self.assertIsNone(doi_from_url("https://example.org/10.1145/3777378"))

    def test_arxiv_ids(self) -> None:
        self.assertEqual(normalize_arxiv_id("2005.11401v3"), "2005.11401")
        self.assertEqual(normalize_arxiv_id("hep-th/9901001v1"), "hep-th/9901001")
        self.assertEqual(arxiv_id_from_url("https://arxiv.org/pdf/2005.11401v2.pdf"), "2005.11401")
        self.assertEqual(arxiv_id_from_url("http://arxiv.org/abs/2005.11401"), "2005.11401")
        self.assertIsNone(arxiv_id_from_url("https://arxiv.org/list/cs.CL/recent"))
        self.assertEqual(arxiv_pdf_url("2005.11401v3"), "https://arxiv.org/pdf/2005.11401")
        self.assertIsNone(arxiv_pdf_url(None))


class HitIdentifiersTest(unittest.TestCase):
    def test_strongest_identifier_first(self) -> None:
        ids = hit_identifiers(hit("https://example.org/paper", doi="10.1000/X", arxiv_id="2005.11401v1"))
        self.assertEqual(ids, ["doi:10.1000/x", "arxiv:2005.11401", "url:example.org/paper"])

    def test_arxiv_datacite_doi_yields_arxiv_id(self) -> None:
        ids = hit_identifiers(hit("https://www.semanticscholar.org/paper/x", doi="10.48550/arXiv.2312.10997"))
        self.assertIn("arxiv:2312.10997", ids)

    def test_identifiers_from_url(self) -> None:
        ids = hit_identifiers(hit("https://arxiv.org/abs/2005.11401v4"))
        self.assertEqual(ids[0], "arxiv:2005.11401")


class DoiFromPathTest(unittest.TestCase):
    def test_publisher_urls(self) -> None:
        self.assertEqual(doi_from_path("https://dl.acm.org/doi/10.1145/3290605.3300857"), "10.1145/3290605.3300857")
        self.assertEqual(doi_from_path("https://onlinelibrary.wiley.com/doi/full/10.1002/ABC.123/pdf"), "10.1002/abc.123")
        self.assertEqual(doi_from_path("https://x.org/10.1007/978-3-030_13.pdf"), "10.1007/978-3-030_13")
        self.assertEqual(doi_from_path("https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0123"),
                         "10.1371/journal.pone.0123")
        self.assertIsNone(doi_from_path("https://arxiv.org/abs/2310.12345"))
        self.assertIsNone(doi_from_path("https://example.org/page"))

    def test_arxiv_doi_round_trip(self) -> None:
        self.assertEqual(arxiv_doi("2005.11401v3"), "10.48550/arxiv.2005.11401")
        self.assertIsNone(arxiv_doi(None))
        self.assertEqual(arxiv_id_from_doi("10.48550/ARXIV.2005.11401"), "2005.11401")
        self.assertIsNone(arxiv_id_from_doi("10.1038/nature14539"))


if __name__ == "__main__":
    unittest.main()
