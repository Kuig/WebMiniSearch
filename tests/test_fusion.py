from __future__ import annotations

import unittest

from _support import hit, setUpModule, tearDownModule  # noqa: F401

from webminisearch.fusion import fuse
from webminisearch.models import ResultList


def ranked(query: str, source: str, urls: list[str]) -> ResultList:
    return ResultList(
        query=query, source=source,
        hits=[hit(u, source=source, query=query, rank=i) for i, u in enumerate(urls, start=1)],
    )


class FuseTest(unittest.TestCase):
    def test_longest_abstract_wins(self) -> None:
        lists = [
            ResultList("q", "a", [hit("https://x.org/p", doi="10.1234/p", abstract="Short.", rank=1)]),
            ResultList("q", "b", [hit("https://y.org/p", doi="10.1234/p", abstract="A longer abstract.", rank=2)]),
            ResultList("q", "c", [hit("https://z.org/p", doi="10.1234/p", rank=1)]),
        ]
        self.assertEqual(fuse(lists, ["q"], ["a", "b", "c"])[0].abstract, "A longer abstract.")
        self.assertEqual(fuse([ranked("q", "a", ["https://x.org"])], ["q"], ["a"])[0].abstract, "")

    def test_consensus_beats_a_single_first_place(self) -> None:
        lists = [
            ranked("q", "a", ["https://solo.org", "https://shared.org", "https://c.org"]),
            ranked("q", "b", ["https://b1.org", "https://shared.org"]),
            ranked("q", "c", ["https://c1.org", "https://shared.org"]),
        ]
        results = fuse(lists, ["q"], ["a", "b", "c"], rrf_k=60)
        self.assertEqual(results[0].url, "https://shared.org")
        self.assertEqual(results[0].appearances, 3)
        self.assertAlmostEqual(results[0].score, 3 / 62)
        self.assertEqual(results[0].per_query[0].source_ranks, {"a": 2, "b": 2, "c": 2})
        self.assertEqual([r.global_rank for r in results], list(range(1, len(results) + 1)))

    def test_weights_change_the_order(self) -> None:
        lists = [ranked("q", "a", ["https://x.org"]), ranked("q", "b", ["https://y.org"])]
        self.assertEqual(fuse(lists, ["q"], ["a", "b"])[0].url, "https://x.org")
        weighted = fuse(lists, ["q"], ["a", "b"], weights={"b": 2.0})
        self.assertEqual(weighted[0].url, "https://y.org")
        self.assertAlmostEqual(weighted[0].score, 2 / 61)

    def test_small_k_favours_top_positions(self) -> None:
        lists = [
            ranked("q", "a", ["https://top.org", "https://x1.org", "https://x2.org", "https://x3.org",
                              "https://x4.org", "https://x5.org", "https://x6.org", "https://x7.org",
                              "https://x8.org", "https://pair.org"]),
            ranked("q", "b", ["https://y1.org", "https://y2.org", "https://y3.org", "https://y4.org",
                              "https://y5.org", "https://y6.org", "https://y7.org", "https://y8.org",
                              "https://y9.org", "https://pair.org"]),
        ]
        by_url = {r.url: r for r in fuse(lists, ["q"], ["a", "b"], rrf_k=60)}
        self.assertLess(by_url["https://pair.org"].global_rank, by_url["https://top.org"].global_rank)
        by_url = {r.url: r for r in fuse(lists, ["q"], ["a", "b"], rrf_k=0)}
        self.assertLess(by_url["https://top.org"].global_rank, by_url["https://pair.org"].global_rank)

    def test_merge_links_identifiers_transitively(self) -> None:
        lists = [
            ResultList("q", "web", [hit("https://arxiv.org/abs/2005.11401v2", source="web", query="q", rank=1)]),
            ResultList("q", "s2", [hit("https://www.semanticscholar.org/paper/x", doi="10.18653/v1/rag",
                                       arxiv_id="2005.11401", source="s2", query="q", rank=3)]),
            ResultList("q", "crossref", [hit("https://doi.org/10.18653/V1/RAG", source="crossref",
                                             query="q", rank=2)]),
        ]
        results = fuse(lists, ["q"], ["web", "s2", "crossref"])
        self.assertEqual(len(results), 1)
        merged = results[0]
        self.assertEqual(merged.key, "doi:10.18653/v1/rag")
        self.assertEqual(merged.url, "https://arxiv.org/abs/2005.11401v2")
        self.assertEqual(merged.sources, ["web", "s2", "crossref"])
        self.assertEqual(len(merged.urls), 3)

    def test_duplicate_inside_one_list_keeps_its_best_rank(self) -> None:
        lists = [ranked("q", "a", ["https://x.org", "https://www.x.org/", "https://y.org"])]
        results = fuse(lists, ["q"], ["a"])
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].per_query[0].source_ranks, {"a": 1})
        self.assertEqual(results[0].appearances, 1)

    def test_per_query_ranks_and_metadata(self) -> None:
        lists = [
            ranked("q1", "a", ["https://x.org", "https://y.org"]),
            ranked("q2", "a", ["https://y.org"]),
        ]
        lists[1].hits[0].snippet = "longer snippet from q2"
        lists[1].hits[0].year = 2024
        results = fuse(lists, ["q1", "q2"], ["a"])
        y = next(r for r in results if r.url == "https://y.org")
        self.assertEqual(y.global_rank, 1)
        self.assertEqual([(q.query, q.fused_rank) for q in y.per_query], [("q1", 2), ("q2", 1)])
        self.assertEqual(y.snippet, "longer snippet from q2")
        self.assertEqual(y.year, 2024)

    def test_citation_count_is_the_highest_reported(self) -> None:
        lists = [
            ResultList("q", "a", [hit("https://doi.org/10.1000/x", source="a", query="q", rank=1, citation_count=5)]),
            ResultList("q", "b", [hit("https://doi.org/10.1000/x", source="b", query="q", rank=1, citation_count=12)]),
            ResultList("q", "c", [hit("https://doi.org/10.1000/x", source="c", query="q", rank=1)]),
        ]
        self.assertEqual(fuse(lists, ["q"], ["a", "b", "c"])[0].citation_count, 12)
        self.assertIsNone(fuse(lists[2:], ["q"], ["c"])[0].citation_count)

    def test_published_doi_beats_the_arxiv_doi(self) -> None:
        lists = [
            ResultList("q", "openalex", [hit("https://openalex.org/W1", doi="10.48550/arxiv.2005.11401",
                                             source="openalex", query="q", rank=1)], kind="academic"),
            ResultList("q", "s2", [hit("https://s2.org/p", doi="10.5555/journal.123", arxiv_id="2005.11401",
                                       source="s2", query="q", rank=2)], kind="academic"),
            ResultList("q", "web", [hit("https://arxiv.org/abs/2005.11401", source="web", query="q", rank=1)],
                       kind="web"),
        ]
        merged = fuse(lists, ["q"], ["openalex", "s2", "web"])
        self.assertEqual(len(merged), 1)
        self.assertEqual((merged[0].key, merged[0].doi), ("doi:10.5555/journal.123", "10.5555/journal.123"))
        self.assertEqual(merged[0].kinds, ["academic", "web"])

    def test_arxiv_id_comes_from_an_arxiv_doi_too(self) -> None:
        lists = [ResultList("q", "a", [hit("https://openalex.org/W1", doi="10.48550/arxiv.2005.11401",
                                           source="a", query="q", rank=1)])]
        result = fuse(lists, ["q"], ["a"])[0]
        self.assertEqual((result.doi, result.arxiv_id), ("10.48550/arxiv.2005.11401", "2005.11401"))
        self.assertEqual(result.kinds, [])  # a list without a kind adds none

    def test_pdf_comes_from_a_source_or_from_the_arxiv_id(self) -> None:
        lists = [
            ResultList("q", "a", [hit("https://x.org/p", doi="10.1234/p", source="a", query="q", rank=1)]),
            ResultList("q", "b", [hit("https://y.org/p", doi="10.1234/p", pdf_url="https://y.org/p.pdf",
                                      source="b", query="q", rank=2)]),
        ]
        result = fuse(lists, ["q"], ["a", "b"])[0]
        self.assertEqual((result.pdf_url, result.open_access), ("https://y.org/p.pdf", True))
        derived = fuse([ResultList("q", "a", [hit("https://s2.org/p", arxiv_id="2005.11401", open_access=False,
                                                  source="a", query="q", rank=1)])], ["q"], ["a"])[0]
        self.assertEqual((derived.pdf_url, derived.open_access), ("https://arxiv.org/pdf/2005.11401", True))

    def test_open_access_is_false_only_when_reported_so(self) -> None:
        def merged(*flags: bool | None) -> bool | None:
            lists = [ResultList("q", f"s{i}", [hit("https://x.org/p", doi="10.1234/p", open_access=flag,
                                                   source=f"s{i}", query="q", rank=1)])
                     for i, flag in enumerate(flags)]
            return fuse(lists, ["q"], [f"s{i}" for i in range(len(flags))])[0].open_access

        self.assertIs(merged(None, False), False)
        self.assertIs(merged(False, True), True)
        self.assertIsNone(merged(None, None))

    def test_published_type_beats_preprint_and_bibliography_comes_from_the_first(self) -> None:
        lists = [
            ResultList("q", "arxiv", [hit("https://arxiv.org/abs/2005.11401", arxiv_id="2005.11401",
                                          publication_type="preprint", source="arxiv", query="q", rank=1)]),
            ResultList("q", "openalex", [hit("https://doi.org/10.1/x", doi="10.1/x", arxiv_id="2005.11401",
                                             publication_type="conference-paper", pages="1-9", publisher="ACM",
                                             license="cc-by", source="openalex", query="q", rank=2)]),
        ]
        result = fuse(lists, ["q"], ["arxiv", "openalex"])[0]
        self.assertEqual(result.publication_type, "conference-paper")
        self.assertEqual((result.pages, result.publisher, result.license), ("1-9", "ACM", "cc-by"))
        self.assertIsNone(result.volume)

    def test_empty_lists(self) -> None:
        self.assertEqual(fuse([ResultList("q", "a", [])], ["q"], ["a"]), [])


if __name__ == "__main__":
    unittest.main()
