from __future__ import annotations

import io
import json
import shutil
import unittest
from contextlib import redirect_stdout
from typing import get_args
from unittest.mock import patch

from _support import OUTPUT_DIR, ROOT, setUpModule, tearDownModule, use_offline_config  # noqa: F401

from webminisearch.__main__ import build_parser
from webminisearch.config import SearchConfig
from webminisearch.engine import SearchError
from webminisearch.models import (
    AiAnswer,
    BibEntry,
    QueryRanking,
    RankedResult,
    SearchReport,
    SourceFailure,
    SourceInfo,
)
from webminisearch.render import (
    REPORT_FORMATS,
    SOURCE_FORMATS,
    ReportFormat,
    SourceFormat,
    escape_markdown,
    format_ranks,
    listed_groups,
    metadata_parts,
    render_bibtex,
    render_markdown,
    render_report,
    render_source_list,
    render_sources,
    render_sources_json,
)


def sample_report() -> SearchReport:
    result = RankedResult(
        key="url:x.org", global_rank=1, score=0.0328, title="Title | with [pipe]", url="https://x.org",
        snippet="A snippet.", appearances=2, sources=["alpha", "beta"],
        per_query=[
            QueryRanking("q one", 1, 0.0164, {"alpha": 1}),
            QueryRanking("q two", 1, 0.0164, {"beta": 1}),
        ],
        authors=["A", "B", "C", "D"], year=2024, venue="Venue", doi="10.1/x", citation_count=321,
    )
    return SearchReport(
        queries=["q one", "q two"], sources=["alpha", "beta"], results=[result],
        failures=[SourceFailure("gamma", "q one", "HTTP 429: rate limited")],
        lists_total=6, lists_ok=5, rrf_k=60, max_results=10,
    )


BIB_TEXT = "@article{a2024title,\n  author = {A},\n  title = {Title},\n  year = {2024}\n}"


def bib_report() -> SearchReport:
    report = sample_report()
    report.results[0].bibtex = BibEntry("a2024title", "article", BIB_TEXT, "metadata",
                                        "DOI 10.1234/x lookup failed: HTTP 503")
    return report


class RenderTest(unittest.TestCase):
    def test_markdown_report(self) -> None:
        text = render_markdown(sample_report())
        self.assertIn("| 1 | [Title \\| with \\[pipe\\]](<https://x.org>) | 0.0328 | 2/5 | q1: alpha 1 · q2: beta 1 |", text)
        self.assertIn("A, B, C et al. · Venue · 2024 · 321 citations · DOI 10.1/x", text)
        self.assertIn("- `gamma` for `q one`: `HTTP 429: rate limited`", text)
        self.assertNotIn("—", text)
        self.assertNotIn("PDF:", text)

    def test_markdown_shows_the_pdf_and_bibliographic_details(self) -> None:
        report = sample_report()
        result = report.results[0]
        result.pdf_url, result.open_access, result.license = "https://x.org/p.pdf", True, "cc-by"
        result.volume, result.issue, result.pages, result.publisher = "44", "2", "1-52", "ACM"
        text = render_markdown(report)
        self.assertIn("<https://x.org>  \nPDF: <https://x.org/p.pdf>  \n", text)
        self.assertIn("Venue · vol. 44(2) · pp. 1-52 · ACM · 2024 · 321 citations · open access (cc-by) "
                      "· DOI 10.1/x", text)

    def test_metadata_parts_skip_a_publisher_that_repeats_the_venue(self) -> None:
        result = sample_report().results[0]
        result.authors, result.venue, result.publisher = [], "Preprints.org", "preprints.org"
        result.issue, result.pages, result.open_access = "3", "1919972", False
        self.assertEqual(metadata_parts(result)[:3], ["Preprints.org", "no. 3", "p. 1919972"])
        self.assertNotIn("open access", " ".join(metadata_parts(result)))

    def test_markdown_shows_titles_snippets_and_errors_as_written(self) -> None:
        report = sample_report()
        report.results[0].title = "<use> and __init__"
        report.results[0].snippet = "Use List<String> & *not* arrays"
        report.failures = [SourceFailure("gamma", "q `one`", "HTTP 403: <html>\n<body>blocked</body>")]
        text = render_markdown(report)
        self.assertIn("[\\<use\\> and \\_\\_init\\_\\_](<https://x.org>)", text)
        self.assertIn("### 1. \\<use\\> and \\_\\_init\\_\\_", text)
        self.assertIn("Use List\\<String\\> \\& \\*not\\* arrays", text)
        self.assertIn("- `gamma` for `` q `one` ``: `HTTP 403: <html> <body>blocked</body>`", text)
        self.assertEqual(escape_markdown("a\n|b"), "a \\|b")

    def test_format_ranks_and_sources(self) -> None:
        report = sample_report()
        self.assertEqual(format_ranks(report.results[0], report), "q1: alpha 1 · q2: beta 1")
        text = render_sources([SourceInfo("duckduckgo", "web", "d", "bing", usable=True, groups=["web", "all"])])
        self.assertIn("| `duckduckgo` | web | bing | yes |  |", text)
        self.assertIn("| Source | Kind | Results from | Usable | Note |", text)

    def test_sources_json_and_groups_of_the_listed_sources(self) -> None:
        infos = [SourceInfo("arxiv", "academic", "d", "arxiv", usable=True, groups=["academic", "all"])]
        data = json.loads(render_sources_json(infos))
        self.assertEqual(data["groups"], {"academic": ["arxiv"], "all": ["arxiv"]})
        self.assertEqual(data["sources"][0]["name"], "arxiv")
        self.assertIs(data["sources"][0]["usable"], True)
        self.assertIsNone(data["sources"][0]["key_set"])
        self.assertNotIn("available", data["sources"][0])
        text = render_sources(infos)
        self.assertIn("- `academic`: arxiv\n", text)
        self.assertNotIn("`web`", text)

    def test_groups_keep_the_registry_order_with_all_last(self) -> None:
        infos = [SourceInfo(n, k, "d", n, groups=[k, "all"])
                 for n, k in (("w", "web"), ("r", "reference"), ("a", "academic"), ("a2", "academic"))]
        self.assertEqual(list(listed_groups(infos)), ["web", "reference", "academic", "all"])
        self.assertEqual(listed_groups(infos)["academic"], ["a", "a2"])

    def test_format_tables(self) -> None:
        self.assertEqual(tuple(REPORT_FORMATS), get_args(ReportFormat))
        self.assertEqual(tuple(SOURCE_FORMATS), get_args(SourceFormat))
        self.assertTrue(render_report(sample_report(), "json").endswith("}\n"))
        self.assertTrue(render_source_list([], "json").endswith("}\n"))
        with self.assertRaisesRegex(ValueError, "output_format must be one of markdown, json, bibtex"):
            render_report(sample_report(), "xml")

    def test_json_round_trip(self) -> None:
        data = json.loads(sample_report().to_json())
        self.assertEqual(data["results"][0]["per_query"][1]["source_ranks"], {"beta": 1})
        self.assertIsNone(data["results"][0]["bibtex"])

    def test_bibtex_in_markdown_json_and_bib(self) -> None:
        report = bib_report()
        text = render_markdown(report)
        self.assertIn("BibTeX from the sources' metadata (DOI 10.1234/x lookup failed: HTTP 503):\n\n"
                      "```bibtex\n" + BIB_TEXT + "\n```", text)
        self.assertEqual(json.loads(report.to_json())["results"][0]["bibtex"]["origin"], "metadata")
        self.assertEqual(render_bibtex(report), BIB_TEXT + "\n")
        self.assertEqual(render_bibtex(sample_report()), "")


class _OfflineConfig(unittest.TestCase):
    """Keep the user's config.json and secrets.json out of the tests."""

    def setUp(self) -> None:
        use_offline_config(self)

    def tearDown(self) -> None:
        from webminisearch import logger

        logger.set_backend("silent")


class CliTest(_OfflineConfig):
    def test_parser(self) -> None:
        args = build_parser().parse_args(
            ["search", "a", "b", "--sources", "web", "arxiv", "--max-results", "5", "--format", "json", "--rrf-k", "10"]
        )
        self.assertEqual(args.queries, ["a", "b"])
        self.assertEqual(args.sources, ["web", "arxiv"])
        self.assertEqual((args.max_results, args.format, args.rrf_k), (5, "json", 10))
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()), patch("sys.stderr", io.StringIO()):
            build_parser().parse_args(["search"])

    def test_search_writes_report_to_file(self) -> None:
        OUTPUT_DIR.mkdir(exist_ok=True)
        target = OUTPUT_DIR / "cli" / "report.json"
        shutil.rmtree(target.parent, ignore_errors=True)
        args = build_parser().parse_args(["search", "q", "--format", "json", "--rrf-k", "7", "--output", str(target)])
        with patch("webminisearch.engine.search", return_value=sample_report()) as fake:
            args.func(args)
        self.assertEqual(fake.call_args[0][3].rrf_k, 7)
        self.assertEqual(fake.call_args.kwargs["bibtex"], "off")
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["rrf_k"], 60)

    def test_bibtex_abstracts_flag(self) -> None:
        args = build_parser().parse_args(["search", "q", "--format", "bibtex", "--bibtex-abstracts"])
        out = io.StringIO()
        with patch("webminisearch.engine.search", return_value=bib_report()) as fake, redirect_stdout(out):
            args.func(args)
        self.assertEqual(fake.call_args.kwargs["bibtex"], "abstracts")
        self.assertEqual(out.getvalue(), BIB_TEXT + "\n")

    def test_bibtex_format_and_flag(self) -> None:
        target = OUTPUT_DIR / "cli_bib" / "report.bib"
        shutil.rmtree(target.parent, ignore_errors=True)
        args = build_parser().parse_args(["search", "q", "--format", "bibtex", "--output", str(target)])
        with patch("webminisearch.engine.search", return_value=bib_report()) as fake:
            args.func(args)
            self.assertEqual(fake.call_args.kwargs["bibtex"], "entries")
            self.assertEqual(target.read_text(encoding="utf-8"), BIB_TEXT + "\n")
            args = build_parser().parse_args(["search", "q", "--bibtex"])
            out = io.StringIO()
            with redirect_stdout(out):
                args.func(args)
        self.assertEqual(fake.call_args.kwargs["bibtex"], "entries")
        self.assertIn("```bibtex\n@article{a2024title,", out.getvalue())

    def test_search_prints_report_to_stdout(self) -> None:
        args = build_parser().parse_args(["search", "q"])
        out = io.StringIO()
        with patch("webminisearch.engine.search", return_value=sample_report()), redirect_stdout(out):
            args.func(args)
        self.assertTrue(out.getvalue().startswith("# Search results"))

    def test_sources_prints_usable_json(self) -> None:
        args = build_parser().parse_args(["sources", "--format", "json", "--usable-only"])
        self.assertEqual((args.format, args.usable_only), ("json", True))
        out = io.StringIO()
        with redirect_stdout(out):
            args.func(args)
        data = json.loads(out.getvalue())
        self.assertTrue(data["sources"])
        self.assertTrue(all(s["usable"] for s in data["sources"]))
        self.assertNotIn("google_ai", [s["name"] for s in data["sources"]])
        self.assertFalse(build_parser().parse_args(["sources"]).usable_only)

    def test_search_failure_exits_with_1(self) -> None:
        args = build_parser().parse_args(["search", "q", "--output", str(OUTPUT_DIR / "never.md")])
        with patch("webminisearch.engine.search", side_effect=SearchError("all failed")), \
                patch("webminisearch.__main__.log_error") as error:
            with self.assertRaises(SystemExit) as ctx:
                args.func(args)
        self.assertEqual(ctx.exception.code, 1)
        self.assertEqual(error.call_args[0][0], "Error: all failed")

    def test_a_missing_config_file_is_an_error(self) -> None:
        args = build_parser().parse_args(["search", "q", "--config", str(OUTPUT_DIR / "missing.json")])
        missing = FileNotFoundError(f"Configuration file not found: {OUTPUT_DIR / 'missing.json'}")
        with patch("webminisearch.config.SearchConfig.load", side_effect=missing), \
                patch("webminisearch.__main__.log_error") as error, patch("webminisearch.engine.search") as fake:
            with self.assertRaises(SystemExit):
                args.func(args)
        fake.assert_not_called()
        self.assertIn("FileNotFoundError: Configuration file not found", error.call_args[0][0])


class _FakeMcp:
    def __init__(self) -> None:
        self.tools: dict = {}

    def tool(self):  # noqa: ANN201
        def register(func):  # noqa: ANN001, ANN202
            self.tools[func.__name__] = func
            return func
        return register


class McpTest(unittest.TestCase):
    def setUp(self) -> None:
        from webminisearch.mcp_tools import register_tools

        self.mcp = _FakeMcp()
        register_tools(self.mcp)

    def test_tools_are_registered(self) -> None:
        self.assertEqual(set(self.mcp.tools), {"webminisearch_search", "webminisearch_list_sources"})

    def test_search_formats(self) -> None:
        search = self.mcp.tools["webminisearch_search"]
        with patch("webminisearch.engine.search", return_value=sample_report()) as fake:
            self.assertTrue(search(["q"]).startswith("# Search results"))
            self.assertEqual(json.loads(search(["q"], ["web"], 5, "json"))["max_results"], 10)
        self.assertEqual(fake.call_args[0], (["q"], ["web"], 5))
        self.assertEqual(fake.call_args.kwargs["bibtex"], "off")

    def test_search_bibtex(self) -> None:
        search = self.mcp.tools["webminisearch_search"]
        with patch("webminisearch.engine.search", return_value=bib_report()) as fake:
            self.assertEqual(search(["q"], output_format="bibtex"), BIB_TEXT + "\n")
            self.assertEqual(fake.call_args.kwargs["bibtex"], "entries")
            search(["q"], output_format="bibtex", bibtex="abstracts")
            self.assertEqual(fake.call_args.kwargs["bibtex"], "abstracts")
            data = json.loads(search(["q"], output_format="json", bibtex="abstracts"))
        self.assertEqual(fake.call_args.kwargs["bibtex"], "abstracts")
        self.assertEqual(data["results"][0]["bibtex"]["key"], "a2024title")

    def test_parameters_are_typed_for_the_schema(self) -> None:
        from typing import get_type_hints

        from webminisearch.bibtex import BibtexMode

        hints = get_type_hints(self.mcp.tools["webminisearch_search"])
        self.assertEqual(get_args(hints["output_format"]), get_args(ReportFormat))
        self.assertEqual(get_args(hints["bibtex"]), get_args(BibtexMode))
        self.assertEqual(get_args(get_type_hints(self.mcp.tools["webminisearch_list_sources"])["output_format"]),
                         get_args(SourceFormat))
        self.assertIn("'technical'", self.mcp.tools["webminisearch_search"].__doc__)

    def test_errors_become_tool_errors(self) -> None:
        from mcp.server.mcpserver.exceptions import ToolError

        search = self.mcp.tools["webminisearch_search"]
        with patch("webminisearch.engine.search", side_effect=SearchError("all failed")):
            with self.assertRaisesRegex(ToolError, "^all failed$"):
                search(["q"])
        with self.assertRaisesRegex(ToolError, "output_format"):
            search(["q"], output_format="xml")

    def test_list_sources(self) -> None:
        from mcp.server.mcpserver.exceptions import ToolError

        list_tool = self.mcp.tools["webminisearch_list_sources"]
        with patch("webminisearch.config.SearchConfig.load", return_value=SearchConfig()):
            self.assertIn("| `arxiv` | academic |", list_tool())
            every = json.loads(list_tool("json"))["sources"]
            usable = json.loads(list_tool("json", usable_only=True))["sources"]
        self.assertIn("google_ai", [s["name"] for s in every])
        self.assertEqual([s["name"] for s in usable], [s["name"] for s in every if s["usable"]])
        with self.assertRaisesRegex(ToolError, "output_format"):
            list_tool("xml")


class GuiTest(_OfflineConfig):
    APP = str(ROOT / "webminisearch" / "gui" / "app.py")
    MODELS = ["gemini-a", "gemini-x"]

    def setUp(self) -> None:
        super().setUp()
        import streamlit as st

        st.cache_data.clear()
        self.addCleanup(st.cache_data.clear)
        lister = patch("webminisearch.ai_client.list_google_models", return_value=self.MODELS)
        self.list_models = lister.start()
        self.addCleanup(lister.stop)

    def _app(self):  # noqa: ANN202
        from streamlit.testing.v1 import AppTest

        return AppTest.from_file(self.APP, default_timeout=30)

    def test_search_shows_results_and_failures(self) -> None:
        with patch("webminisearch.engine.search", return_value=sample_report()) as fake:
            at = self._app().run()
            self.assertFalse(at.exception)
            at.multiselect(key="sources").set_value(["arxiv", "wikipedia"])
            at.number_input(key="rrf_k").set_value(10)
            at.text_area(key="queries").set_value("q one\n\nq two")
            at.button(key="search").click().run()
        self.assertFalse(at.exception)
        queries, sources = fake.call_args[0][:2]
        self.assertEqual(queries, ["q one", "q two"])
        self.assertEqual(sources, ["arxiv", "wikipedia"])
        self.assertEqual(fake.call_args.kwargs["config"].rrf_k, 10)
        self.assertEqual(fake.call_args.kwargs["bibtex"], "off")
        self.assertFalse(at.code)
        self.assertNotIn("Download BibTeX", [b.label for b in at.get("download_button")])
        self.assertEqual(len(at.dataframe[0].value), 1)
        self.assertIn("pdf", at.dataframe[0].value.columns)
        self.assertIn("`HTTP 429: rate limited`", at.warning[0].value)
        self.assertEqual(at.metric[0].value, "1")

    def test_details_link_the_pdf(self) -> None:
        report = sample_report()
        report.results[0].pdf_url = "https://x.org/p.pdf"
        with patch("webminisearch.engine.search", return_value=report):
            at = self._app().run()
            at.text_area(key="queries").set_value("q")
            at.button(key="search").click().run()
        self.assertFalse(at.exception)
        self.assertIn("[PDF](https://x.org/p.pdf)", [m.value for m in at.markdown])
        self.assertEqual(at.dataframe[0].value["pdf"][0], "https://x.org/p.pdf")

    def test_bibtex_control_shows_entries(self) -> None:
        with patch("webminisearch.engine.search", return_value=bib_report()) as fake:
            at = self._app().run()
            at.text_area(key="queries").set_value("q")
            self.assertEqual(at.segmented_control(key="bibtex").value, "off")
            at.segmented_control(key="bibtex").set_value("abstracts")
            at.button(key="search").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(fake.call_args.kwargs["bibtex"], "abstracts")
        self.assertEqual(at.code[0].value, BIB_TEXT)
        self.assertIn("BibTeX from the sources' metadata (DOI 10.1234/x lookup failed: HTTP 503)",
                      [c.value for c in at.caption])
        self.assertIn("Download BibTeX", [b.label for b in at.get("download_button")])

    def test_search_uses_advanced_settings_without_saving(self) -> None:
        with patch("webminisearch.engine.search", return_value=sample_report()) as fake:
            at = self._app().run()
            at.number_input(key="timeout").set_value(7)
            at.text_input(key="duckduckgo_region").set_value("it-it")
            at.text_area(key="queries").set_value("q")
            at.button(key="search").click().run()
        self.assertFalse(at.exception)
        used = fake.call_args.kwargs["config"]
        self.assertEqual((used.timeout, used.duckduckgo_region), (7, "it-it"))

    def test_save_settings_writes_every_field(self) -> None:
        target = OUTPUT_DIR / "gui" / "config.json"
        shutil.rmtree(target.parent, ignore_errors=True)
        with patch("webminisearch.config.config_path", return_value=target):
            at = self._app().run()
            at.multiselect(key="sources").set_value(["arxiv", "crossref"])
            at.number_input(key="rrf_k").set_value(15)
            at.number_input(key="weight_crossref").set_value(0.5)
            at.number_input(key="max_retries").set_value(4)
            at.text_input(key="wikimedia_language").set_value("it")
            at.segmented_control(key="duckduckgo_safesearch").set_value("off")
            at.button(key="save_settings").click().run()
        self.assertFalse(at.exception)
        self.assertFalse(at.error)
        saved = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(saved["default_sources"], ["arxiv", "crossref"])
        self.assertEqual(saved["source_weights"], {"crossref": 0.5})
        self.assertEqual((saved["rrf_k"], saved["max_retries"]), (15, 4))
        self.assertEqual((saved["wikimedia_language"], saved["duckduckgo_safesearch"]), ("it", "off"))
        self.assertNotIn("semantic_scholar_api_key", saved)

    def test_saving_keeps_weights_of_sources_not_shown(self) -> None:
        target = OUTPUT_DIR / "gui_keep" / "config.json"
        shutil.rmtree(target.parent, ignore_errors=True)
        base = SearchConfig(source_weights={"retired_source": 3.0, "arxiv": 2.0})
        with patch("webminisearch.config.SearchConfig.load", return_value=base), \
                patch("webminisearch.config.config_path", return_value=target):
            at = self._app().run()
            at.button(key="save_settings").click().run()
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["source_weights"],
                         {"retired_source": 3.0, "arxiv": 2.0})

    def test_invalid_setting_is_not_saved(self) -> None:
        target = OUTPUT_DIR / "gui_bad" / "config.json"
        shutil.rmtree(target.parent, ignore_errors=True)
        with patch("webminisearch.config.config_path", return_value=target):
            at = self._app().run()
            at.text_input(key="wikimedia_language").set_value("x/y")
            at.button(key="save_settings").click().run()
        self.assertFalse(at.exception)
        self.assertIn("wikimedia_language", at.error[0].value)
        self.assertFalse(target.exists())

    def test_ai_answers_tab(self) -> None:
        report = sample_report()
        report.answers = [AiAnswer("q one", "google_ai", "The **answer**.", ["q one"], "<b>chips</b>")]
        with patch("webminisearch.engine.search", return_value=report):
            at = self._app().run()
            at.text_area(key="queries").set_value("q one")
            at.button(key="search").click().run()
        self.assertFalse(at.exception)
        self.assertEqual([t.label for t in at.tabs][-1], "AI answers")
        self.assertIn("The **answer**.", [m.value for m in at.markdown])
        self.assertEqual(at.html[0].value, "<b>chips</b>")

    def test_google_settings_and_default_weight_on_save(self) -> None:
        target = OUTPUT_DIR / "gui_google" / "config.json"
        shutil.rmtree(target.parent, ignore_errors=True)
        with patch("webminisearch.config.config_path", return_value=target):
            at = self._app().run()
            self.assertEqual(at.number_input(key="weight_google_ai").value, 2.0)
            at.selectbox(key="google_ai_model").set_value("gemini-x")
            at.number_input(key="google_ai_timeout").set_value(90)
            at.button(key="save_settings").click().run()
            saved = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual((saved["google_ai_model"], saved["google_ai_timeout"]), ("gemini-x", 90))
            self.assertEqual(saved["source_weights"], {})
            at.number_input(key="weight_google_ai").set_value(1.0)
            at.button(key="save_settings").click().run()
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["source_weights"], {"google_ai": 1.0})

    def test_model_dropdown_lists_models_and_keeps_the_current_one(self) -> None:
        at = self._app().run()
        self.assertFalse(at.exception)
        model = at.selectbox(key="google_ai_model")
        self.assertEqual(model.options, [SearchConfig().google_ai_model, *self.MODELS])
        self.assertEqual(model.value, SearchConfig().google_ai_model)
        self.assertFalse([c for c in at.caption if "Model list unavailable" in c.value])
        at.run()
        self.list_models.assert_called_once()  # cached across reruns
        at.button(key="refresh_models").click().run()
        self.assertEqual(self.list_models.call_count, 2)

    def test_model_list_failure_keeps_free_input(self) -> None:
        self.list_models.side_effect = ValueError("no API key")
        at = self._app().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.selectbox(key="google_ai_model").options, [SearchConfig().google_ai_model])
        self.assertIn("Model list unavailable: ValueError: no API key", [c.value for c in at.caption])

    def test_group_buttons_replace_the_selected_sources(self) -> None:
        from webminisearch.sources import GROUPS

        at = self._app().run()
        at.multiselect(key="sources").set_value(["wikipedia"])
        at.button(key="group_academic").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.multiselect(key="sources").value, GROUPS["academic"])
        at.button(key="group_all").click().run()
        self.assertEqual(at.multiselect(key="sources").value, [n for n in GROUPS["all"] if n != "google_ai"])
        self.assertTrue(at.button(key="group_ai").disabled)  # no Google key in the test configuration

    def test_sources_without_their_required_key_are_not_offered(self) -> None:
        at = self._app().run()
        self.assertNotIn("google_ai", at.multiselect(key="sources").options)
        self.assertEqual(at.multiselect(key="sources").value, ["duckduckgo", "wikipedia", "semantic_scholar", "openalex"])

    def test_a_broken_config_file_falls_back_to_the_defaults(self) -> None:
        with patch("webminisearch.config.SearchConfig.load", side_effect=ValueError("config.json is not valid JSON")):
            at = self._app().run()
        self.assertFalse(at.exception)
        self.assertIn("ValueError: config.json is not valid JSON", at.error[0].value)
        self.assertEqual(at.number_input(key="max_results").value, SearchConfig().max_results)

    def test_empty_query_is_rejected_without_searching(self) -> None:
        with patch("webminisearch.engine.search") as fake:
            at = self._app().run()
            at.button(key="search").click().run()
        self.assertFalse(at.exception)
        fake.assert_not_called()
        self.assertEqual(at.error[0].value, "Enter at least one query.")

    def test_search_error_is_shown(self) -> None:
        with patch("webminisearch.engine.search", side_effect=SearchError("Every source failed.")):
            at = self._app().run()
            at.text_area(key="queries").set_value("q")
            at.button(key="search").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.error[0].value, "Every source failed.")


if __name__ == "__main__":
    unittest.main()
