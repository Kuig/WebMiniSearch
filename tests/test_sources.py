from __future__ import annotations

import unittest
from unittest.mock import patch

from _support import (  # noqa: F401
    INPUT_DIR,
    hit,
    load_bytes,
    load_json,
    no_throttle_waits,
    offline_config,
    setUpModule,
    tearDownModule,
)

from webminisearch.sources import GROUPS, SOURCES, list_sources, resolve_sources, usable_sources
from webminisearch.sources.arxiv import build_arxiv_query, parse_arxiv
from webminisearch.sources.base import SourceError, collect_unique
from webminisearch.text import (
    abstract_fields,
    abstract_text,
    clean_text,
    csl_year_month,
    fact_snippet,
    normalize_license,
    page_range,
    parse_count,
    parse_flag,
    parse_year,
    plain_text,
    scalar_text,
)
from webminisearch.sources.crossref import parse_crossref
from webminisearch.sources.duckduckgo import parse_duckduckgo, resolve_result_url
from webminisearch.sources.europe_pmc import build_europe_pmc_query, build_europe_pmc_title_query, parse_europe_pmc
from webminisearch.sources.github import parse_github
from webminisearch.sources.hackernews import parse_hackernews
from webminisearch.sources.ietf_rfc import build_rfc_phrase, parse_ietf_rfc, phrase_pattern, select_rfcs
from webminisearch.sources.mdn import parse_mdn
from webminisearch.sources.nvd import parse_nvd
from webminisearch.sources.openalex import abstract_from_inverted_index, parse_openalex
from webminisearch.sources.semantic_scholar import parse_semantic_scholar
from webminisearch.sources.stackexchange import parse_stackexchange
from webminisearch.sources.wikidata import parse_wikidata
from webminisearch.sources.wikipedia import parse_mediawiki_search


class AbstractTest(unittest.TestCase):
    def test_abstract_text_drops_the_heading_and_keeps_everything(self) -> None:
        self.assertEqual(abstract_text("<jats:title>Abstract</jats:title><jats:p>We show &amp; tell.</jats:p>"),
                         "We show & tell.")
        self.assertEqual(abstract_text("Abstract: Text."), "Text.")
        self.assertEqual(abstract_text("Abstractions matter."), "Abstractions matter.")
        self.assertEqual(len(abstract_text("word " * 400)), 1999)

    def test_scholarly_parsers_keep_the_whole_abstract(self) -> None:
        parsed = {
            "arxiv": parse_arxiv(load_bytes("arxiv.xml")),
            "crossref": parse_crossref(load_json("crossref.json")),
            "openalex": parse_openalex(load_json("openalex.json")),
            "semantic_scholar": parse_semantic_scholar(load_json("semantic_scholar.json")),
            "europe_pmc": parse_europe_pmc(load_json("europe_pmc.json")),
            "ietf_rfc": parse_ietf_rfc(load_json("ietf_rfc.json")),
        }
        for name, hits in parsed.items():
            with self.subTest(source=name):
                with_abstract = [h for h in hits if h.abstract]
                self.assertTrue(with_abstract)
                for h in with_abstract:
                    self.assertTrue(h.abstract.startswith(h.snippet.rstrip("…")))
                    self.assertFalse(h.abstract.endswith("…"))
        self.assertGreater(len(parsed["arxiv"][0].abstract), 1000)  # the snippet stops at 500

    def test_snippet_is_the_start_of_the_cleaned_abstract(self) -> None:
        fields = abstract_fields("<jats:title>Abstract</jats:title><jats:p>" + "word " * 200 + "</jats:p>")
        self.assertTrue(fields["snippet"].startswith("word word"))
        self.assertTrue(fields["abstract"].startswith(fields["snippet"].rstrip("…")))
        self.assertEqual(abstract_fields("Abstract: 0 < x < 1", markup=False)["abstract"], "0 < x < 1")

    def test_other_parsers_leave_it_empty(self) -> None:
        self.assertFalse(any(h.abstract for h in parse_duckduckgo(load_bytes("duckduckgo.html").decode("utf-8"))))
        self.assertFalse(any(h.abstract for h in parse_github(load_json("github.json"))))


class HelpersTest(unittest.TestCase):
    def test_clean_text(self) -> None:
        self.assertEqual(clean_text("<jats:p>A &amp; <b>B</b>\n  c</jats:p>"), "A & B c")
        self.assertEqual(clean_text("&lt;strong&gt;Bold&lt;/strong&gt; text"), "Bold text")
        self.assertEqual(clean_text('<span class="searchmatch">Retrieval</span>-augmented'), "Retrieval-augmented")
        self.assertEqual(clean_text("<p>one</p><p>two</p>"), "one two")
        self.assertEqual(clean_text("abcdef", max_chars=4), "abc…")
        self.assertEqual(clean_text(None), "")

    def test_clean_text_keeps_comparisons_and_generics(self) -> None:
        self.assertEqual(clean_text("Patients with p &lt; 0.05 and age &gt; 65 were included"),
                         "Patients with p < 0.05 and age > 65 were included")
        self.assertEqual(clean_text("HbA1c <7% and BMI >30"), "HbA1c <7% and BMI >30")
        self.assertEqual(clean_text("<p>Use List&lt;String&gt; instead</p>"), "Use List<String> instead")
        self.assertEqual(clean_text("<code>&lt;div&gt;</code> element"), "<div> element")
        self.assertEqual(clean_text("x &lt;b and c&gt; y"), "x <b and c> y")
        self.assertEqual(clean_text("&lt;jats:p&gt;E. &lt;jats:italic&gt;coli&lt;/jats:italic&gt;&lt;/jats:p&gt;"),
                         "E. coli")

    def test_parse_year(self) -> None:
        self.assertEqual(parse_year("2024-05-01"), 2024)
        self.assertEqual(parse_year(2020), 2020)
        self.assertIsNone(parse_year("n.d."))
        self.assertIsNone(parse_year(True))

    def test_csl_year_month(self) -> None:
        self.assertEqual(csl_year_month({"issued": {"date-parts": [[2015, 5, 27]]}}), (2015, 5))
        self.assertEqual(csl_year_month({"issued": {"date-parts": [[None]]},
                                         "published-online": {"date-parts": [["2014", 13]]}}), (2014, None))
        self.assertEqual(csl_year_month({"issued": "2020"}), (None, None))

    def test_parse_count(self) -> None:
        self.assertEqual(parse_count(12), 12)
        self.assertEqual(parse_count("7"), 7)
        for value in (None, -1, "n/a", True):
            self.assertIsNone(parse_count(value))

    def test_normalize_license(self) -> None:
        for raw in ("CCBY", "cc by", "cc-by", "https://creativecommons.org/licenses/by/4.0/legalcode"):
            self.assertEqual(normalize_license(raw), "cc-by", raw)
        self.assertEqual(normalize_license("CCBYNCND"), "cc-by-nc-nd")
        self.assertEqual(normalize_license("http://creativecommons.org/licenses/by-nc-sa/3.0/"), "cc-by-nc-sa")
        self.assertEqual(normalize_license("https://creativecommons.org/publicdomain/zero/1.0/"), "cc0")
        self.assertEqual(normalize_license("CC0"), "cc0")
        self.assertEqual(normalize_license("publisher-specific-oa"), "publisher-specific-oa")
        self.assertEqual(normalize_license("Other OA"), "other-oa")
        self.assertIsNone(normalize_license("http://doi.wiley.com/10.1002/tdm_license_1.1"))
        self.assertIsNone(normalize_license(""))
        self.assertIsNone(normalize_license(None))

    def test_page_range_scalar_text_and_flags(self) -> None:
        self.assertEqual(page_range("45", "67"), "45-67")
        self.assertEqual(page_range(12, 12), "12")
        self.assertEqual(page_range("e101", None), "e101")
        self.assertIsNone(page_range(None, "9"))
        self.assertEqual(scalar_text(44), "44")
        self.assertEqual(scalar_text(" 1-21\n"), "1-21")
        self.assertIsNone(scalar_text(""))
        self.assertIsNone(scalar_text(True))
        self.assertEqual([parse_flag(v) for v in (True, "Y", "n", "false", "maybe", None)],
                         [True, True, False, False, None, None])

    def test_plain_text_keeps_angle_brackets(self) -> None:
        self.assertEqual(plain_text("<use>  &amp;\n more"), "<use> & more")
        self.assertEqual(plain_text("abcdef", max_chars=4), "abc…")
        self.assertEqual(plain_text(None), "")

    def test_fact_snippet(self) -> None:
        self.assertEqual(fact_snippet(["3 votes", "", "answered"], "a <b> c"), "[3 votes, answered] a <b> c")
        self.assertEqual(fact_snippet(["", ""], "Body"), "Body")
        self.assertEqual(fact_snippet(["1 star"], None), "[1 star]")
        self.assertLessEqual(len(fact_snippet(["x"], "y" * 2000)), 500)


class ParserTest(unittest.TestCase):
    def test_wikipedia(self) -> None:
        hits = parse_mediawiki_search(load_json("wikipedia.json"), "en.wikipedia.org", "Wikipedia")
        self.assertEqual(len(hits), 5)
        self.assertEqual(hits[0].url, "https://en.wikipedia.org/wiki/Retrieval-augmented_generation")
        self.assertNotIn("<span", hits[0].snippet)
        with self.assertRaisesRegex(SourceError, "Wikipedia API error: bad"):
            parse_mediawiki_search({"error": {"info": "bad"}}, "en.wikipedia.org", "Wikipedia")

    def test_wiktionary(self) -> None:
        hits = parse_mediawiki_search(load_json("wiktionary.json"), "en.wiktionary.org", "Wiktionary")
        self.assertEqual([h.title for h in hits], ["serendipity", "serendipity berry", "serendipity berries"])
        self.assertEqual(hits[1].url, "https://en.wiktionary.org/wiki/serendipity_berry")
        self.assertEqual(hits[0].venue, "Wiktionary")
        self.assertNotIn("searchmatch", hits[1].snippet)

    def test_wikidata_sorts_by_search_index_and_falls_back_to_the_id(self) -> None:
        hits = parse_wikidata(load_json("wikidata.json"))
        self.assertEqual([h.title for h in hits], ["Alan Turing", "Turing Award", "Q1088636", "Turing completeness"])
        self.assertEqual(hits[0].url, "https://www.wikidata.org/wiki/Q7251")
        self.assertEqual(hits[0].snippet, "English computer scientist (1912–1954)")
        with self.assertRaises(SourceError):
            parse_wikidata({"error": {"info": "bad"}})

    def test_stackexchange(self) -> None:
        hits = parse_stackexchange(load_json("stackexchange.json"), "stackoverflow")
        self.assertEqual(len(hits), 3)
        self.assertEqual(hits[1].title, "python requests timeout doesn't timeout")
        self.assertTrue(hits[0].url.startswith("https://stackoverflow.com/questions/23267409/"))
        self.assertTrue(hits[0].snippet.startswith("[126 votes, 6 answers, answered] I would like"))
        self.assertEqual(hits[0].year, 2014)
        self.assertEqual(hits[0].venue, "stackoverflow")
        with self.assertRaisesRegex(SourceError, "error 400: bad site"):
            parse_stackexchange({"error_id": 400, "error_message": "bad site"}, "x")

    def test_github(self) -> None:
        hits = parse_github(load_json("github.json"))
        self.assertEqual([h.title for h in hits], ["psf/requests", "urllib3/urllib3", "pallets/werkzeug"])
        self.assertEqual(hits[0].url, "https://github.com/psf/requests")
        self.assertEqual(hits[0].snippet, "[54746 stars, Python] A simple, yet elegant, HTTP library.")
        self.assertEqual(hits[0].year, 2011)
        self.assertEqual(hits[0].authors, ["psf"])
        self.assertTrue(hits[2].snippet.startswith("[") and hits[2].snippet.endswith("]"))

    def test_hackernews_links_the_shared_page_or_the_discussion(self) -> None:
        hits = parse_hackernews(load_json("hackernews.json"))
        self.assertEqual(len(hits), 4)
        self.assertEqual(hits[0].url, "https://phiresky.github.io/blog/2021/hosting-sqlite-databases-on-github-pages/")
        self.assertEqual(hits[0].snippet,
                         "[1812 points, 244 comments] Discussion: https://news.ycombinator.com/item?id=27016630")
        self.assertEqual(hits[0].year, 2021)
        self.assertEqual(hits[3].url, "https://news.ycombinator.com/item?id=1")

    def test_mdn(self) -> None:
        hits = parse_mdn(load_json("mdn.json"))
        self.assertEqual(hits[0].title, "Fetch API")
        self.assertEqual(hits[0].url, "https://developer.mozilla.org/en-US/docs/Web/API/Fetch_API")
        self.assertTrue(hits[0].snippet.startswith("The Fetch API provides"))
        element = parse_mdn({"documents": [{"title": "<use>", "mdn_url": "/x", "summary": "The <use> element"}]})
        self.assertEqual((element[0].title, element[0].snippet), ("<use>", "The <use> element"))
        with self.assertRaisesRegex(SourceError, "API may have changed"):
            parse_mdn({"items": []})

    def test_ietf_rfc(self) -> None:
        hits = parse_ietf_rfc(load_json("ietf_rfc.json"))
        self.assertEqual(len(hits), 3)
        self.assertTrue(hits[0].title.startswith("RFC 2712: Addition of Kerberos"))
        self.assertEqual(hits[0].url, "https://www.rfc-editor.org/rfc/rfc2712")
        self.assertEqual(hits[0].doi, "10.17487/rfc2712")
        self.assertTrue(hits[0].snippet)
        self.assertEqual(build_rfc_phrase('  "HTTP"  semantics? '), "HTTP semantics")
        with self.assertRaises(SourceError):
            build_rfc_phrase("()")

    def test_rfc_phrase_matches_whole_words_lowest_number_first(self) -> None:
        pattern = phrase_pattern("QUIC")
        data = {"objects": [{"rfc_number": 9000, "title": "QUIC: A UDP-Based Transport"},
                            {"rfc_number": 4782, "title": "Quick-Start for TCP"},
                            {"rfc_number": 8999, "title": "Version-Independent Properties of QUIC"}]}
        self.assertEqual([d["rfc_number"] for d in select_rfcs(data, "title", pattern)], [8999, 9000])
        self.assertTrue(phrase_pattern("TLS 1.3").search("Using TLS\n1.3 with HTTP/2"))
        self.assertFalse(phrase_pattern("TLS 1.3").search("TLS 1.30"))

    def test_nvd(self) -> None:
        hits = parse_nvd(load_json("nvd.json"))
        self.assertEqual([h.title.split(":")[0] for h in hits], ["CVE-2014-0160", "CVE-2021-4104", "CVE-2021-45046"])
        heartbleed = hits[0]
        self.assertEqual(heartbleed.title, "CVE-2014-0160: OpenSSL Information Disclosure Vulnerability")
        self.assertEqual(heartbleed.url, "https://nvd.nist.gov/vuln/detail/CVE-2014-0160")
        self.assertTrue(heartbleed.snippet.startswith("[HIGH 7.5] The (1) TLS"))
        self.assertEqual(heartbleed.year, 2014)
        self.assertTrue(hits[1].title.startswith("CVE-2021-4104: JMSAppender in Log4j"))
        self.assertFalse(hits[1].snippet.startswith("["))

    def test_arxiv(self) -> None:
        hits = parse_arxiv(load_bytes("arxiv.xml"))
        self.assertEqual(len(hits), 5)
        first = hits[0]
        self.assertEqual(first.arxiv_id, "2506.06962")
        self.assertEqual(first.url, "https://arxiv.org/abs/2506.06962")
        self.assertTrue(first.title.startswith("AR-RAG"))
        self.assertTrue(first.authors)
        self.assertEqual(first.year, 2025)
        self.assertEqual(first.pdf_url, "https://arxiv.org/pdf/2506.06962")
        self.assertEqual((first.open_access, first.publication_type), (True, "preprint"))

    def test_arxiv_abstracts_are_plain_text(self) -> None:
        feed = ('<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/2401.00001v1</id>'
                '<title>Bounds</title><summary>For 0 &lt; x &lt; 1 and y &gt; 2 we show a&lt;b.</summary>'
                '</entry></feed>').encode()
        self.assertEqual(parse_arxiv(feed)[0].abstract, "For 0 < x < 1 and y > 2 we show a<b.")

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

    def test_semantic_scholar_pdf_and_bibliography(self) -> None:
        closed, free = parse_semantic_scholar(load_json("semantic_scholar.json"))
        self.assertEqual((closed.pdf_url, closed.open_access, closed.license), (None, False, None))
        self.assertEqual(closed.publication_type, "conference-paper")  # Conference beats JournalArticle
        self.assertIsNone(closed.volume)  # the "ArXiv" journal's volume is the arXiv id
        self.assertEqual((free.pdf_url, free.open_access, free.license),
                         ("https://arxiv.org/pdf/2312.10997", True, "cc-by-nc"))
        self.assertEqual((free.publication_type, free.pages), ("article", None))
        journal = {"data": [{"title": "T", "journal": {"name": "Nature", "volume": "596", "pages": " 583-589"},
                             "openAccessPdf": {"url": "https://x.org/p.pdf", "status": "CLOSED"}}]}
        paper = parse_semantic_scholar(journal)[0]
        self.assertEqual((paper.volume, paper.pages, paper.pdf_url), ("596", "583-589", None))

    def test_openalex(self) -> None:
        hits = parse_openalex(load_json("openalex.json"))
        self.assertEqual(len(hits), 3)
        self.assertEqual(hits[0].doi, "10.18653/2026.findings-aacl.151")
        self.assertTrue(hits[0].snippet.startswith("Large language models"))
        self.assertEqual(abstract_from_inverted_index({"b": [1], "a": [0, 2]}), "a b a")
        self.assertEqual([h.citation_count for h in hits], [42, 7, 0])

    def test_openalex_pdf_and_bibliography(self) -> None:
        paper, journal, chapter = parse_openalex(load_json("openalex.json"))
        self.assertEqual((paper.pdf_url, paper.open_access, paper.license),
                         ("https://aclanthology.org/2026.findings-aacl.151.pdf", True, "cc-by"))
        self.assertEqual((paper.publication_type, paper.pages, paper.publisher),
                         ("conference-paper", "2991-3003", None))
        self.assertEqual((journal.volume, journal.issue, journal.pages), ("44", "2", "1-52"))
        self.assertEqual((journal.publisher, journal.publication_type),
                         ("Association for Computing Machinery", "article"))
        self.assertEqual(journal.pdf_url, "https://arxiv.org/pdf/2408.08921")  # the best open copy
        self.assertEqual(chapter.license, "cc-by-nc-nd")
        closed = {"results": [{"display_name": "T", "open_access": {"is_oa": False},
                               "best_oa_location": {"is_oa": False, "pdf_url": "https://x.org/p.pdf"}}]}
        self.assertEqual((parse_openalex(closed)[0].pdf_url, parse_openalex(closed)[0].open_access), (None, False))

    def test_crossref(self) -> None:
        hits = parse_crossref(load_json("crossref.json"))
        self.assertEqual(hits[0].doi, "10.5040/9781350865778")
        self.assertEqual(hits[0].url, "https://doi.org/10.5040/9781350865778")
        self.assertEqual(hits[0].year, 2024)
        self.assertEqual(hits[0].citation_count, 1)

    def test_crossref_bibliography_without_pdfs(self) -> None:
        book, chapter, preprint = parse_crossref(load_json("crossref.json"))
        self.assertEqual([h.pdf_url for h in (book, chapter, preprint)], [None, None, None])  # text-mining links
        self.assertEqual([h.open_access for h in (book, chapter, preprint)], [None, None, None])
        self.assertEqual((book.publisher, book.publication_type), ("Packt", None))  # Crossref type "other"
        self.assertEqual((chapter.pages, chapter.license), ("123-156", None))  # a tdm licence names none
        self.assertEqual((preprint.publication_type, preprint.license), ("preprint", "cc-by"))

    def test_europe_pmc(self) -> None:
        hits = parse_europe_pmc(load_json("europe_pmc.json"))
        self.assertEqual(hits[0].url, "https://europepmc.org/article/PMC/PMC13657966")
        self.assertEqual(hits[0].authors[:3], ["Jannat", "Charlie Dil", "Tom Arodz"])
        self.assertEqual(hits[0].year, 2026)
        self.assertEqual(hits[0].citation_count, 0)

    def test_europe_pmc_free_pdfs_only(self) -> None:
        free, subscription, preprint = parse_europe_pmc(load_json("europe_pmc.json"))
        self.assertEqual(free.pdf_url, "https://europepmc.org/articles/PMC13657966?pdf=render")
        self.assertEqual((free.open_access, free.license, free.volume), (True, "cc-by", "11"))
        self.assertEqual(free.publication_type, "article")
        self.assertEqual((subscription.pdf_url, subscription.open_access, subscription.pages), (None, False, "1919972"))
        self.assertEqual((preprint.publication_type, preprint.publisher), ("preprint", "Preprints.org"))
        paid = {"resultList": {"result": [{"title": "T", "fullTextUrlList": {"fullTextUrl": [
            {"availabilityCode": "S", "documentStyle": "pdf", "url": "https://x.org/p.pdf"}]}}]}}
        self.assertIsNone(parse_europe_pmc(paid)[0].pdf_url)

    def test_europe_pmc_queries(self) -> None:
        self.assertEqual(
            build_europe_pmc_query("Jumper and AlphaFold"),
            '(TITLE_ABS:"Jumper" OR AUTH:"Jumper") AND (TITLE_ABS:"AlphaFold" OR AUTH:"AlphaFold")',
        )
        self.assertEqual(build_europe_pmc_query("off-target"), '(TITLE_ABS:"off-target" OR AUTH:"off-target")')
        with self.assertRaises(SourceError):
            build_europe_pmc_query('"()"')
        self.assertEqual(build_europe_pmc_title_query('gut "microbiome" and depression'),
                         'TITLE:"gut microbiome and depression"')
        self.assertIsNone(build_europe_pmc_title_query("crispr"))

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


class RegistryTest(unittest.TestCase):
    def test_one_group_per_kind_in_registry_order(self) -> None:
        self.assertEqual(list(GROUPS), ["web", "reference", "academic", "technical", "standards", "ai", "all"])
        self.assertEqual(GROUPS["reference"], ["wikipedia", "wikidata", "wiktionary"])
        self.assertEqual(GROUPS["technical"], ["stackexchange", "github", "hackernews", "mdn"])
        self.assertEqual(GROUPS["standards"], ["ietf_rfc", "nvd"])
        self.assertEqual(GROUPS["all"], list(SOURCES))

    def test_groups_expand_and_skip_sources_without_their_required_key(self) -> None:
        config = offline_config()
        names = [s.name for s in resolve_sources(["academic", "arxiv", "wikipedia"], config)]
        self.assertEqual(names, [*GROUPS["academic"], "wikipedia"])
        self.assertNotIn("google_ai", [s.name for s in resolve_sources("all", config)])
        self.assertIn("google_ai", [s.name for s in resolve_sources("all", offline_config(google_api_key="k"))])
        self.assertEqual([s.name for s in resolve_sources("arxiv", config)], ["arxiv"])

    def test_unknown_and_unusable_names(self) -> None:
        config = offline_config()
        with self.assertRaisesRegex(ValueError, "Unknown source 'nope'"):
            resolve_sources(["nope"], config)
        with self.assertRaisesRegex(ValueError, "google_ai.*needs an API key \\(google_api_key\\)"):
            resolve_sources(["google_ai"], config)
        with self.assertRaisesRegex(ValueError, "No usable source"):
            resolve_sources(["ai"], config)
        with self.assertRaises(ValueError):
            resolve_sources([], config)

    def test_list_sources_reports_key_state(self) -> None:
        infos = {i.name: i for i in list_sources(offline_config(semantic_scholar_api_key="k"))}
        self.assertEqual(infos["semantic_scholar"].note, "API key set")
        self.assertIn("no API key", infos["openalex"].note)
        self.assertEqual(infos["google_ai"].note, "API key required, not found")
        self.assertEqual(infos["arxiv"].note, "")
        self.assertEqual(infos["duckduckgo"].upstream, "bing")

    def test_list_sources_structured_fields(self) -> None:
        config = offline_config(default_sources=["academic"], source_weights={"arxiv": 0.5})
        infos = {i.name: i for i in list_sources(config)}
        google = infos["google_ai"]
        self.assertEqual((google.usable, google.key_required, google.key_set, google.billed),
                         (False, True, False, True))
        self.assertEqual((google.default_weight, google.weight), (2.0, 2.0))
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
        benchmarked = {
            "semantic_scholar": 1.5, "openalex": 1.5, "arxiv": 1.0, "crossref": 1.0,
            "europe_pmc": 0.75, "wikipedia": 0.5, "duckduckgo": 1.0,
            "wikidata": 0.5, "wiktionary": 0.5, "stackexchange": 1.0, "github": 0.75,
            "hackernews": 1.5, "mdn": 1.0, "ietf_rfc": 1.25, "nvd": 0.75,
        }
        self.assertEqual({name: weights[name] for name in benchmarked}, benchmarked)

    def test_usable_sources(self) -> None:
        names = usable_sources(offline_config())
        infos = list_sources(offline_config(), usable_only=True)
        self.assertNotIn("google_ai", names)
        self.assertIn("wikipedia", names)
        self.assertEqual([i.name for i in infos], names)
        self.assertEqual(names, [n for n in SOURCES if n in names])
        self.assertIn("google_ai", usable_sources(offline_config(google_api_key="k")))


class SourceBaseTest(unittest.TestCase):
    def test_a_key_shortens_the_interval_where_the_api_allows_it(self) -> None:
        self.assertEqual(SOURCES["nvd"].interval(offline_config()), 6.0)
        self.assertEqual(SOURCES["nvd"].interval(offline_config(nvd_api_key="k")), 0.6)
        self.assertEqual(SOURCES["github"].interval(offline_config(github_token="t")), 2.0)
        self.assertEqual(SOURCES["arxiv"].interval(offline_config()), 3.0)

    def test_requests_are_spaced_by_the_interval_in_use(self) -> None:
        source = SOURCES["nvd"]
        with patch("webminisearch.sources.base.get_json", return_value={"totalResults": 0}), \
                patch.object(source.throttle, "hold", wraps=source.throttle.hold) as hold, \
                patch("webminisearch._net.time.sleep"):
            source.search("openssl", 3, offline_config(nvd_api_key="k"))
        hold.assert_called_once_with(0.6)

    def test_an_answer_that_is_not_an_object_is_a_source_error(self) -> None:
        for answer, kind in ((None, "null"), ([], "list")):
            with self.subTest(kind=kind), patch("webminisearch.sources.base.get_json", return_value=answer):
                with self.assertRaisesRegex(SourceError, f"JSON {kind} instead of an object"):
                    SOURCES["hackernews"].search("q", 3, offline_config())

    def test_run_cuts_and_marks_the_hits(self) -> None:
        with patch.object(SOURCES["hackernews"], "search",
                          return_value=[hit("https://a.org"), hit("https://b.org"), hit("https://c.org")]):
            found = SOURCES["hackernews"].run("q", 2, offline_config())
        self.assertEqual((found.query, found.source, found.kind), ("q", "hackernews", "technical"))
        self.assertEqual([(h.url, h.rank, h.source, h.query) for h in found.hits],
                         [("https://a.org", 1, "hackernews", "q"), ("https://b.org", 2, "hackernews", "q")])

    def test_collect_unique_stops_when_the_list_is_full(self) -> None:
        asked: list[int] = []

        def batches():  # noqa: ANN202
            for n in (1, 2, 3):
                asked.append(n)
                yield [hit(f"https://{n}.org"), hit("https://dup.org")]

        self.assertEqual([h.url for h in collect_unique(batches(), 3)],
                         ["https://1.org", "https://dup.org", "https://2.org"])
        self.assertEqual(asked, [1, 2])


class DuckDuckGoSourceTest(unittest.TestCase):
    def setUp(self) -> None:
        no_throttle_waits(self)

    def test_request_uses_get_browser_agent_region_and_safesearch(self) -> None:
        page = (INPUT_DIR / "duckduckgo.html").read_bytes()
        with patch("webminisearch.sources.base.get", return_value=page) as fake:
            hits = SOURCES["duckduckgo"].search(
                "q", 2, offline_config(duckduckgo_region="it-it", duckduckgo_safesearch="off"))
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


def _pmc_response(*dois: str) -> dict:
    return {"resultList": {"result": [{"title": d, "doi": d} for d in dois]}}


class EuropePmcSourceTest(unittest.TestCase):
    def test_title_phrase_hits_lead_and_duplicates_are_dropped(self) -> None:
        responses = [_pmc_response("10.1000/a", "10.1000/b"), _pmc_response("10.1000/c", "10.1000/a", "10.1000/d")]
        with patch.object(SOURCES["europe_pmc"], "_get_json", side_effect=responses) as fake:
            hits = SOURCES["europe_pmc"].search("protein structure", 3, offline_config())
        self.assertEqual([h.doi for h in hits], ["10.1000/a", "10.1000/b", "10.1000/c"])
        queries = [c.args[1]["query"] for c in fake.call_args_list]
        self.assertEqual(queries[0], 'TITLE:"protein structure"')
        self.assertTrue(queries[1].startswith('(TITLE_ABS:"protein"'))

    def test_full_title_page_skips_the_second_request(self) -> None:
        with patch.object(SOURCES["europe_pmc"], "_get_json",
                          return_value=_pmc_response("10.1000/a", "10.1000/b")) as fake:
            hits = SOURCES["europe_pmc"].search("protein structure", 2, offline_config())
        self.assertEqual(len(hits), 2)
        self.assertEqual(fake.call_count, 1)

    def test_one_word_makes_one_request(self) -> None:
        with patch.object(SOURCES["europe_pmc"], "_get_json", return_value=_pmc_response("10.1000/a")) as fake:
            SOURCES["europe_pmc"].search("crispr", 5, offline_config())
        self.assertEqual(fake.call_count, 1)
        self.assertEqual(fake.call_args.args[1]["query"], '(TITLE_ABS:"crispr" OR AUTH:"crispr")')


class StackExchangeSourceTest(unittest.TestCase):
    def test_request_names_the_site_and_key_and_honours_backoff(self) -> None:
        config = offline_config(stackexchange_site="superuser", stackexchange_api_key="k")
        response = {"items": [], "backoff": 3}
        with patch.object(SOURCES["stackexchange"], "_get_json", return_value=response) as fake, \
                patch.object(SOURCES["stackexchange"].throttle, "defer") as defer:
            SOURCES["stackexchange"].search("git undo", 4, config)
        params = fake.call_args.args[1]
        self.assertEqual((params["site"], params["key"], params["pagesize"], params["filter"]),
                         ("superuser", "k", 4, "withbody"))
        defer.assert_called_once_with(3)

    def test_no_key_and_no_backoff(self) -> None:
        with patch.object(SOURCES["stackexchange"], "_get_json", return_value={"items": []}) as fake, \
                patch.object(SOURCES["stackexchange"].throttle, "defer") as defer:
            SOURCES["stackexchange"].search("q", 2, offline_config())
        self.assertIsNone(fake.call_args.args[1]["key"])
        defer.assert_not_called()


class GitHubSourceTest(unittest.TestCase):
    def test_token_goes_in_the_authorization_header(self) -> None:
        with patch.object(SOURCES["github"], "_get_json", return_value={"items": []}) as fake:
            SOURCES["github"].search("q", 3, offline_config(github_token="t"))
            self.assertEqual(fake.call_args.kwargs["headers"]["Authorization"], "Bearer t")
            SOURCES["github"].search("q", 3, offline_config())
            self.assertNotIn("Authorization", fake.call_args.kwargs["headers"])
        self.assertEqual(fake.call_args.args[1], {"q": "q", "per_page": 3})


def _rfc_response(*numbers: int) -> dict:
    return {"objects": [{"rfc_number": n, "title": f"HTTP semantics {n}", "abstract": f"About HTTP semantics {n}"}
                        for n in numbers]}


class IetfRfcSourceTest(unittest.TestCase):
    def test_title_matches_lead_then_abstract_matches_fill_the_list(self) -> None:
        with patch.object(SOURCES["ietf_rfc"], "_get_json",
                          side_effect=[_rfc_response(9110), _rfc_response(9460, 9110, 9114)]) as fake:
            hits = SOURCES["ietf_rfc"].search("HTTP semantics", 3, offline_config())
        self.assertEqual([h.doi for h in hits], ["10.17487/rfc9110", "10.17487/rfc9114", "10.17487/rfc9460"])
        first, second = (c.args[1] for c in fake.call_args_list)
        self.assertEqual((first["title__icontains"], first["order_by"], first["limit"], first["type"]),
                         ("HTTP semantics", "id", 100, "rfc"))
        self.assertEqual(second["abstract__icontains"], "HTTP semantics")

    def test_full_title_page_skips_the_abstract(self) -> None:
        with patch.object(SOURCES["ietf_rfc"], "_get_json", return_value=_rfc_response(1, 2)) as fake:
            SOURCES["ietf_rfc"].search("http semantics", 2, offline_config())
        self.assertEqual(fake.call_count, 1)


def _nvd_response(total: int, *ids: str) -> dict:
    return {"totalResults": total, "vulnerabilities": [{"cve": {"id": i}} for i in ids]}


class NvdSourceTest(unittest.TestCase):
    def test_cve_ids_are_fetched_directly(self) -> None:
        with patch.object(SOURCES["nvd"], "_get_json",
                          side_effect=[_nvd_response(1, "CVE-2021-44228"), _nvd_response(1, "CVE-2024-3094")]) as fake:
            hits = SOURCES["nvd"].search("cve-2021-44228 and CVE-2024-3094, CVE-2021-44228", 5,
                                         offline_config(nvd_api_key="k"))
        self.assertEqual([c.args[1] for c in fake.call_args_list],
                         [{"cveId": "CVE-2021-44228"}, {"cveId": "CVE-2024-3094"}])
        self.assertEqual(fake.call_args.kwargs["headers"], {"apiKey": "k"})
        self.assertEqual(len(hits), 2)

    def test_many_matches_fetch_the_newest_page_newest_first(self) -> None:
        responses = [_nvd_response(705, "CVE-1999-0428", "CVE-2000-0535"),
                     _nvd_response(705, "CVE-2026-1", "CVE-2026-2")]
        with patch.object(SOURCES["nvd"], "_get_json", side_effect=responses) as fake:
            hits = SOURCES["nvd"].search("openssl", 2, offline_config())
        first, second = (c.args[1] for c in fake.call_args_list)
        self.assertEqual(first, {"keywordSearch": "openssl", "resultsPerPage": 2})
        self.assertEqual(second["startIndex"], 703)
        self.assertIsNone(fake.call_args.kwargs["headers"])
        self.assertEqual([h.url.rsplit("/", 1)[1] for h in hits], ["CVE-2026-2", "CVE-2026-1"])

    def test_one_page_of_matches_makes_one_request(self) -> None:
        with patch.object(SOURCES["nvd"], "_get_json",
                          return_value=_nvd_response(2, "CVE-2021-1", "CVE-2022-1")) as fake:
            hits = SOURCES["nvd"].search("log4j jndi", 5, offline_config())
        self.assertEqual(fake.call_count, 1)
        self.assertEqual(hits[0].url.rsplit("/", 1)[1], "CVE-2022-1")


class MediaWikiSourceTest(unittest.TestCase):
    def test_each_site_follows_the_wikimedia_language(self) -> None:
        config = offline_config(wikimedia_language="it")
        cases = {"wikipedia": "https://it.wikipedia.org/w/api.php", "wiktionary": "https://it.wiktionary.org/w/api.php"}
        for name, url in cases.items():
            with self.subTest(source=name), \
                    patch.object(SOURCES[name], "_get_json", return_value={"query": {"search": []}}) as fake:
                SOURCES[name].search("q", 3, config)
                self.assertEqual(fake.call_args.args[0], url)
                self.assertEqual(fake.call_args.args[1]["srlimit"], 3)
        with patch.object(SOURCES["wikidata"], "_get_json", return_value={}) as fake:
            self.assertEqual(SOURCES["wikidata"].search("q", 3, config), [])
        self.assertEqual(fake.call_args.args[1]["wbetlanguage"], "it")


class MinimumRetriesTest(unittest.TestCase):
    def setUp(self) -> None:
        no_throttle_waits(self)

    def test_semantic_scholar_keeps_its_retries_when_config_has_none(self) -> None:
        config = offline_config(max_retries=0)
        with patch("webminisearch.sources.base.get_json", return_value={"data": []}) as fake:
            SOURCES["semantic_scholar"].search("q", 3, config)
            self.assertEqual(fake.call_args.kwargs["max_retries"], 3)
            SOURCES["crossref"].search("q", 3, config)
            self.assertEqual(fake.call_args.kwargs["max_retries"], 0)
        self.assertEqual(SOURCES["semantic_scholar"].retries(offline_config(max_retries=5)), 5)


if __name__ == "__main__":
    unittest.main()
