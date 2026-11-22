# WebMiniSearch

## Overview

WebMiniSearch sends one or more queries to several search sources and merges what comes back into a single ranking. It only searches: it returns titles, links and snippets, and leaves fetching the pages to other tools.

For every result it reports:

- its rank in each source's list, for each query;
- its fused rank for each query;
- a **global rank** over every query and source, computed with Reciprocal Rank Fusion (see [Ranking](#ranking)).

The same document found by several sources is merged into one result, matched by DOI, arXiv identifier or normalised URL. Scholarly results also carry their citation count (the highest any source reports), shown for reference and not used in the ranking.

| Source | Kind | Access | Notes |
|---|---|---|---|
| `duckduckgo` | web | scraped HTML page | Serves Bing results; one page, about 10 results per query |
| `wikipedia` | reference | MediaWiki API | Language set by `wikipedia_language` |
| `wikidata` | reference | MediaWiki API (full-text search) | Items with label and description; finds an item by its description too. Labels in `wikipedia_language` |
| `wiktionary` | reference | MediaWiki API | Dictionary entries; edition set by `wikipedia_language` |
| `arxiv` | academic | arXiv API | 3 s between requests |
| `semantic_scholar` | academic | Academic Graph API | API key recommended: anonymous requests are often refused. 1 request per second, retried with backoff |
| `openalex` | academic | OpenAlex API | Small anonymous allowance; a free key raises it |
| `crossref` | academic | Crossref REST API | One request per second |
| `europe_pmc` | academic | Europe PMC REST API | Life sciences; matches title, abstract and authors, exact title phrase first |
| `stackexchange` | technical | Stack Exchange API | Questions on the site set by `stackexchange_site`; 300 requests a day without a key, 10,000 with a free one |
| `github` | technical | GitHub search API | Repositories; 6 s between requests (10 a minute without a token) |
| `hackernews` | technical | Algolia HN search API | Stories, linked to the page they share |
| `mdn` | technical | MDN site search | MDN Web Docs in English; the API is the site's own, not a documented one |
| `ietf_rfc` | standards | Datatracker API | RFCs holding the query as a phrase in the title, then in the abstract, oldest first |
| `nvd` | standards | NVD CVE API 2.0 | CVE records; 6 s between requests without a key |
| `google_ai` | ai | Gemini with Google Search grounding | Google API key required; **every query is a billed model call**. Weighs 2 by default; keeps every cited page; also writes an answer |

Groups can be used wherever a source name is accepted: one per kind (`web`, `reference`, `academic`, `technical`, `standards`, `ai`) and `all`. Unavailable members of a group are skipped. `all` includes `google_ai`, so it is billed too; no default source is.

`google_ai` asks Gemini to search the web for each query. The pages its answer cites become its ranked list, in order of first citation; Google reports them as redirect links, which are resolved (one HEAD request each, the pages themselves are not fetched) so that they merge with the other sources. Pages known only from Google AI are titled with their domain. Gemini's answer is added to the report under **AI answers**, with the searches it ran; the GUI shows it next to Google's search suggestions, which Google's terms require to be displayed with a grounded answer, and the JSON report carries their HTML.

DuckDuckGo is read from its HTML results page with a plain GET. It needs no API key but can refuse automated traffic: it may answer with a captcha after a few searches in a row, depending on your network. Such a request is reported as a failure, and the other lists are still ranked. Brave, Mojeek and Startpage, scraped through `ddgs`, were removed on 2026-11-22: they refused every request in the tests.

Europe PMC lists its matches newest first and searches full texts. Each query therefore makes two requests: the exact title phrase first, then every word in the title, abstract or author names (stop words dropped). The phrase hits lead the list, so a known paper comes first instead of sinking below this year's articles.

The IETF Datatracker matches substrings and cannot rank by relevance. `ietf_rfc` fetches up to 100 matches, keeps those holding the query as whole words (so `QUIC` does not find `Quick-Start`) and lists them lowest RFC number first, so the base specification leads its extensions: `OAuth 2.0` gives RFC 6749 first. It finds a specification only through words of its title or abstract: `TLS 1.3` does not find RFC 8446, titled "The Transport Layer Security (TLS) Protocol Version 1.3". Every RFC carries its DOI, so it merges with the same RFC from Crossref or OpenAlex.

`nvd` fetches the records named by any CVE id in the query. Otherwise every word must appear in the description, and the API lists matches oldest first with no other order; when they fill more than one page, a second request fetches the newest ones, listed newest first. Nicknames such as "Log4Shell" are not in the descriptions and find nothing.

DBLP was tested on 2026-11-22 and left out: every request got a bot challenge page.

## Installation

Requires Python 3.10 or later.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements_dev.txt     # editable install for development
# or
pip install -r requirements_prod.txt    # regular install
```

This makes the `webminisearch` command available inside the virtual environment.

## Configuration

`config.json` at the project root holds the settings. It is not versioned: copy `config.json.example` to start, or save the settings from the GUI, which writes the file. Without it the defaults below apply:

```json
{
    "default_sources": ["duckduckgo", "wikipedia", "semantic_scholar", "openalex"],
    "max_results": 10,
    "rrf_k": 60,
    "source_weights": {},
    "timeout": 20,
    "max_retries": 2,
    "max_workers": 8,
    "region": "us-en",
    "safesearch": "moderate",
    "wikipedia_language": "en",
    "stackexchange_site": "stackoverflow",
    "google_ai_model": "gemini-3.5-flash",
    "google_ai_timeout": 60
}
```

| Key | Meaning |
|---|---|
| `default_sources` | Sources and groups searched when none are given |
| `max_results` | Results requested from each source for each query (1 to 100) |
| `rrf_k` | Fusion constant `k` |
| `source_weights` | Per-source score multiplier, for example `{"crossref": 0.5}`; missing sources keep their default weight (see [Ranking](#ranking)) |
| `timeout`, `max_retries` | Per-request timeout in seconds, and retries on rate limits and server errors |
| `max_workers` | Requests run in parallel |
| `region`, `safesearch` | Passed to DuckDuckGo (`region` as `us-en`, `it-it`, ...; `safesearch` as `on`, `moderate`, `off`) |
| `wikipedia_language` | Language of the Wikimedia sources, such as `en` or `it`: the Wikipedia and Wiktionary edition and the Wikidata labels |
| `stackexchange_site` | Stack Exchange site searched by `stackexchange`, such as `stackoverflow`, `superuser` or `serverfault` |
| `google_ai_model`, `google_ai_timeout` | Gemini model used by `google_ai`, and the seconds allowed for one call, searches included |

API keys go in `secrets.json` at the project root (never committed; start from `secrets.json.example`), or in environment variables, which take precedence:

```json
{
    "semantic_scholar_api_key": "your-semantic-scholar-api-key-here",
    "openalex_api_key": "your-openalex-api-key-here",
    "google_api_key": "your-google-api-key-here",
    "stackexchange_api_key": "your-stackexchange-api-key-here",
    "github_token": "your-github-token-here",
    "nvd_api_key": "your-nvd-api-key-here"
}
```

| Key | Environment variable |
|---|---|
| `semantic_scholar_api_key` | `SEMANTIC_SCHOLAR_API_KEY` |
| `openalex_api_key` | `OPENALEX_API_KEY` |
| `google_api_key` | `GOOGLE_API_KEY` |
| `stackexchange_api_key` | `STACKEXCHANGE_API_KEY` |
| `github_token` | `GITHUB_TOKEN` |
| `nvd_api_key` | `NVD_API_KEY` |

Every key but Google's is optional and only raises the source's limits; the Google key is needed only by `google_ai`. A value still holding the template placeholder is ignored with a warning. The Google key is read by the AI client itself, from `GOOGLE_API_KEY` or from `secrets.json` in the **current working directory**: run the tool from the project folder, give the MCP server that folder as its working directory, or set the environment variable. Both files are looked up in the current working directory first, then at the project root. Saving from the GUI never writes the keys into `config.json`.

## Usage

### CLI

```powershell
webminisearch search "retrieval augmented generation" "RAG survey" --sources web academic --max-results 5
webminisearch search "rank fusion" --sources wikipedia arxiv --format json --output report.json
webminisearch sources
webminisearch sources --format json --usable-only
```

`webminisearch sources` lists the sources, their availability and API key state, and the groups. `--format json` prints the same data as JSON (the fields of `SourceInfo`, see [API Reference](#api-reference)), and `--usable-only` keeps only the sources a search would try now.

`search` flags:

| Flag | Meaning |
|---|---|
| `--sources` | Source and group names (default: `default_sources`) |
| `--max-results` | Results per source and query |
| `--format` | `markdown` (default) or `json` |
| `--output` | Write the report to a file; without it the report goes to stdout and progress messages to stderr |
| `--rrf-k` | Fusion constant `k` for this run |
| `--config` | Path to an alternative `config.json` |

The Markdown report opens with a ranking table, followed by the details of each result and the failed requests:

```markdown
| # | Result | Score | Lists | Ranks |
|---|---|---|---|---|
| 1 | [Retrieval-augmented generation](<https://en.wikipedia.org/wiki/Retrieval-augmented_generation>) | 0.0492 | 3/15 | q1: duckduckgo 1, wikipedia 1 · q2: wikipedia 1 |
| 2 | [A Survey on RAG Meeting LLMs](<https://www.semanticscholar.org/paper/eb9c4a07a336e8deefe7b399c550d3af0241238e>) | 0.0481 | 3/15 | q2: arxiv 2, openalex 4, semantic_scholar 1 |
```

`Lists` counts the (query, source) lists the result appears in, out of those that returned. The JSON report carries the same data in full: `global_rank`, `score`, `appearances`, and for each query its `fused_rank` and `source_ranks`.

### MCP

`webminisearch mcp` starts an MCP server on stdio. Example client configuration:

```json
{
    "mcpServers": {
        "webminisearch": {
            "command": "D:/path/to/WebMiniSearch/.venv/Scripts/webminisearch.exe",
            "args": ["mcp"]
        }
    }
}
```

| Tool | Purpose |
|---|---|
| `webminisearch_search(queries, sources=None, max_results=None, output_format="markdown")` | Run the queries and return the ranked report (`markdown` or `json`) |
| `webminisearch_list_sources(output_format="markdown", usable_only=False)` | List sources, groups, availability and API key state (`markdown` or `json`); `usable_only` keeps only the sources a search would try now |

A search where every source fails is reported as a tool error. The Markdown report includes the AI answers when `google_ai` is searched.

### Library

```python
from webminisearch import SearchConfig, render_markdown, search

report = search(["retrieval augmented generation", "RAG survey"], sources=["academic", "wikipedia"], max_results=5)
for result in report.results[:5]:
    print(result.global_rank, f"{result.score:.4f}", result.title, result.url)
print(render_markdown(report))
```

To find out which sources can be searched right now:

```python
from webminisearch import list_sources, usable_sources

print(usable_sources())                  # ['duckduckgo', 'wikipedia', ..., 'europe_pmc']
for info in list_sources():
    print(info.name, info.kind, info.usable, info.key_set, info.billed)
```

#### API Reference

`search(queries, sources=None, max_results=None, config=None) -> SearchReport`
Runs every query on every source and fuses the lists. Raises `ValueError` on empty queries, unknown sources or invalid settings, and `SearchError` when every request fails.
- `queries`: one query (`str`) or a list.
- `sources`: source and group names; `None` uses `config.default_sources`.
- `max_results`: results per (query, source) list; `None` uses `config.max_results`.
- `config`: a `SearchConfig`; `None` loads `config.json` and the API keys.

`SearchConfig.load(path=None, secrets_path=None) -> SearchConfig`
Loads the settings and merges in the API keys. Override fields with `dataclasses.replace`, for example `replace(config, rrf_k=10)`.

`SearchConfig.save(path=None) -> Path`
Writes the settings, without the API keys, to `config.json` (or `path`) and returns the path written.

`list_sources(config=None, usable_only=False) -> list[SourceInfo]`
Describes every source, in registry order; `usable_only` keeps only the sources a search would try now. `config` supplies the API keys, `default_sources` and `source_weights`; `None` loads them. Each `SourceInfo` has:
- `name`, `kind` (`web`, `reference`, `academic`, `technical`, `standards` or `ai`), `description`, `upstream` (where the results really come from);
- `available`: the installed packages support it;
- `usable`: available, and its API key set if it needs one;
- `key_required`, `key_set` (`None` when the source takes no key);
- `billed`: every query is a paid call (`google_ai`);
- `default_weight` and `weight`, the fusion weight in use;
- `in_default`: searched when no sources are given;
- `groups`: the groups that contain it;
- `note`: a readable summary of availability and key state.

`usable_sources(config=None) -> list[str]`
The names of the usable sources, ready to pass to `search(..., sources=...)`.

`render_sources(infos, groups) -> str`, `render_sources_json(infos, groups) -> str`
Render a source list (with `GROUPS`) as Markdown, or as JSON `{"sources": [...], "groups": {...}}`. Groups keep only the listed sources.

`render_markdown(report) -> str`, `SearchReport.to_json() -> str`
Render a report as Markdown or JSON.

`SearchReport` holds `queries`, `sources`, `results` (a list of `RankedResult`), `failures` (a list of `SourceFailure`), `answers` (a list of `AiAnswer`: `query`, `source`, `text`, `search_queries`, `search_suggestions`), `lists_total`, `lists_ok`, `rrf_k` and `max_results`. Each `RankedResult` has `global_rank`, `score`, `title`, `url`, `snippet`, `appearances`, `sources`, `per_query` (a list of `QueryRanking`: `query`, `fused_rank`, `score`, `source_ranks`) and, when known, `doi`, `arxiv_id`, `authors`, `year`, `venue`, `citation_count`.

### GUI

```powershell
webminisearch gui
```

The sidebar holds every setting of `config.json`: sources, results per list and the fusion constant, with per-source weights, the network and region options and the Google AI model in expanders. The buttons under the sources, one per group, replace the selection with that group. The Gemini model is picked from the models your Google key can use, listed once an hour (**Refresh models** reloads the list; listing is not billed); another id can still be typed in. Changes apply to the next search at once; **Save settings** writes them to `config.json` (API keys stay in `secrets.json`). In the main area you type the queries, one per line. The results show the global ranking, one tab per query with the rank from each source, an **AI answers** tab when `google_ai` was searched, the failed requests, and buttons to download the report as JSON or Markdown.

### Windows Integration

`Windows Integration/launch_gui.bat` activates the project's virtual environment and starts the GUI; double-click it, or create a desktop shortcut to it.

## Ranking

Each (query, source) pair produces a ranked list. A result's score is the sum, over every list it appears in, of

```
weight(source) / (k + rank)
```

This is Reciprocal Rank Fusion. It rewards agreement: with the default `k = 60`, a result placed second by three engines (3 / 62 = 0.048) outranks one placed first by a single engine (1 / 61 = 0.016). A larger `k` strengthens this; a smaller one gives top positions more weight. Each source has a default weight, and `source_weights` overrides it:

| Weight | Sources |
|---|---|
| 2 | `google_ai` |
| 1.5 | `semantic_scholar`, `openalex`, `hackernews` |
| 1.25 | `ietf_rfc` |
| 1 | `arxiv`, `crossref`, `duckduckgo`, `stackexchange`, `mdn` |
| 0.75 | `europe_pmc`, `github`, `nvd` |
| 0.5 | `wikipedia`, `wikidata`, `wiktionary` |

The academic and Wikipedia weights come from a benchmark run on 2026-11-22: 12 queries per batch, each source queried on its own, top 5 graded by hand. Semantic Scholar and OpenAlex put all six known papers first. Crossref returns many non-papers (figures, tables, commentaries). Europe PMC is strong on biomedical queries only; restricting it to title, abstract and authors raised its score (nDCG@5 0.43 → 0.54) but not enough to change its weight. Wikipedia's first hit is often right, but the hits after it are mostly noise. The technical, reference and standards sources were measured the same way the same day, one batch per group. Hacker News leads the technical batch: its stories link to well-known articles and documentation. Stack Exchange is steady on how-to questions; MDN is the best source for web APIs and has nothing on anything else; GitHub returns small tutorial repositories for most questions. In the reference batch Wikipedia scores best, then Wikidata, then Wiktionary; their weights are scaled to Wikipedia's 0.5, so both fall to the 0.5 floor. In the standards batch, half RFC and half CVE questions, `ietf_rfc` finds four of the seven known specifications, three of them first; `nvd` finds three of the five known CVEs, one of them first. With `k = 60` weights act strongly when lists do not overlap: a source's first hit at weight 0.5 scores 0.5 / 61 = 0.008, below the tenth hit of a source at weight 1 (1 / 70 = 0.014). Ties are broken by the number of lists, then by the best single rank. The per-query rank applies the same formula to that query's lists only.

Sources that resell the same index count as separate lists: DuckDuckGo serves Bing results. If you add a source built on Bing, select only one of the two, or lower its weight, so that the same index does not count twice.

## Development

```powershell
python -m unittest discover -s tests
```

The suite runs offline against recorded responses in `tests/Input/`. Live searches against the real sources run only when `WEBMINISEARCH_LIVE=1` is set:

```powershell
$env:WEBMINISEARCH_LIVE = "1"; python -m unittest discover -s tests -p "test_live.py"
```

`WEBMINISEARCH_LIVE_AI=1` adds one billed Gemini search to the live tests.

## License

MIT, see [LICENSE](LICENSE).
