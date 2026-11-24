from __future__ import annotations

import unittest
from datetime import date
from unittest.mock import patch

from _support import load_json, offline_config, setUpModule, tearDownModule  # noqa: F401
from _support import ranked_result as result

from webminisearch import bibtex
from webminisearch._net import HttpError
from webminisearch.bibtex import (
    BibDraft,
    assign_keys,
    attach_bibtex,
    base_key,
    csl_name,
    csl_to_entry,
    doi_candidates,
    escape,
    metadata_entry,
    protect_title,
    render_entry,
    render_name,
    web_entry,
)

ACCESSED = date(2026, 11, 22)
CROSSREF_HOST = "https://api.crossref.org/v1/works/x/transform"


def academic(url: str, title: str = "A title", **fields) -> object:  # noqa: ANN003
    """A result found by an academic source."""
    return result(url, title, sources=fields.pop("sources", ["openalex"]), kinds=["academic"], **fields)


class CslTest(unittest.TestCase):
    def test_crossref_journal_article(self) -> None:
        draft = csl_to_entry(load_json("csl_crossref.json"))
        self.assertEqual((draft.entry_type, draft.origin), ("article", "doi"))
        self.assertEqual(draft.fields["author"], ["LeCun, Yann", "Bengio, Yoshua", "Hinton, Geoffrey"])
        self.assertEqual((draft.fields["journal"], draft.fields["volume"], draft.fields["number"]),
                         ("Nature", "521", "7553"))
        self.assertEqual((draft.fields["pages"], draft.fields["year"], draft.fields["month"]),
                         ("436--444", "2015", "may"))
        self.assertEqual(draft.fields["doi"], "10.1038/nature14539")
        self.assertNotIn("url", draft.fields)  # only a resolver link: the doi field covers it
        text = render_entry(draft, "lecun2015deep")
        self.assertTrue(text.startswith("@article{lecun2015deep,\n  author = {LeCun, Yann and Bengio"))
        self.assertIn("  month = may,\n", text)
        self.assertTrue(text.endswith("  doi = {10.1038/nature14539}\n}"))

    def test_datacite_arxiv_preprint(self) -> None:
        draft = csl_to_entry(load_json("csl_datacite_arxiv.json"))
        self.assertEqual(draft.entry_type, "misc")
        self.assertEqual(draft.fields["howpublished"], "arXiv preprint arXiv:2005.11401")
        self.assertEqual((draft.fields["eprint"], draft.fields["archiveprefix"]), ("2005.11401", "arXiv"))
        self.assertEqual(draft.fields["url"], "https://arxiv.org/abs/2005.11401")
        self.assertEqual(len(draft.fields["author"]), 12)
        self.assertIn("Küttler, Heinrich", draft.fields["author"])
        self.assertIn("  archivePrefix = {arXiv},", render_entry(draft, "k"))

    def test_rfc_editor_stands_in_for_author(self) -> None:
        draft = csl_to_entry(load_json("csl_crossref_rfc.json"))
        self.assertEqual(draft.entry_type, "techreport")
        self.assertEqual(draft.fields["author"], ["Hardt, D."])
        self.assertNotIn("editor", draft.fields)
        self.assertEqual(draft.fields["institution"], "RFC Editor")
        self.assertEqual(base_key(draft), "hardt2012oauth")

    def test_edited_book_keeps_editors(self) -> None:
        draft = csl_to_entry({"type": "edited-book", "title": "T", "editor": [{"family": "E", "given": "F"}],
                              "publisher": "P", "ISBN": ["978-1"], "issued": {"date-parts": [["1999"]]}})
        self.assertEqual((draft.entry_type, draft.fields["editor"]), ("book", ["E, F"]))
        self.assertEqual((draft.fields["publisher"], draft.fields["isbn"], draft.fields["year"]), ("P", "978-1", "1999"))
        chapter = csl_to_entry({"type": "chapter", "title": "C", "author": [{"family": "A"}],
                                "editor": [{"family": "E"}], "container-title": "Book"})
        self.assertEqual((chapter.fields["author"], chapter.fields["editor"], chapter.fields["booktitle"]),
                         (["A"], ["E"], "Book"))
        article = csl_to_entry({"type": "journal-article", "title": "A", "author": [{"family": "A"}],
                                "editor": [{"family": "E"}]})
        self.assertNotIn("editor", article.fields)

    def test_unknown_type_is_misc_and_proceedings_use_booktitle(self) -> None:
        self.assertEqual(csl_to_entry({"type": "dataset", "title": "D", "publisher": "Zenodo"}).fields["howpublished"],
                         "Zenodo")
        # Crossref "other" (seen live for whole books): the container repeats the title
        other = csl_to_entry({"type": "other", "title": "Master RAG", "container-title": "Master RAG",
                              "publisher": "Packt"})
        self.assertEqual((other.fields["howpublished"], other.fields.get("publisher")), ("Packt", None))
        chapter = csl_to_entry({"type": "other", "title": "RAG", "container-title": "Advanced RAG",
                                "publisher": "Wiley"})
        self.assertEqual((chapter.fields["howpublished"], chapter.fields["publisher"]), ("Advanced RAG", "Wiley"))
        paper = csl_to_entry({"type": "proceedings-article", "title": "P", "container-title": ["Proc. X"]})
        self.assertEqual((paper.entry_type, paper.fields["booktitle"]), ("inproceedings", "Proc. X"))
        report = csl_to_entry({"type": "report", "title": "R", "container-title": "Series"})
        self.assertEqual(report.fields["institution"], "Series")
        thesis = csl_to_entry({"type": "thesis", "title": "T", "publisher": "MIT"})
        self.assertEqual((thesis.entry_type, thesis.fields["school"]), ("phdthesis", "MIT"))

    def test_names(self) -> None:
        self.assertEqual(csl_name({"family": "Rossum", "non-dropping-particle": "van", "given": "Guido"}),
                         "van Rossum, Guido")
        self.assertEqual(csl_name({"family": "King", "given": "Martin", "suffix": "Jr."}), "King, Jr., Martin")
        self.assertEqual(csl_name({"literal": "The Consortium"}), "{The Consortium}")
        self.assertEqual(csl_name({"literal": "AT&T Labs_Research {R&D}"}),
                         r"{AT\&T Labs\_Research \{R\&D\}}")

    def test_rendered_names(self) -> None:
        self.assertEqual(render_name("Smith, J. A."), "Smith, J. A.")
        self.assertEqual(render_name("William H. Gates III"), "William H. Gates III")
        self.assertEqual(render_name("Bill and Melinda Gates Foundation"), "{Bill and Melinda Gates Foundation}")
        self.assertEqual(render_name("Ann Anderson"), "Ann Anderson")
        self.assertEqual(render_name("O'Brien & Co"), r"O'Brien \& Co")
        self.assertEqual(render_name(r"{AT\&T}"), r"{AT\&T}")


class RenderTest(unittest.TestCase):
    def test_escape_and_title_protection(self) -> None:
        self.assertEqual(escape("R&D 50% $x_1 {a} ~ ^ #\\"),
                         r"R\&D 50\% \$x\_1 \{a\} \textasciitilde{} \textasciicircum{} \#\textbackslash{}")
        self.assertEqual(protect_title("BERT: pre-training for iPhone and AlphaFold & co"),
                         r"{BERT}: pre-training for {iPhone} and {AlphaFold} \& co")
        self.assertEqual(protect_title("Retrieval‐Augmented Generation"), "Retrieval‐Augmented Generation")

    def test_organisation_names_are_not_escaped_twice(self) -> None:
        draft = BibDraft("misc", {"author": [csl_name({"literal": "A & B"}), "Doe, J", "Bill and Melinda Gates Foundation"],
                                  "title": "T", "url": "https://x.org/a b{c}"})
        text = render_entry(draft, "k")
        self.assertIn(r"author = {{A \& B} and Doe, J and {Bill and Melinda Gates Foundation}},", text)
        self.assertIn("url = {https://x.org/a%20b%7Bc%7D}", text)

    def test_keys(self) -> None:
        self.assertEqual(base_key(BibDraft("misc", {"author": ["José Ñúñez"], "year": "2020",
                                                    "title": "The state of the art"})), "nunez2020state")
        self.assertEqual(base_key(BibDraft("misc", {"title": "Alan Turing"}), "https://en.wikipedia.org/wiki/x"),
                         "wikipediaalan")
        self.assertEqual(base_key(BibDraft("misc", {"title": "News"}), "https://www.bbc.co.uk/n"), "bbcnews")
        self.assertEqual(base_key(BibDraft("misc", {"title": "Master RAG", "year": "2024"}), "https://doi.org/10.5/x"),
                         "master2024")
        self.assertEqual(assign_keys(["a", "b", "a", "a"]), ["a", "b", "aa", "ab"])


class FallbackEntryTest(unittest.TestCase):
    def test_metadata_entry(self) -> None:
        paper = metadata_entry(academic("https://pubmed.org/1", "Gut and mood", authors=["Jane  Smith", "Ann Lee"],
                                        year=2021, venue="Brain", doi="10.1234/x"))
        self.assertEqual((paper.entry_type, paper.fields["journal"], paper.origin), ("article", "Brain", "metadata"))
        self.assertEqual(paper.fields["author"], ["Jane Smith", "Ann Lee"])
        self.assertEqual((paper.fields["year"], paper.fields["doi"]), ("2021", "10.1234/x"))
        preprint = metadata_entry(academic("https://arxiv.org/abs/2005.11401", authors=["P Lewis"],
                                           arxiv_id="2005.11401", venue="arXiv"))
        self.assertEqual((preprint.entry_type, preprint.fields["eprint"]), ("misc", "2005.11401"))
        self.assertEqual(preprint.fields["howpublished"], "arXiv preprint arXiv:2005.11401")
        published = metadata_entry(academic("https://x.org", arxiv_id="2005.11401", venue="NeurIPS"))
        self.assertEqual((published.fields["eprint"], published.fields.get("howpublished")), ("2005.11401", None))

    def test_metadata_entry_follows_the_publication_type(self) -> None:
        paper = metadata_entry(academic("https://doi.org/10.1/x", "RAG", publication_type="conference-paper",
                                        venue="NeurIPS", publisher="Curran", pages="9459-9474", volume="33"))
        self.assertEqual(paper.entry_type, "inproceedings")
        self.assertEqual((paper.fields["booktitle"], paper.fields["publisher"]), ("NeurIPS", "Curran"))
        self.assertEqual((paper.fields["volume"], paper.fields["pages"]), ("33", "9459--9474"))
        article = metadata_entry(academic("https://x.org", venue="TOIS", volume="44", issue="2", pages="1-52",
                                          publication_type="article"))
        self.assertEqual((article.entry_type, article.fields["journal"], article.fields["number"]),
                         ("article", "TOIS", "2"))
        book = metadata_entry(academic("https://x.org", publication_type="book", publisher="Packt"))
        self.assertEqual((book.entry_type, book.fields["publisher"]), ("book", "Packt"))
        # A paper type without a venue, or with arXiv as venue, stays an arXiv misc.
        arxiv = metadata_entry(academic("https://x.org", publication_type="article", venue="arXiv.org",
                                        arxiv_id="2312.10997"))
        self.assertEqual((arxiv.entry_type, arxiv.fields["howpublished"]), ("misc", "arXiv preprint arXiv:2312.10997"))
        self.assertNotIn("journal", arxiv.fields)
        server = metadata_entry(academic("https://x.org", publication_type="preprint", venue="Preprints.org"))
        self.assertEqual((server.entry_type, server.fields["howpublished"]), ("misc", "Preprints.org"))

    def test_web_entry(self) -> None:
        page = web_entry(result("https://www.example.org/page", "Example page"), ACCESSED)
        self.assertEqual(page.fields, {"title": "Example page", "howpublished": "example.org",
                                       "url": "https://www.example.org/page", "note": "Accessed: 2026-11-22"})
        repo = web_entry(result("https://github.com/psf/requests", "psf/requests", authors=["psf"],
                                year=2011, venue="GitHub"), ACCESSED)
        self.assertEqual((repo.fields["author"], repo.fields["howpublished"], repo.fields["year"]),
                         (["psf"], "GitHub", "2011"))
        self.assertEqual(base_key(repo), "psf2011requests")

    def test_doi_candidates(self) -> None:
        r = result("https://dl.acm.org/doi/10.1145/3290605.3300857", doi=None, arxiv_id="2005.11401",
                   urls=["https://dl.acm.org/doi/10.1145/3290605.3300857", "https://doi.org/10.1145/3290605.3300857"])
        self.assertEqual(doi_candidates(r), ["10.1145/3290605.3300857", "10.48550/arxiv.2005.11401"])
        self.assertEqual(doi_candidates(result("https://example.org")), [])


class ChainTest(unittest.TestCase):
    def setUp(self) -> None:
        bibtex.clear_cache()
        self.addCleanup(bibtex.clear_cache)
        self.config = offline_config()

    def _attach(self, results: list, heads: list, bodies: list, mode: str = "entries") -> tuple:  # noqa: ANN001
        with patch("webminisearch.bibtex.head_location", side_effect=heads) as head, \
                patch("webminisearch.bibtex.get_json", side_effect=bodies) as get:
            attach_bibtex(results, self.config, mode, ACCESSED)
        return head, get

    def test_doi_lookup_asks_head_then_the_metadata_host(self) -> None:
        paper = academic("https://www.nature.com/articles/nature14539", doi="10.1038/nature14539", sources=["crossref"])
        head, get = self._attach([paper], [CROSSREF_HOST], [load_json("csl_crossref.json")])
        self.assertEqual(head.call_args[0][0], "https://doi.org/10.1038/nature14539")
        self.assertEqual(head.call_args.kwargs["headers"], {"Accept": bibtex.CSL_JSON})
        self.assertEqual(head.call_args.kwargs["max_retries"], self.config.max_retries)
        self.assertEqual(get.call_args[0][0], CROSSREF_HOST)
        self.assertEqual((paper.bibtex.origin, paper.bibtex.key, paper.bibtex.note), ("doi", "lecun2015deep", None))
        self.assertTrue(paper.bibtex.text.startswith("@article{lecun2015deep,"))
        again = result("https://x.org", doi="10.1038/nature14539")
        self._attach([again], [], [])  # cached: no request
        self.assertEqual(again.bibtex.origin, "doi")

    def test_off_leaves_the_results_untouched(self) -> None:
        paper = academic("https://x.org", doi="10.1038/nature14539")
        head, _ = self._attach([paper], [], [], mode="off")
        head.assert_not_called()
        self.assertIsNone(paper.bibtex)
        with self.assertRaisesRegex(ValueError, "bibtex must be one of"):
            attach_bibtex([paper], self.config, "maybe")

    def test_guessed_doi_not_found_then_arxiv_doi(self) -> None:
        paper = academic("https://example.org/10.9999/nothing", arxiv_id="2005.11401", sources=["arxiv"])
        self._attach([paper], [HttpError("HTTP 404", 404), "https://data.crosscite.org/x"],
                     [load_json("csl_datacite_arxiv.json")])
        self.assertEqual((paper.bibtex.origin, paper.bibtex.note), ("doi", None))

    def test_a_failed_lookup_moves_on_to_the_next_doi(self) -> None:
        paper = academic("https://x.org/p", doi="10.5555/x", arxiv_id="2005.11401", sources=["semantic_scholar"])
        self._attach([paper], [HttpError("Network error: timed out"), "https://data.crosscite.org/x"],
                     [load_json("csl_datacite_arxiv.json")])
        self.assertEqual((paper.bibtex.origin, paper.bibtex.note), ("doi", None))

    def test_landing_page_redirect_is_not_followed(self) -> None:
        paper = academic("https://x.org/p", "Paper", doi="10.5555/x", authors=["Ann Lee"])
        head, get = self._attach([paper], ["https://publisher.example/landing"], [])
        get.assert_not_called()
        self.assertEqual(paper.bibtex.origin, "metadata")
        self.assertIn("publisher.example", paper.bibtex.note)

    def test_network_failure_falls_back_with_a_note(self) -> None:
        paper = academic("https://x.org/p", "Paper", doi="10.5555/x", sources=["semantic_scholar"])
        rfc = result("https://www.rfc-editor.org/rfc/rfc1", "RFC 1: Host Software", doi="10.17487/rfc1",
                     venue="IETF RFC", sources=["ietf_rfc"], kinds=["standards"])
        self._attach([paper, rfc], [HttpError("Network error: down"), CROSSREF_HOST], [HttpError("HTTP 503", 503)])
        self.assertEqual(paper.bibtex.origin, "metadata")
        self.assertEqual(paper.bibtex.note, "DOI 10.5555/x lookup failed: Network error: down")
        self.assertEqual((rfc.bibtex.origin, rfc.bibtex.entry_type), ("web", "misc"))
        self.assertIn("howpublished = {IETF RFC}", rfc.bibtex.text)
        self.assertIn("doi = {10.17487/rfc1}", rfc.bibtex.text)

    def test_a_malformed_record_falls_back_instead_of_failing(self) -> None:
        paper = academic("https://x.org/p", "Paper", doi="10.5555/x", authors=["Ann Lee"])
        self._attach([paper], [CROSSREF_HOST], [{"type": "journal-article", "author": [{"family": 5}]}])
        self.assertEqual(paper.bibtex.origin, "metadata")
        self.assertIn("record unreadable: TypeError", paper.bibtex.note)

    def test_sources_fill_authors_the_agency_left_out(self) -> None:
        paper = academic("https://doi.org/10.5555/x", "RAG", doi="10.5555/x", authors=["Ann Lee"], sources=["crossref"])
        self._attach([paper], [CROSSREF_HOST], [{"type": "other", "title": "RAG", "DOI": "10.5555/x"}])
        self.assertEqual(paper.bibtex.origin, "doi")
        self.assertIn("author = {Ann Lee},", paper.bibtex.text)
        self.assertEqual(paper.bibtex.key, "leerag")

    def test_abstracts_doi_first_then_sources_then_snippet_as_annote(self) -> None:
        preprint = academic("https://arxiv.org/abs/2005.11401", arxiv_id="2005.11401", sources=["arxiv"],
                            abstract="The source's abstract.")
        article = academic("https://www.nature.com/articles/nature14539", doi="10.1038/nature14539",
                           abstract="Deep learning allows models & more.")
        page = result("https://en.wikipedia.org/wiki/RAG", "RAG", venue="Wikipedia", snippet="A search excerpt.")
        bare = result("https://example.org", "Bare")
        self._attach([preprint, article, page, bare], ["https://data.crosscite.org/x", CROSSREF_HOST],
                     [load_json("csl_datacite_arxiv.json"), load_json("csl_crossref.json")], mode="abstracts")
        self.assertIn("abstract = {Large pre-trained language models", preprint.bibtex.text)  # DataCite's
        self.assertNotIn("The source's abstract", preprint.bibtex.text)
        self.assertIn("  abstract = {Deep learning allows models \\& more.}\n}", article.bibtex.text)
        self.assertIn("  annote = {A search excerpt.}\n}", page.bibtex.text)
        self.assertNotIn("abstract", page.bibtex.text)
        self.assertNotIn("annote", bare.bibtex.text)

    def test_no_abstract_without_the_option(self) -> None:
        preprint = academic("https://arxiv.org/abs/2005.11401", arxiv_id="2005.11401", sources=["arxiv"],
                            abstract="The source's abstract.", snippet="Excerpt.")
        self._attach([preprint], ["https://data.crosscite.org/x"], [load_json("csl_datacite_arxiv.json")])
        self.assertNotIn("abstract =", preprint.bibtex.text)
        self.assertNotIn("annote", preprint.bibtex.text)
        self.assertTrue(csl_to_entry(load_json("csl_datacite_arxiv.json")).fields["abstract"].startswith("Large"))

    def test_registered_doi_not_found_is_noted(self) -> None:
        paper = academic("https://x.org/p", "Paper", doi="10.5555/x", sources=["crossref"])
        self._attach([paper], [HttpError("HTTP 404", 404)], [])
        self.assertEqual(paper.bibtex.note, "DOI 10.5555/x is not registered")

    def test_web_results_make_no_request_and_get_unique_keys(self) -> None:
        pages = [result(f"https://en.wikipedia.org/wiki/{n}", "Alan Turing", venue="Wikipedia") for n in "ab"]
        head, _ = self._attach(pages, [], [])
        head.assert_not_called()
        self.assertEqual([p.bibtex.key for p in pages], ["wikipediaalan", "wikipediaalana"])
        self.assertIn("note = {Accessed: 2026-11-22}", pages[0].bibtex.text)


if __name__ == "__main__":
    unittest.main()
