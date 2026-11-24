# WebMiniSearch

## Overview

WebMiniSearch sends one or more queries to several search sources and merges what comes back into a single ranking. It only searches: it returns titles, links and snippets, and leaves fetching the pages to other tools.

For every result it reports:

- its rank in each source's list, for each query;
- its fused rank for each query;
- a **global rank** over every query and source, computed with Reciprocal Rank Fusion (see [Ranking](#ranking)).

The same document found by several sources is merged into one result, matched by DOI, arXiv identifier or normalised URL. Scholarly results also carry their citation count (the highest any source reports), shown for reference and not used in the ranking. On request, every result also gets a BibTeX entry (see [docs/bibtex.md](docs/bibtex.md)).

| Source | Kind | Access | Notes |
|---|---|---|---|
| `duckduckgo` | web | scraped HTML page | Serves Bing results; one page, about 10 results per query |
| `wikipedia` | reference | MediaWiki API | Language set by `wikimedia_language` |
| `wikidata` | reference | MediaWiki API (full-text search) | Items with label and description; finds an item by its description too. Labels in `wikimedia_language` |
| `wiktionary` | reference | MediaWiki API | Dictionary entries; edition set by `wikimedia_language` |
| `arxiv` | academic | arXiv API | 3 s between requests |
| `semantic_scholar` | academic | Academic Graph API | API key recommended: anonymous requests are often refused. 1 request per second, retried with backoff |
| `openalex` | academic | OpenAlex API | Small anonymous allowance; a free key raises it |
| `crossref` | academic | Crossref REST API | One request per second |
| `europe_pmc` | academic | Europe PMC REST API | Life sciences; matches title, abstract and authors, exact title phrase first |
| `stackexchange` | technical | Stack Exchange API | Questions on the site set by `stackexchange_site`; 300 requests a day without a key, 10,000 with a free one |
| `github` | technical | GitHub search API | Repositories; 6 s between requests without a token (10 a minute), 2 s with one |
| `hackernews` | technical | Algolia HN search API | Stories, linked to the page they share |
| `mdn` | technical | MDN site search | MDN Web Docs in English; the API is the site's own, not a documented one |
| `ietf_rfc` | standards | Datatracker API | RFCs holding the query as a phrase in the title, then in the abstract, oldest first |
| `nvd` | standards | NVD CVE API 2.0 | CVE records; 6 s between requests without a key, 0.6 s with one |
| `google_ai` | ai | Gemini with Google Search grounding | Google API key required; **every query is a billed model call**. Weighs 2 by default; keeps every cited page; also writes an answer |

Groups can be used wherever a source name is accepted: one per kind (`web`, `reference`, `academic`, `technical`, `standards`, `ai`) and `all`. A group skips the sources whose required API key is missing, so without a Google key `all` leaves `google_ai` out; a source named on its own without its required key is an error. With the key, `all` includes `google_ai`, so it is billed too; no default source is.

How each source searches, and what it cannot find, is described in [docs/sources.md](docs/sources.md).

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

Everything works without configuration. To change a setting, create `config.json` at the project root (or save it from the GUI) with only the keys you need:

```json
{
    "default_sources": ["web", "academic"],
    "max_results": 5
}
```

API keys go in `secrets.json` (start from `secrets.json.example`) or in environment variables, which take precedence. Every key is optional except Google's, needed only by `google_ai`; it is read from `GOOGLE_API_KEY` or from `secrets.json` in the **current working directory**, so run the tool from the project folder or set the variable. Every setting and key is listed in [docs/configuration.md](docs/configuration.md).

## Usage

### CLI

```powershell
webminisearch search "retrieval augmented generation" "RAG survey" --sources web academic --max-results 5
webminisearch search "rank fusion" --sources wikipedia arxiv --format json --output report.json
webminisearch search "deep learning" --sources academic --max-results 3 --format bibtex --output refs.bib
webminisearch sources
webminisearch sources --format json --usable-only
```

`webminisearch sources` lists the sources, whether each can be used now, the state of its API key, and the groups. `--format json` prints the same data as JSON (the fields of `SourceInfo`, see [docs/api.md](docs/api.md)), and `--usable-only` keeps only the sources a search can use now.

`search` flags:

| Flag | Meaning |
|---|---|
| `--sources` | Source and group names (default: `default_sources`) |
| `--max-results` | Results per source and query |
| `--format` | `markdown` (default), `json`, or `bibtex` for a `.bib` file with one entry per result |
| `--bibtex` | Add a BibTeX entry to every result of the Markdown or JSON report |
| `--bibtex-abstracts` | Entries with the abstract, or the snippet as `annote` when there is none; implies `--bibtex` |
| `--output` | Write the report to a file; without it the report goes to stdout and progress messages to stderr |
| `--rrf-k` | Fusion constant `k` for this run |
| `--config` | Path to an alternative `config.json`; a path that does not exist is an error |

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
| `webminisearch_search(queries, sources=None, max_results=None, output_format="markdown", bibtex="off")` | Run the queries and return the ranked report (`markdown`, `json`, or `bibtex` for a `.bib` file); `bibtex="entries"` adds an entry to every result, `"abstracts"` puts the abstract in it |
| `webminisearch_list_sources(output_format="markdown", usable_only=False)` | List sources, groups and API key state (`markdown` or `json`); `usable_only` keeps only the sources a search can use now |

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

Every public function and data class is described in [docs/api.md](docs/api.md).

### GUI

```powershell
webminisearch gui
```

The sidebar holds every setting of `config.json`: sources, results per list and the fusion constant, with per-source weights, the network, DuckDuckGo and Wikimedia options and the Google AI model in expanders. Sources whose required API key is missing are not offered. The buttons under the sources, one per group, replace the selection with that group. A `config.json` that cannot be read is reported in the sidebar, and the defaults are used. The Gemini model is picked from the models your Google key can use, listed once an hour (**Refresh models** reloads the list; listing is not billed); another id can still be typed in. Changes apply to the next search at once; **Save settings** writes them to `config.json` (API keys stay in `secrets.json`). In the main area you type the queries, one per line. The results show the global ranking (with a link to a free PDF when one is known), one tab per query with the rank from each source, an **AI answers** tab when `google_ai` was searched, the failed requests, and buttons to download the report as JSON or Markdown. The **BibTeX** control under the queries adds an entry to every result and a button to download them as a `.bib` file; **BibTeX with abstracts** puts the abstract in each entry too.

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

## Documentation

- [docs/configuration.md](docs/configuration.md): every setting and API key, with defaults.
- [docs/api.md](docs/api.md): the library API.
- [docs/sources.md](docs/sources.md): how each source searches, and what it cannot find.
- [docs/bibtex.md](docs/bibtex.md): where BibTeX entries come from, and their limits.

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
