# Search sources

How each source turns a query into a ranked list, and what it cannot find. The overview table and the groups are in the [README](../README.md#overview), the settings and API keys in [configuration.md](configuration.md) and the fusion weights under [Ranking](../README.md#ranking).

## Web

### `duckduckgo`

DuckDuckGo is read from its HTML results page with a plain GET. It needs no API key but can refuse automated traffic: it may answer with a captcha after a few searches in a row, depending on your network. Such a request is reported as a failure, and the other lists are still ranked. It reads one page, about 10 results. Brave, Mojeek and Startpage, scraped through `ddgs`, were removed on 2026-11-22: they refused every request in the tests.

## Reference

### `wikipedia` and `wiktionary`

Both use the MediaWiki full-text search of the edition set by `wikimedia_language`. Wiktionary often lists inflected forms (plurals, participles) after the entry itself.

### `wikidata`

Wikidata is searched with the full-text search, which matches labels, aliases and descriptions, so a descriptive query (`programming language Guido van Rossum`) finds the item; the label lookup API would only match names. Each hit carries the item's label and description in `wikimedia_language`; an item without a label in that language is titled by its id (`Q1088636`).

## Academic

### PDFs and bibliographic details

The scholarly sources report, in the same answer and at no extra request, a free PDF and the details a citation needs. Only PDFs anyone can read are kept; nothing is downloaded.

| Source | PDF | Open access, licence | Type, volume, issue, pages, publisher |
|---|---|---|---|
| `arxiv` | always, `https://arxiv.org/pdf/<id>` | always open; no licence | `preprint` |
| `semantic_scholar` | `openAccessPdf`, unless its status is `CLOSED` | `isOpenAccess`; the PDF's licence | `publicationTypes` (most specific first: a paper listing `Conference` and `JournalArticle` is a `conference-paper`), `journal` volume and pages; an `ArXiv` journal's volume is the arXiv id and is ignored |
| `openalex` | `best_oa_location.pdf_url` | `open_access.is_oa`; the best open copy's licence | `type`, `biblio`, the host organisation of the primary venue as publisher |
| `europe_pmc` | a `fullTextUrl` PDF with availability `OA` or `F` (free), Europe PMC's copy first; `S` (subscription) is skipped | `isOpenAccess`; `license` | `pubTypeList` (source `PPR` is a preprint), `journalInfo`, `pageInfo`, the publisher of a book or report |
| `crossref` | none: its `link` PDFs are deposited for text mining and usually need a subscription | a Creative Commons licence URL, the published version's first; publishers' text-mining terms name none | `type`, `volume`, `issue`, `page`, `publisher` |

After fusion, a result with an arXiv id and no reported PDF gets arXiv's. Licences are normalised to OpenAlex's form (`cc-by-nc-nd`), types to the list in [api.md](api.md). OpenAlex types older conference papers `article`; Crossref types some books `other`, which has no match.

### `europe_pmc`

Europe PMC lists its matches newest first and searches full texts. Each query therefore makes two requests: the exact title phrase first, then every word in the title, abstract or author names (stop words dropped). The phrase hits lead the list, so a known paper comes first instead of sinking below this year's articles. Authors are given as first name and last name (`Charlie Dil`), not in Europe PMC's `Dil C` form.

### DBLP

DBLP was tested on 2026-11-22 and left out: every request got a bot challenge page.

## Technical

### `stackexchange`

Questions on the Stack Exchange site set by `stackexchange_site`, in the API's relevance order. The snippet opens with the votes and answers. When the API asks the client to back off, the next request to the site waits the seconds it names. Without a key the API allows 300 requests a day per IP address.

### `github`

Repositories in GitHub's best-match order; the snippet opens with the stars and the main language. Requests are 6 seconds apart without a token, 2 seconds with one. Most how-to questions return small tutorial repositories, so the source is most useful for finding a project or a library.

### `hackernews`

Stories from the Algolia Hacker News search. A story links to the page it shares, so it merges with the same page found by another source; the discussion link is in the snippet. A text post (Ask HN) links to its discussion.

### `mdn`

MDN Web Docs in English, through the search the MDN site uses itself. That API is not documented as public, so a change in its format is reported as a failure. It covers web APIs, HTML, CSS, JavaScript and HTTP and returns unrelated pages for anything else.

## Standards

### `ietf_rfc`

The IETF Datatracker matches substrings and cannot rank by relevance. `ietf_rfc` fetches up to 100 matches, keeps those holding the query as whole words (so `QUIC` does not find `Quick-Start`) and lists them lowest RFC number first, so the base specification leads its extensions: `OAuth 2.0` gives RFC 6749 first. Title matches come first; the abstract is searched only when the titles leave room in the list. It finds a specification only through words of its title or abstract: `TLS 1.3` does not find RFC 8446, titled "The Transport Layer Security (TLS) Protocol Version 1.3". Every RFC carries its DOI, so it merges with the same RFC from Crossref or OpenAlex.

### `nvd`

`nvd` fetches the records named by any CVE id in the query. Otherwise every word must appear in the description, and the API lists matches oldest first with no other order; when they fill more than one page, a second request fetches the newest ones, listed newest first. Nicknames such as "Log4Shell" are not in the descriptions and find nothing. The title is the CVE id with CISA's vulnerability name when it has one; the snippet opens with the CVSS severity. Requests, the second one included, are 6 seconds apart without a key and 0.6 seconds with one.

## AI

### `google_ai`

`google_ai` asks Gemini to search the web for each query. The pages its answer cites become its ranked list, in order of first citation; Google reports them as redirect links, which are resolved (one HEAD request each, the pages themselves are not fetched) so that they merge with the other sources. Pages known only from Google AI are titled with their domain, and so is a page whose redirect could not be resolved. Without a Google key the source is not usable: groups skip it, and naming it is an error. Gemini's answer is added to the report under **AI answers**, with the searches it ran; the GUI shows it next to Google's search suggestions, which Google's terms require to be displayed with a grounded answer, and the JSON report carries their HTML.
