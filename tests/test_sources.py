from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from _support import INPUT_DIR, load_bytes, load_json, offline_config, setUpModule, tearDownModule  # noqa: F401

from webminisearch.sources import GROUPS, SOURCES, list_sources, resolve_sources, usable_sources
from webminisearch.sources.arxiv import build_arxiv_query, parse_arxiv
from webminisearch.sources.base import SourceError, clean_text, parse_count, parse_year
from webminisearch.sources.crossref import parse_crossref
from webminisearch.sources.duckduckgo import parse_duckduckgo, resolve_result_url
from webminisearch.sources.europe_pmc import parse_europe_pmc
from webminisearch.sources.openalex import abstract_from_inverted_index, parse_openalex
from webminisearch.sources.semantic_scholar import parse_semantic_scholar
from webminisearch.sources.web import WebEngineSource
from webminisearch.sources.wikipedia import parse_wikipedia


class HelpersTest(unittest.TestCase):
    def test_clean_text(self) -> None:
        self.assertEqual(clean_text("<jats:p>A &amp; <b>B</b>\n  c</jats:p>"), "A & B c")
        self.assertEqual(clean_text("&lt;strong&gt;Bold&lt;/strong&gt; text"), "Bold text")
        self.assertEqual(clean_text('<span class="searchmatch">Retrieval</span>-augmented'), "Retrieval-augmented")
        self.assertEqual(clean_text("<p>one</p><p>two</p>"), "one two")
        self.assertEqual(clean_text("abcdef", max_chars=4), "abc…")
        self.assertEqual(clean_text(None), "")

    def test_parse_year(self) -> None:
        self.assertEqual(parse_year("2024-05-01"), 2024)
        self.assertEqual(parse_year(2020), 2020)
        self.assertIsNone(parse_year("n.d."))

    def test_parse_count(self) -> None:
        self.assertEqual(parse_count(12), 12)
        self.assertEqual(parse_count("7"), 7)
        for value in (None, -1, "n/a", True):
            self.assertIsNone(parse_count(value))


class ParserTest(unittest.TestCase):
    def test_wikipedia(self) -> None:
        hits = parse_wikipedia(load_json("wikipedia.json"), "en")
        self.assertEqual(len(hits), 5)
        self.assertEqual(hits[0].url, "https://en.wikipedia.org/wiki/Retrieval-augmented_generation")
        self.assertNotIn("<span", hits[0].snippet)
        with self.assertRaises(SourceError):
            parse_wikipedia({"error": {"info": "bad"}}, "en")

    def test_arxiv(self) -> None:
        hits = parse_arxiv(load_bytes("arxiv.xml"))
        self.assertEqual(len(hits), 5)
        first = hits[0]
        self.assertEqual(first.arxiv_id, "2506.06962")
        self.assertEqual(first.url, "https://arxiv.org/abs/2506.06962")
        self.assertTrue(first.title.startswith("AR-RAG"))
        self.assertTrue(first.authors)
        self.assertEqual(first.year, 2025)

    def test_arxiv_error_entry_and_malformed_feed(self) -> None:
        error_feed = (b'<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
                      b'<id>http://arxiv.org/api/errors#bad</id><summary>bad query</summary></entry></feed>')
        with self.assertRaisesRegex(SourceError, "bad query"):
            parse_arxiv(error_feed)
        with self.assertRaises(SourceError):
            parse_arxiv(b"<not xml")

    def test_arxiv_query(self) -> None:
        self.assertEqual(build_arxiv_query("RAG (survey)"), "all:RAG AND all:survey")
        self.assertEqual(build_arxiv_query("Attention is all you need"),
                         "all:Attention AND all:all AND all:you AND all:need")
        self.assertEqual(build_arxiv_query("to be or not"), "all:to AND all:be AND all:or AND all:not")
        with self.assertRaises(SourceError):
            build_arxiv_query("()")

    def test_semantic_scholar(self) -> None:
        hits = parse_semantic_scholar(load_json("semantic_scholar.json"))
        self.assertEqual(hits[0].arxiv_id, "2005.11401")
        self.assertEqual(hits[0].authors, ["Patrick Lewis", "Ethan Perez"])
        self.assertEqual(hits[1].doi, "10.48550/arxiv.2312.10997")
        self.assertEqual(hits[1].snippet, "")
        self.assertEqual([h.citation_count for h in hits], [9876, None])

    def test_openalex(self) -> None:
        hits = parse_openalex(load_json("openalex.json"))
        self.assertEqual(len(hits), 3)
        self.assertEqual(hits[0].doi, "10.18653/2026.findings-aacl.151")
        self.assertTrue(hits[0].snippet.startswith("Large language models"))
        self.assertEqual(abstract_from_inverted_index({"b": [1], "a": [0, 2]}), "a b a")
        self.assertEqual([h.citation_count for h in hits], [42, 7, 0])

    def test_crossref(self) -> None:
        hits = parse_crossref(load_json("crossref.json"))
        self.assertEqual(hits[0].doi, "10.5040/9781350865778")
        self.assertEqual(hits[0].url, "https://doi.org/10.5040/9781350865778")
        self.assertEqual(hits[0].year, 2024)
        self.assertEqual(hits[0].citation_count, 1)

    def test_europe_pmc(self) -> None:
        hits = parse_europe_pmc(load_json("europe_pmc.json"))
        self.assertEqual(hits[0].url, "https://europepmc.org/article/PMC/PMC13657966")
        self.assertTrue(hits[0].authors)
        self.assertEqual(hits[0].year, 2026)
        self.assertEqual(hits[0].citation_count, 0)

    def test_duckduckgo(self) -> None:
        page = (INPUT_DIR / "duckduckgo.html").read_text(encoding="utf-8")
        hits = parse_duckduckgo(page)
        self.assertEqual(len(hits), 3)
        self.assertEqual(hits[0].url, "https://en.wikipedia.org/wiki/Retrieval-augmented_generation")
        self.assertEqual(hits[0].title, "Retrieval-augmented generation - Wikipedia")
        self.assertTrue(hits[0].snippet.startswith("RAG lets LLMs"))

    def test_duckduckgo_skips_ads_and_nested_markup(self) -> None:
        page = (
            '<a class="result__a" href="https://duckduckgo.com/y.js?ad_domain=x.com&amp;u3=1">Ad</a>'
            '<a class="result__snippet" href="#">ad text</a>'
            '<a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fx.org%2Fa&amp;rut=1">'
            'The <b>x</b> page</a><a class="result__snippet" href="#">About <b>x</b>.</a>'
        )
        hits = parse_duckduckgo(page)
        self.assertEqual([(h.url, h.title, h.snippet) for h in hits], [("https://x.org/a", "The x page", "About x.")])

    def test_resolve_result_url(self) -> None:
        self.assertEqual(resolve_result_url("//duckduckgo.com/l/?uddg=https%3A%2F%2Fa.org%2F%3Fq%3D1"), "https://a.org/?q=1")
        self.assertEqual(resolve_result_url("https://b.org/x"), "https://b.org/x")
        self.assertEqual(resolve_result_url("/html/?q=next"), "")


class _FakeEngine:
    """Stands in for a ddgs engine class."""

    provider = "bing"
    search_method = "GET"
    search_url = "https://example.org/search"
    pages: list[tuple[int, str, list]] = []

    def __init__(self, timeout: int | None = None) -> None:
        self.http_client = self
        self._page = 0

    def build_payload(self, **kwargs: object) -> dict:
        self._page = kwargs["page"]
        return {}

    def request(self, method: str, url: str, **kwargs: object) -> SimpleNamespace:
        status, text, _ = self.pages[self._page - 1]
        return SimpleNamespace(status_code=status, text=text)

    def extract_results(self, text: str) -> list:
        return self.pages[self._page - 1][2]

    def post_extract_results(self, results: list) -> list:
        return results


def _result(href: str) -> SimpleNamespace:
    return SimpleNamespace(title=f"<b>{href}</b>", href=href, body="body")


class WebEngineSourceTest(unittest.TestCase):
    def _search(self, pages: list, max_results: int = 3) -> list:
        _FakeEngine.pages = pages
        with patch("webminisearch.sources.web._engine_classes", return_value={"fake": _FakeEngine}):
            return WebEngineSource("fake").search("q", max_results, offline_config())

    def test_pages_are_concatenated_in_engine_order(self) -> None:
        hits = self._search([
            (200, "", [_result("https://a.org"), _result("https://b.org")]),
            (200, "", [_result("https://b.org"), _result("https://c.org"), _result("https://d.org")]),
        ])
        self.assertEqual([h.url for h in hits], ["https://a.org", "https://b.org", "https://c.org"])
        self.assertEqual(hits[0].title, "https://a.org")

    def test_stops_when_a_page_brings_nothing_new(self) -> None:
        hits = self._search([(200, "", [_result("https://a.org")]), (200, "", [_result("https://a.org")])])
        self.assertEqual(len(hits), 1)

    def test_blocked_responses_are_failures(self) -> None:
        with self.assertRaisesRegex(SourceError, "HTTP 202: blocked"):
            self._search([(202, "", [])])
        with self.assertRaisesRegex(SourceError, "bot challenge"):
            self._search([(200, "Please solve this CAPTCHA", [])])
        with self.assertRaisesRegex(SourceError, "no results could be read"):
            self._search([(200, "<html></html>", [])])

    def test_upstream_and_availability(self) -> None:
        with patch("webminisearch.sources.web._engine_classes", return_value={"fake": _FakeEngine}):
            self.assertEqual(WebEngineSource("fake").upstream, "bing")
            self.assertIsNone(WebEngineSource("fake").unavailable_reason())
            self.assertIn("disabled", WebEngineSource("gone").unavailable_reason())


class RegistryTest(unittest.TestCase):
    def test_groups_expand_and_skip_unavailable_members(self) -> None:
        names = [s.name for s in resolve_sources(["academic", "arxiv", "wikipedia"])]
        self.assertEqual(names, [*GROUPS["academic"], "wikipedia"])
        web = [s.name for s in resolve_sources(["web"])]
        self.assertTrue(all(SOURCES[n].unavailable_reason() is None for n in web))

    def test_unknown_and_unavailable_names(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unknown source 'nope'"):
            resolve_sources(["nope"])
        with patch.object(SOURCES["arxiv"], "unavailable_reason", return_value="gone"):
            with self.assertRaisesRegex(ValueError, "unavailable: gone"):
                resolve_sources(["arxiv"])
        with self.assertRaises(ValueError):
            resolve_sources([])

    def test_list_sources_reports_key_state(self) -> None:
        infos = {i.name: i for i in list_sources(offline_config(semantic_scholar_api_key="k"))}
        self.assertEqual(infos["semantic_scholar"].note, "API key set")
        self.assertIn("no API key", infos["openalex"].note)
        self.assertEqual(infos["duckduckgo"].upstream, "bing")

    def test_list_sources_structured_fields(self) -> None:
        config = offline_config(default_sources=["academic"], source_weights={"arxiv": 0.5})
        with patch.object(SOURCES["brave"], "unavailable_reason", return_value="disabled"):
            infos = {i.name: i for i in list_sources(config)}
        google = infos["google_ai"]
        self.assertEqual((google.available, google.usable, google.key_required, google.key_set, google.billed),
                         (True, False, True, False, True))
        self.assertEqual((google.default_weight, google.weight), (2.0, 2.0))
        self.assertEqual((infos["brave"].available, infos["brave"].usable), (False, False))
        wikipedia = infos["wikipedia"]
        self.assertEqual((wikipedia.usable, wikipedia.key_set, wikipedia.billed, wikipedia.in_default),
                         (True, None, False, False))
        arxiv = infos["arxiv"]
        self.assertTrue(arxiv.in_default)
        self.assertEqual(arxiv.groups, ["academic", "all"])
        self.assertEqual((arxiv.default_weight, arxiv.weight), (1.0, 0.5))
        self.assertEqual((infos["openalex"].usable, infos["openalex"].key_set), (True, False))

    def test_benchmarked_default_weights(self) -> None:
        weights = {i.name: i.default_weight for i in list_sources(offline_config())}
        self.assertEqual(
            {name: weights[name] for name in ("semantic_scholar", "openalex", "arxiv", "crossref",
                                              "europe_pmc", "wikipedia", "duckduckgo", "brave")},
            {"semantic_scholar": 1.5, "openalex": 1.5, "arxiv": 1.0, "crossref": 1.0,
             "europe_pmc": 0.75, "wikipedia": 0.5, "duckduckgo": 1.0, "brave": 1.0},
        )

    def test_usable_sources(self) -> None:
        with patch.object(SOURCES["brave"], "unavailable_reason", return_value="disabled"):
            names = usable_sources(offline_config())
            infos = list_sources(offline_config(), usable_only=True)
        self.assertNotIn("google_ai", names)
        self.assertNotIn("brave", names)
        self.assertIn("wikipedia", names)
        self.assertEqual([i.name for i in infos], names)
        self.assertEqual(names, [n for n in SOURCES if n in names])
        self.assertIn("google_ai", usable_sources(offline_config(google_api_key="k")))


if __name__ == "__main__":
    unittest.main()


class DuckDuckGoSourceTest(unittest.TestCase):
    def test_request_uses_get_browser_agent_region_and_safesearch(self) -> None:
        page = (INPUT_DIR / "duckduckgo.html").read_bytes()
        with patch("webminisearch.sources.base.get", return_value=page) as fake:
            hits = SOURCES["duckduckgo"].search("q", 2, offline_config(region="it-it", safesearch="off"))
        self.assertEqual(len(hits), 2)
        args, kwargs = fake.call_args
        self.assertEqual(args[0], "https://html.duckduckgo.com/html/")
        self.assertEqual(args[1], {"q": "q", "kl": "it-it", "kp": "-2"})
        self.assertIn("Chrome", kwargs["user_agent"])

    def test_challenge_and_empty_pages_are_failures(self) -> None:
        for body, message in ((b"Unfortunately, bots use DuckDuckGo too.", "bot challenge"),
                              (b"<html></html>", "no results could be read")):
            with self.subTest(message=message), patch("webminisearch.sources.base.get", return_value=body):
                with self.assertRaisesRegex(SourceError, message):
                    SOURCES["duckduckgo"].search("q", 5, offline_config())


class MinimumRetriesTest(unittest.TestCase):
    def test_semantic_scholar_keeps_its_retries_when_config_has_none(self) -> None:
        config = offline_config(max_retries=0)
        with patch("webminisearch.sources.base.get_json", return_value={"data": []}) as fake:
            SOURCES["semantic_scholar"].search("q", 3, config)
            self.assertEqual(fake.call_args.kwargs["max_retries"], 3)
            SOURCES["crossref"].search("q", 3, config)
            self.assertEqual(fake.call_args.kwargs["max_retries"], 0)
        self.assertEqual(SOURCES["semantic_scholar"].retries(offline_config(max_retries=5)), 5)
