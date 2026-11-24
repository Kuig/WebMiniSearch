from __future__ import annotations

import io
import json
import logging
import unittest
import urllib.error
from email.message import Message
from unittest.mock import MagicMock, patch

from _support import FakeSource, hit, offline_config, setUpModule, tearDownModule  # noqa: F401
from unified_ai_client import AiResponse, Grounding, WebSource

from webminisearch import ai_client
from webminisearch._net import resolve_redirect
from webminisearch.engine import search
from webminisearch.fusion import fuse
from webminisearch.models import ResultList, SearchHit
from webminisearch.render import render_markdown
from webminisearch.sources import GROUPS, SOURCES, resolve_sources
from webminisearch.sources.base import SourceError
from webminisearch.sources.google_ai import REDIRECT_HOST, hits_from_grounding, resolve_source_url

REDIRECT = f"https://{REDIRECT_HOST}/grounding-api-redirect/abc"


def gemini_response(urls: list[str], text: str = "RAG combines retrieval and generation.") -> AiResponse:
    return AiResponse(
        text=text,
        grounding=Grounding(
            queries=["retrieval augmented generation"],
            sources=[WebSource(url=u, title="example.org") for u in urls],
            search_suggestions="<div class='chips'>suggestions</div>",
        ),
    )


class GroundingTest(unittest.TestCase):
    def test_hits_keep_citation_order_and_resolve_urls(self) -> None:
        grounding = gemini_response(["r1", "r2", "r3"]).grounding
        hits = hits_from_grounding(grounding, resolve=lambda u: f"https://site.org/{u}")
        self.assertEqual([h.url for h in hits], ["https://site.org/r1", "https://site.org/r2", "https://site.org/r3"])
        self.assertTrue(all(h.title == "" for h in hits))
        self.assertEqual(hits_from_grounding(None), [])

    def test_an_unresolved_redirect_keeps_googles_domain_as_title(self) -> None:
        grounding = gemini_response([REDIRECT, "https://site.org/x"]).grounding
        hits = hits_from_grounding(grounding, resolve=lambda u: u)
        self.assertEqual([(h.url, h.title) for h in hits], [(REDIRECT, "example.org"), ("https://site.org/x", "")])

    def test_untitled_result_takes_the_domain_and_merges_with_other_sources(self) -> None:
        lists = [
            ResultList("q", "google_ai", [SearchHit("", "https://www.site.org/page", source="google_ai", query="q", rank=1),
                                          SearchHit("", "https://only-google.org/x", source="google_ai", query="q", rank=2)]),
            ResultList("q", "duckduckgo", [hit("https://site.org/page", title="Real title", source="duckduckgo",
                                               query="q", rank=3)]),
        ]
        by_url = {r.url: r for r in fuse(lists, ["q"], ["google_ai", "duckduckgo"])}
        self.assertEqual(by_url["https://www.site.org/page"].title, "Real title")
        self.assertEqual(by_url["https://only-google.org/x"].title, "only-google.org")
        self.assertEqual(fuse([ResultList("q", "g", [SearchHit("", "https://www.x.org/a", source="g", query="q", rank=1)])], ["q"], ["g"])[0].title, "x.org")

    def test_only_google_redirects_are_resolved(self) -> None:
        with patch("webminisearch.sources.google_ai.resolve_redirect", return_value="https://site.org/") as fake:
            self.assertEqual(resolve_source_url("https://other.org/x"), "https://other.org/x")
            fake.assert_not_called()
            self.assertEqual(resolve_source_url(REDIRECT), "https://site.org/")


def _redirect_error(code: int, location: str | None) -> urllib.error.HTTPError:
    headers = Message()
    if location:
        headers["Location"] = location
    return urllib.error.HTTPError(REDIRECT, code, "", headers, io.BytesIO(b""))


class ResolveRedirectTest(unittest.TestCase):
    def _resolve(self, effect: object) -> str:
        opener = MagicMock()
        opener.open.side_effect = effect
        with patch("urllib.request.build_opener", return_value=opener):
            return resolve_redirect(REDIRECT)

    def test_location_is_read_without_following(self) -> None:
        self.assertEqual(self._resolve(_redirect_error(302, "https://site.org/page")), "https://site.org/page")

    def test_failures_keep_the_original_url(self) -> None:
        self.assertEqual(self._resolve(urllib.error.URLError("down")), REDIRECT)
        self.assertEqual(self._resolve(_redirect_error(404, None)), REDIRECT)


class GoogleAiSourceTest(unittest.TestCase):
    def setUp(self) -> None:
        resolver = patch("webminisearch.sources.google_ai.resolve_source_url", side_effect=lambda u: u)
        resolver.start()
        self.addCleanup(resolver.stop)
        self.key = offline_config(google_api_key="k")

    def test_call_and_answer(self) -> None:
        urls = [f"https://site{i}.org/" for i in range(5)]
        with patch("unified_ai_client.call_ai", return_value=gemini_response(urls)) as call:
            found = SOURCES["google_ai"].run("rag", 2, offline_config(google_ai_model="m", google_ai_timeout=45))
        kwargs = call.call_args.kwargs
        self.assertEqual((kwargs["provider"], kwargs["model"], kwargs["web_search"]), ("google", "m", True))
        self.assertEqual(kwargs["timeout"], 45)
        self.assertIn("rag", kwargs["prompt"])
        self.assertEqual(len(found.hits), 5)  # every cited page is kept
        self.assertEqual([h.rank for h in found.hits], [1, 2, 3, 4, 5])
        answer = found.answer
        self.assertEqual(answer.text, "RAG combines retrieval and generation.")
        self.assertEqual(answer.search_queries, ["retrieval augmented generation"])
        self.assertIn("suggestions", answer.search_suggestions)

    def test_client_errors_become_source_errors(self) -> None:
        with patch("unified_ai_client.call_ai", side_effect=RuntimeError("quota")):
            with self.assertRaisesRegex(SourceError, "RuntimeError: quota"):
                SOURCES["google_ai"].search("rag", 5, offline_config())

    def test_client_config_warnings_are_quieted_in_library_use(self) -> None:
        config_logger = logging.getLogger("unified_ai_client.config")
        previous = config_logger.level
        self.addCleanup(config_logger.setLevel, previous)
        config_logger.setLevel(logging.NOTSET)
        with patch("unified_ai_client.call_ai", return_value=gemini_response([])):
            SOURCES["google_ai"].run("rag", 2, self.key)
        self.assertEqual(config_logger.level, logging.ERROR)

    def test_engine_keeps_all_hits_doubles_weight_and_collects_answers(self) -> None:
        urls = [f"https://g{i}.org/" for i in range(4)]
        other = FakeSource("other", {"rag": [hit(f"https://o{i}.org/") for i in range(4)]})
        with patch.dict(SOURCES, {"other": other}), \
                patch("unified_ai_client.call_ai", return_value=gemini_response(urls)):
            report = search("rag", ["google_ai", "other"], max_results=2, config=self.key)
        by_source = {}
        for r in report.results:
            for s in r.sources:
                by_source[s] = by_source.get(s, 0) + 1
        self.assertEqual(by_source, {"google_ai": 4, "other": 2})
        top = report.results[0]
        self.assertEqual(top.url, "https://g0.org/")
        self.assertAlmostEqual(top.score, 2.0 / 61)
        self.assertEqual([a.query for a in report.answers], ["rag"])
        self.assertEqual(report.results[0].kinds, ["ai"])

    def test_weight_override(self) -> None:
        with patch("unified_ai_client.call_ai", return_value=gemini_response(["https://g.org/"])):
            config = offline_config(source_weights={"google_ai": 0.5}, google_api_key="k")
            first = search("rag", ["google_ai"], config=config)
        self.assertAlmostEqual(first.results[0].score, 0.5 / 61)

    def test_without_its_key_the_source_is_refused(self) -> None:
        with patch("unified_ai_client.call_ai") as call:
            with self.assertRaisesRegex(ValueError, "needs an API key"):
                search("rag", ["google_ai"], config=offline_config())
        call.assert_not_called()

    def test_answer_without_sources_is_kept(self) -> None:
        empty = AiResponse(text="I know this.", grounding=Grounding())
        with patch("unified_ai_client.call_ai", return_value=empty):
            report = search("rag", ["google_ai"], config=self.key)
        self.assertEqual(report.results, [])
        self.assertEqual(report.answers[0].text, "I know this.")

    def test_rendering(self) -> None:
        with patch("unified_ai_client.call_ai", return_value=gemini_response(["https://g.org/"])):
            report = search("rag", ["google_ai"], config=self.key)
        text = render_markdown(report)
        self.assertIn("## AI answers", text)
        self.assertIn("### q1 `rag` (google_ai)", text)
        self.assertIn("[retrieval augmented generation](<https://www.google.com/search?q=retrieval+augmented+generation>)", text)
        self.assertNotIn("<div class='chips'>", text)
        self.assertIn("> RAG combines retrieval and generation.", text)
        self.assertIn("chips", json.loads(report.to_json())["answers"][0]["search_suggestions"])


class ListGoogleModelsTest(unittest.TestCase):
    def test_keeps_text_models_and_unknowns(self) -> None:
        from unified_ai_client import ModelInfo

        listed = [
            ModelInfo("gemini-b", "google", file_types=frozenset({"image"}), embeddings=False),
            ModelInfo("text-embedding", "google", embeddings=True),
            ModelInfo("imagen", "google", embeddings=False),
            ModelInfo("unknown", "google"),
            ModelInfo("gemini-a", "google", file_types=frozenset(), embeddings=False),
            ModelInfo("gemini-a", "google", file_types=frozenset(), embeddings=False),
        ]
        with patch("unified_ai_client.list_models", return_value=listed) as fake:
            self.assertEqual(ai_client.list_google_models(), ["gemini-a", "gemini-b", "unknown"])
        fake.assert_called_once_with("google")

    def test_errors_are_raised(self) -> None:
        with patch("unified_ai_client.list_models", side_effect=ValueError("no key")):
            with self.assertRaisesRegex(ValueError, "no key"):
                ai_client.list_google_models()


class GroupsTest(unittest.TestCase):
    def test_ai_group_and_defaults(self) -> None:
        self.assertEqual(GROUPS["ai"], ["google_ai"])
        self.assertIn("google_ai", GROUPS["all"])
        self.assertNotIn("google_ai", GROUPS["web"])
        defaults = [s.name for s in resolve_sources(offline_config().default_sources, offline_config())]
        self.assertNotIn("google_ai", defaults)


if __name__ == "__main__":
    unittest.main()
