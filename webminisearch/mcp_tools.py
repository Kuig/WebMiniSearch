"""MCP tool definitions."""
from __future__ import annotations

from collections.abc import Callable

OUTPUT_FORMATS = ("markdown", "json")
SEARCH_FORMATS = (*OUTPUT_FORMATS, "bibtex")


def register_tools(mcp: object) -> None:
    """Register all WebMiniSearch MCP tools with the given MCPServer instance.

    A failed search is raised as ``ToolError``, so the client receives a tool
    error carrying the message instead of a result that looks like a report.

    Args:
        mcp: An ``mcp.server.mcpserver.MCPServer`` instance.
    """
    from mcp.server.mcpserver.exceptions import ToolError

    def _run(call: Callable[[], str]) -> str:
        try:
            return call()
        except Exception as exc:
            raise ToolError(f"{type(exc).__name__}: {exc}") from exc

    @mcp.tool()
    def webminisearch_search(
        queries: list[str],
        sources: list[str] | None = None,
        max_results: int | None = None,
        output_format: str = "markdown",
        bibtex: bool = False,
        bibtex_abstracts: bool = False,
    ) -> str:
        """Search the web, Wikipedia and academic indexes, and rank the merged results.

        Every query is sent to every source. Results are deduplicated across
        sources (by DOI, arXiv id or normalised URL) and ranked with
        Reciprocal Rank Fusion, so documents that several sources and queries
        agree on rank first. Each result reports its global rank, its fused
        rank per query and its rank in each source's list. Sources that fail
        are listed separately; the other results are still returned.

        Args:
            queries: One or more search queries.
            sources: Source or group names, such as 'duckduckgo', 'wikipedia', 'arxiv',
                'google_ai', 'web', 'academic', 'ai' or 'all' (default: the configured
                default sources). 'google_ai' (also in 'ai' and 'all') is a billed Gemini
                call per query that also writes an answer, included in the report.
                Call webminisearch_list_sources for the full list.
            max_results: Results requested from each source for each query, 1 to 100
                (default: the configured value, normally 10).
            output_format: 'markdown' for a ranked table with details, 'json' for the
                full structured report, or 'bibtex' for a .bib file holding one entry per
                result, in ranking order (implies bibtex=True).
            bibtex: Also build a BibTeX entry for every result: from the DOI's registration
                agency when a DOI is known, else from the sources' metadata, else from the
                page's title, site and URL. Each result then carries 'bibtex' with key,
                entry_type, text, origin ('doi', 'metadata' or 'web') and note (why a richer
                origin was not used). DOI lookups run one at a time, about one to four
                seconds per scholarly result.
            bibtex_abstracts: Also put the abstract in each entry (the one registered with
                the DOI, else the one a source reported), or the result's snippet as
                'annote' when there is none. Implies bibtex; costs no extra request.

        Returns:
            The ranked report in the requested format.
        """
        def call() -> str:
            from webminisearch.engine import search
            from webminisearch.render import render_bibtex, render_markdown

            if output_format not in SEARCH_FORMATS:
                raise ValueError(f"output_format must be one of {', '.join(SEARCH_FORMATS)}")
            report = search(queries, sources, max_results, bibtex=bibtex or output_format == "bibtex",
                            bibtex_abstracts=bibtex_abstracts)
            if output_format == "bibtex":
                return render_bibtex(report)
            return report.to_json() if output_format == "json" else render_markdown(report)

        return _run(call)

    @mcp.tool()
    def webminisearch_list_sources(output_format: str = "markdown", usable_only: bool = False) -> str:
        """List the search sources and source groups, with availability and API key state.

        Args:
            output_format: 'markdown' for a table of sources followed by the groups,
                or 'json' for {"sources": [...], "groups": {...}}. Each JSON source has
                name, kind, description, upstream (where results come from), available
                (supported by the installed packages), usable (a search would try it now:
                available, and its API key set if it needs one), note, key_required,
                key_set (null when it takes no key), billed (every query is a paid call),
                default_weight, weight (fusion weight in use), in_default (searched when
                no sources are given) and groups.
            usable_only: List only the usable sources; groups keep only those members.

        Returns:
            The source list in the requested format.
        """
        def call() -> str:
            from webminisearch.render import render_sources, render_sources_json
            from webminisearch.sources import GROUPS, list_sources

            if output_format not in OUTPUT_FORMATS:
                raise ValueError(f"output_format must be one of {', '.join(OUTPUT_FORMATS)}")
            infos = list_sources(usable_only=usable_only)
            return render_sources_json(infos, GROUPS) if output_format == "json" else render_sources(infos, GROUPS)

        return _run(call)
