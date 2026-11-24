"""MCP tool definitions."""
from __future__ import annotations

from collections.abc import Callable
from typing import Literal


def register_tools(mcp: object) -> None:
    """Register all WebMiniSearch MCP tools with the given MCPServer instance.

    A failed search is raised as ``ToolError``, so the client receives a tool
    error carrying the message instead of a result that looks like a report.

    Args:
        mcp: An ``mcp.server.mcpserver.MCPServer`` instance.
    """
    from mcp.server.mcpserver.exceptions import ToolError

    def _run(call: Callable[[], str]) -> str:
        from webminisearch.engine import describe_error

        try:
            return call()
        except Exception as exc:
            raise ToolError(describe_error(exc)) from exc

    @mcp.tool()
    def webminisearch_search(
        queries: list[str],
        sources: list[str] | None = None,
        max_results: int | None = None,
        output_format: Literal["markdown", "json", "bibtex"] = "markdown",
        bibtex: Literal["off", "entries", "abstracts"] = "off",
    ) -> str:
        """Search the web, encyclopedias, scholarly indexes, developer sites, standards and CVEs, and rank the merged results.

        Sources come in groups, one per kind: 'web' (DuckDuckGo), 'reference'
        (Wikipedia, Wikidata, Wiktionary), 'academic' (arXiv, Semantic Scholar,
        OpenAlex, Crossref, Europe PMC), 'technical' (Stack Exchange, GitHub,
        Hacker News, MDN), 'standards' (IETF RFCs, NVD CVE records) and 'ai'
        (Gemini with Google Search), plus 'all'. Every query is sent to every
        source. Results are deduplicated across sources (by DOI, arXiv id or
        normalised URL) and ranked with Reciprocal Rank Fusion, so documents
        that several sources and queries agree on rank first. Each result
        reports its global rank, its fused rank per query and its rank in each
        source's list. Sources that fail are listed separately; the other
        results are still returned.

        Args:
            queries: One or more search queries.
            sources: Source or group names, such as 'duckduckgo', 'arxiv', 'nvd',
                'academic', 'technical' or 'all' (default: the configured default
                sources). A group skips sources whose required API key is missing.
                'google_ai' (also in 'ai' and 'all') is a billed Gemini call per query
                that also writes an answer, included in the report. Call
                webminisearch_list_sources for the full list.
            max_results: Results requested from each source for each query, 1 to 100
                (default: the configured value, normally 10).
            output_format: 'markdown' for a ranked table with details, 'json' for the
                full structured report, or 'bibtex' for a .bib file holding one entry per
                result, in ranking order (builds entries even with bibtex='off').
            bibtex: 'entries' builds a BibTeX entry for every result: from the DOI's
                registration agency when a DOI is known, else from the sources' metadata,
                else from the page's title, site and URL. Each result then carries 'bibtex'
                with key, entry_type, text, origin ('doi', 'metadata' or 'web') and note
                (why a richer origin was not used). DOI lookups run one at a time, about
                one to four seconds per scholarly result. 'abstracts' also puts the abstract
                in each entry (the one registered with the DOI, else the one a source
                reported), or the snippet as 'annote' when there is none, at no extra cost.

        Returns:
            The ranked report in the requested format.
        """
        def call() -> str:
            from webminisearch.engine import search
            from webminisearch.render import bibtex_for_format, render_report

            mode = bibtex_for_format(output_format, bibtex)
            return render_report(search(queries, sources, max_results, bibtex=mode), output_format)

        return _run(call)

    @mcp.tool()
    def webminisearch_list_sources(
        output_format: Literal["markdown", "json"] = "markdown", usable_only: bool = False,
    ) -> str:
        """List the search sources and source groups, with the state of their API keys.

        Args:
            output_format: 'markdown' for a table of sources followed by the groups,
                or 'json' for {"sources": [...], "groups": {...}}. Each JSON source has
                name, kind, description, upstream (where results come from), usable
                (a search can use it now: its API key is set if it needs one), note,
                key_required, key_set (null when it takes no key), billed (every query
                is a paid call), default_weight, weight (fusion weight in use),
                in_default (searched when no sources are given) and groups.
            usable_only: List only the usable sources; groups keep only those members.

        Returns:
            The source list in the requested format.
        """
        def call() -> str:
            from webminisearch.render import render_source_list
            from webminisearch.sources import list_sources

            return render_source_list(list_sources(usable_only=usable_only), output_format)

        return _run(call)
