"""MCP tool definitions."""
from __future__ import annotations

from collections.abc import Callable

OUTPUT_FORMATS = ("markdown", "json")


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
            output_format: 'markdown' for a ranked table with details, or 'json' for
                the full structured report.

        Returns:
            The ranked report in the requested format.
        """
        def call() -> str:
            from webminisearch.engine import search
            from webminisearch.render import render_markdown

            if output_format not in OUTPUT_FORMATS:
                raise ValueError(f"output_format must be one of {', '.join(OUTPUT_FORMATS)}")
            report = search(queries, sources, max_results)
            return report.to_json() if output_format == "json" else render_markdown(report)

        return _run(call)

    @mcp.tool()
    def webminisearch_list_sources() -> str:
        """List the available search sources and source groups.

        Returns:
            A Markdown table of sources (kind, where results come from,
            availability, API key state) followed by the groups.
        """
        def call() -> str:
            from webminisearch.render import render_sources
            from webminisearch.sources import GROUPS, list_sources

            return render_sources(list_sources(), GROUPS)

        return _run(call)
