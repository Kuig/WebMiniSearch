# Library API reference

The public functions and data classes of the `webminisearch` package. A first example is in the [README](../README.md#library).

`search(queries, sources=None, max_results=None, config=None, bibtex=False, bibtex_abstracts=False) -> SearchReport`
Runs every query on every source and fuses the lists. Raises `ValueError` on empty queries, unknown sources or invalid settings, and `SearchError` when every request fails.
- `queries`: one query (`str`) or a list.
- `sources`: source and group names; `None` uses `config.default_sources`.
- `max_results`: results per (query, source) list; `None` uses `config.max_results`.
- `config`: a `SearchConfig`; `None` loads `config.json` and the API keys.
- `bibtex`: also fill `RankedResult.bibtex` (see `attach_bibtex`).
- `bibtex_abstracts`: entries with the abstract, or the snippet as `annote` when there is none; implies `bibtex`.

`attach_bibtex(results, config, accessed=None, abstracts=False)`
Fills `bibtex` on each `RankedResult`, in place, with keys unique across the list. `accessed` is the date written in web entries (`None`: today). `abstracts` adds the abstract: the DOI's first, then the sources'. The chain and its limits are in [bibtex.md](bibtex.md).

`render_bibtex(report) -> str`
The report's entries as a `.bib` file, in ranking order; `""` when no result has one.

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

`SearchReport` holds `queries`, `sources`, `results` (a list of `RankedResult`), `failures` (a list of `SourceFailure`), `answers` (a list of `AiAnswer`: `query`, `source`, `text`, `search_queries`, `search_suggestions`), `lists_total`, `lists_ok`, `rrf_k` and `max_results`. Each `RankedResult` has `global_rank`, `score`, `title`, `url`, `snippet`, `appearances`, `sources`, `per_query` (a list of `QueryRanking`: `query`, `fused_rank`, `score`, `source_ranks`) and, when known, `doi`, `arxiv_id`, `authors`, `year`, `venue`, `citation_count` and `abstract` (the longest whole abstract a source reported; `snippet` is clipped to 500 characters). `SearchHit.abstract` is set only by sources with a real abstract: arXiv, Semantic Scholar, OpenAlex, Crossref, Europe PMC and IETF RFC. `bibtex` is a `BibEntry` (`key`, `entry_type`, `text`, `origin`: `doi`, `metadata` or `web`, and `note`: why a richer origin was not used) when the search asked for it, else `None`.
