# Library API reference

The public functions and data classes of the `webminisearch` package. A first example is in the [README](../README.md#library).

`search(queries, sources=None, max_results=None, config=None, bibtex="off") -> SearchReport`
Runs every query on every source and fuses the lists. Raises `ValueError` on empty queries, an unknown source, a source named on its own whose required API key is missing, an unknown `bibtex` mode or invalid settings, and `SearchError` when every request fails.
- `queries`: one query (`str`) or a list.
- `sources`: one source or group name (`str`) or a list; `None` uses `config.default_sources`. A group skips the sources whose required API key is missing.
- `max_results`: results per (query, source) list; `None` uses `config.max_results`.
- `config`: a `SearchConfig`; `None` loads `config.json` and the API keys.
- `bibtex` (`BibtexMode`): `"off"`; `"entries"` fills `RankedResult.bibtex` (see `attach_bibtex`); `"abstracts"` also puts the abstract in each entry, or the snippet as `annote` when there is none.

`attach_bibtex(results, config, bibtex="entries", accessed=None)`
Fills `bibtex` on each `RankedResult`, in place, with keys unique across the list. `bibtex` is `"entries"` or `"abstracts"` (the DOI's abstract first, then the sources'); `"off"` leaves the results untouched. `accessed` is the date written in web entries (`None`: today). The chain and its limits are in [bibtex.md](bibtex.md).

`describe_error(exc) -> str`
The message every interface shows for an error: a source's or a search's own message as it is, anything else as `Type: message`.

`SearchConfig.load(path=None, secrets_path=None) -> SearchConfig`
Loads the settings and merges in the API keys. An explicit path that does not exist raises `FileNotFoundError`; a file that is not a JSON object raises `ValueError` naming the file. Override fields with `dataclasses.replace`, for example `replace(config, rrf_k=10)`.

`SearchConfig.save(path=None) -> Path`
Writes the settings, without the API keys, to `config.json` (or `path`) and returns the path written.

`SearchConfig.validate()`
Checks the type and range of every setting and raises `ValueError` on the first wrong one. `search()` calls it.

`list_sources(config=None, usable_only=False) -> list[SourceInfo]`
Describes every source, in registry order; `usable_only` keeps only the sources a search can use now. `config` supplies the API keys, `default_sources` and `source_weights`; `None` loads them. Each `SourceInfo` has:
- `name`, `kind` (`web`, `reference`, `academic`, `technical`, `standards` or `ai`), `description`, `upstream` (where the results really come from);
- `usable`: its API key is set if it needs one;
- `key_required`, `key_set` (`None` when the source takes no key). For `google_api_key`, `key_set` is computed as the AI client finds the key: from `GOOGLE_API_KEY` or `secrets.json` in the current working directory;
- `billed`: every query is a paid call (`google_ai`);
- `default_weight` and `weight`, the fusion weight in use;
- `in_default`: searched when no sources are given;
- `groups`: the groups that contain it;
- `note`: the key state in words (`API key set`, `no API key: optional, lower limits`, `API key required, not found`, or empty).

`usable_sources(config=None) -> list[str]`
The names of the usable sources, ready to pass to `search(..., sources=...)`.

`render_report(report, output_format) -> str`, `render_source_list(infos, output_format) -> str`
Render a report as `markdown`, `json` or `bibtex`, or a source list as `markdown` or `json`; any other format raises `ValueError`. The formats are the keys of `render.REPORT_FORMATS` and `render.SOURCE_FORMATS`, which the CLI, the MCP tools and the GUI all use.

`render_markdown(report)`, `render_json(report)`, `render_bibtex(report)`
The three report renderers. The Markdown escapes titles, snippets and errors, so `<use>` or an HTML error page shows as written. `render_bibtex` gives the report's entries as a `.bib` file, in ranking order, or `""` when no result has one.

`render_sources(infos)`, `render_sources_json(infos)`
Render a source list as Markdown, or as JSON `{"sources": [...], "groups": {...}}`. The groups are those of the listed sources and hold only them.

`SearchReport` holds `queries`, `sources`, `results` (a list of `RankedResult`), `failures` (a list of `SourceFailure`), `answers` (a list of `AiAnswer`: `query`, `source`, `text`, `search_queries`, `search_suggestions`), `lists_total`, `lists_ok`, `rrf_k` and `max_results`; `query_label(query)` gives a query's label (`q1`), and `to_json()` the whole report as JSON.

Each `RankedResult` has `key` (its identity: `doi:...`, `arxiv:...` or `url:...`), `global_rank`, `score`, `title` (the first non-empty title in rank order, else the URL's domain), `url`, `snippet`, `appearances`, `sources`, `kinds` (the kinds of those sources), `per_query` (a list of `QueryRanking`: `query`, `fused_rank`, `score`, `source_ranks`; `ranking_for(query)` picks one), `urls` (every distinct URL of its occurrences) and, when known, `doi`, `arxiv_id`, `authors`, `year`, `venue`, `citation_count` and `abstract` (the longest whole abstract a source reported, only arXiv, Semantic Scholar, OpenAlex, Crossref, Europe PMC and IETF RFC report one; `snippet` is the start of the same text, clipped to 500 characters). When a published DOI and arXiv's DataCite DOI (`10.48550/arxiv.*`) both describe the result, `doi` and `key` use the published one.

Scholarly results also carry, when a source reports them (all `None` otherwise):

- `pdf_url`: a PDF that is free to read, never a paywalled one. It is the first a source reported, in rank order, or else `https://arxiv.org/pdf/<id>` for any result with an `arxiv_id`. Nothing is downloaded.
- `open_access`: `True` when a source reports the work as free to read or a free PDF is known, `False` when the sources that say anything all say it is closed.
- `license`: normalised to OpenAlex's form: `cc-by`, `cc-by-nc-nd`, `cc0`, `publisher-specific-oa`.
- `publication_type`: one of `article`, `conference-paper`, `book`, `chapter`, `report`, `thesis`, `preprint`, `dataset`, `standard` (`models.PUBLICATION_TYPES`); a published type wins over `preprint`.
- `volume`, `issue`, `pages` (`45-67`, or an article number) and `publisher`.

Which source reports what is in [sources.md](sources.md#pdfs-and-bibliographic-details). The same fields exist on `SearchHit`, as each source reported them. `bibtex` is a `BibEntry` (`key`, `entry_type`, `text`, `origin`: `doi`, `metadata` or `web`, and `note`: why a richer origin was not used) when the search asked for it, else `None`.
