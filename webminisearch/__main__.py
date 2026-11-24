"""Command-line entry point: search, sources, mcp and gui subcommands."""
from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from webminisearch import logger
from webminisearch.config import SETTING_BOUNDS
from webminisearch.logger import log_error, log_save
from webminisearch.render import REPORT_FORMATS, SOURCE_FORMATS


def _write_output(text: str, output: str | None) -> None:
    if output is None:
        sys.stdout.write(text)
        sys.stdout.flush()
        return
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    log_save(f"Saved to {path}")


def _fail(exc: Exception) -> None:
    from webminisearch.engine import describe_error

    log_error(f"Error: {describe_error(exc)}")
    sys.exit(1)


def _bibtex_mode(args: argparse.Namespace) -> str:
    """Map the ``--bibtex`` and ``--bibtex-abstracts`` flags onto the search's BibTeX mode."""
    from webminisearch.render import bibtex_for_format

    asked = "abstracts" if args.bibtex_abstracts else "entries" if args.bibtex else "off"
    return bibtex_for_format(args.format, asked)


def cmd_search(args: argparse.Namespace) -> None:
    """Handle the search subcommand.

    Without ``--output`` the report goes to stdout, so progress messages are
    sent to stderr to keep the report clean for redirection.

    Args:
        args: Parsed argument namespace.
    """
    from webminisearch.config import SearchConfig
    from webminisearch.engine import search
    from webminisearch.render import render_report

    if args.output is None:
        logger.set_backend("mcp")
    try:
        config = SearchConfig.load(args.config)
        if args.rrf_k is not None:
            config = replace(config, rrf_k=args.rrf_k)
        report = search(args.queries, args.sources, args.max_results, config, bibtex=_bibtex_mode(args))
        _write_output(render_report(report, args.format), args.output)
    except Exception as exc:
        _fail(exc)


def cmd_sources(args: argparse.Namespace) -> None:
    """Handle the sources subcommand: print the sources and groups.

    Args:
        args: Parsed argument namespace.
    """
    from webminisearch.config import SearchConfig
    from webminisearch.render import render_source_list
    from webminisearch.sources import list_sources

    try:
        infos = list_sources(SearchConfig.load(args.config), usable_only=args.usable_only)
        _write_output(render_source_list(infos, args.format), None)
    except Exception as exc:
        _fail(exc)


def cmd_mcp(args: argparse.Namespace) -> None:
    """Handle the mcp subcommand: start the MCP server on stdio.

    Args:
        args: Parsed argument namespace (unused).
    """
    try:
        from mcp.server.mcpserver import MCPServer
    except ImportError:
        log_error("'mcp' 2.x is not installed. Run: pip install \"mcp>=2.3,<3\"")
        sys.exit(1)
    # stdout carries the JSON-RPC framing in stdio transport; log lines must go to stderr.
    logger.set_backend("mcp")
    from webminisearch.mcp_tools import register_tools

    mcp = MCPServer("WebMiniSearch")
    register_tools(mcp)
    mcp.run()


def cmd_gui(args: argparse.Namespace) -> None:
    """Handle the gui subcommand: launch the Streamlit web interface.

    Args:
        args: Parsed argument namespace (unused).
    """
    app_path = str(Path(__file__).parent / "gui" / "app.py")
    subprocess.run([sys.executable, "-m", "streamlit", "run", app_path])


def build_parser() -> argparse.ArgumentParser:
    """Build and return the top-level argument parser with subcommands.

    Returns:
        Configured argparse.ArgumentParser instance.
    """
    parser = argparse.ArgumentParser(
        prog="webminisearch",
        description="Search the web, encyclopedias, scholarly indexes, developer sites, standards and CVE "
                    "records; rank the merged results.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    search_parser = subparsers.add_parser("search", help="Run one or more queries and print the ranked report.")
    search_parser.add_argument("queries", nargs="+", help="One or more search queries.")
    search_parser.add_argument(
        "--sources", nargs="+", default=None,
        help="Source or group names (see 'webminisearch sources'). Default: default_sources in config.json.",
    )
    low, high = SETTING_BOUNDS["max_results"]
    search_parser.add_argument("--max-results", type=int, default=None,
                               help=f"Results per source and query, {low} to {high}. "
                                    "Default: max_results in config.json.")
    search_parser.add_argument("--format", choices=list(REPORT_FORMATS), default="markdown",
                               help="Report format; 'bibtex' writes a .bib file with one entry per result.")
    search_parser.add_argument("--bibtex", action="store_true",
                               help="Add a BibTeX entry to every result: DOI metadata, else the sources' "
                                    "metadata, else title and URL.")
    search_parser.add_argument("--bibtex-abstracts", action="store_true",
                               help="Add BibTeX entries with the abstract (from the DOI record, else the "
                                    "sources), or the snippet as annote when there is none. Implies --bibtex.")
    search_parser.add_argument("--output", default=None, help="Write the report to this file instead of stdout.")
    search_parser.add_argument("--rrf-k", type=int, default=None,
                               help="Rank fusion constant k. Default: rrf_k in config.json.")
    search_parser.add_argument("--config", default=None, help="Path to config.json.")
    search_parser.set_defaults(func=cmd_search)

    sources_parser = subparsers.add_parser("sources", help="List sources, groups and API key state.")
    sources_parser.add_argument("--format", choices=list(SOURCE_FORMATS), default="markdown", help="Output format.")
    sources_parser.add_argument("--usable-only", action="store_true",
                                help="List only the sources a search can use now (API key set if needed).")
    sources_parser.add_argument("--config", default=None, help="Path to config.json.")
    sources_parser.set_defaults(func=cmd_sources)

    mcp_parser = subparsers.add_parser("mcp", help="Start the MCP server on stdio.")
    mcp_parser.set_defaults(func=cmd_mcp)

    gui_parser = subparsers.add_parser("gui", help="Launch the Streamlit web interface.")
    gui_parser.set_defaults(func=cmd_gui)
    return parser


def main() -> None:
    """Parse arguments and dispatch to the subcommand handler."""
    from webminisearch.ai_client import prepare_ai_process

    logger.ensure_utf8_streams()
    prepare_ai_process()
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
