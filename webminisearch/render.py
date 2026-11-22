"""Markdown and BibTeX rendering of a search report, and Markdown or JSON rendering of the source list."""
from __future__ import annotations

import json
import urllib.parse
from dataclasses import asdict

from webminisearch.models import AiAnswer, BibEntry, RankedResult, SearchReport, SourceInfo

_DETAIL_SNIPPET_CHARS = 300
_ORIGIN_LABELS = {"doi": "DOI metadata", "metadata": "the sources' metadata", "web": "the page's title and URL"}


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _link_text(text: str) -> str:
    return _cell(text).replace("[", "\\[").replace("]", "\\]")


def format_ranks(result: RankedResult, queries: list[str]) -> str:
    """Summarise a result's ranks as ``q1: duckduckgo 2, wikipedia 1 · q2: arxiv 1``.

    Args:
        result: A fused result.
        queries: The report's queries, to number them.

    Returns:
        The compact rank summary.
    """
    labels = {query: f"q{i}" for i, query in enumerate(queries, start=1)}
    parts = []
    for ranking in result.per_query:
        ranks = ", ".join(f"{source} {rank}" for source, rank in ranking.source_ranks.items())
        parts.append(f"{labels.get(ranking.query, ranking.query)}: {ranks}")
    return " · ".join(parts)


def _metadata(result: RankedResult) -> str:
    authors = ", ".join(result.authors[:3]) + (" et al." if len(result.authors) > 3 else "")
    parts = [p for p in (authors, result.venue, str(result.year) if result.year else "") if p]
    if result.citation_count is not None:
        parts.append(f"{result.citation_count} citation{'' if result.citation_count == 1 else 's'}")
    if result.doi:
        parts.append(f"DOI {result.doi}")
    return " · ".join(parts)


def bibtex_caption(entry: BibEntry) -> str:
    """Say where an entry's fields come from, and why a richer origin failed.

    Args:
        entry: A BibTeX entry.

    Returns:
        Text such as ``BibTeX from DOI metadata``.
    """
    caption = f"BibTeX from {_ORIGIN_LABELS.get(entry.origin, entry.origin)}"
    return f"{caption} ({entry.note})" if entry.note else caption


def _answer_lines(answer: AiAnswer, label: str) -> list[str]:
    # Quoted, so headings and rules in the model's Markdown stay inside the answer.
    quoted = [f"> {line}".rstrip() for line in (answer.text or "(no answer text)").splitlines()]
    lines = [f"### {label} `{answer.query}` ({answer.source})", "", *quoted, ""]
    if answer.search_queries:
        links = ", ".join(
            f"[{q}](<https://www.google.com/search?q={urllib.parse.quote_plus(q)}>)" for q in answer.search_queries
        )
        lines += [f"Searched for: {links}", ""]
    return lines


def render_markdown(report: SearchReport) -> str:
    """Render a report as Markdown: a ranking table, details, AI answers, then failures.

    Args:
        report: The search report.

    Returns:
        Markdown text.
    """
    lines = ["# Search results", ""]
    lines.append("**Queries:** " + " · ".join(f"q{i} `{q}`" for i, q in enumerate(report.queries, start=1)) + "  ")
    lines.append(f"**Sources:** {', '.join(report.sources)}  ")
    lines.append(f"**Lists:** {report.lists_ok} of {report.lists_total} returned · "
                 f"RRF k = {report.rrf_k} · up to {report.max_results} results per list")
    lines.append("")

    if not report.results:
        lines += ["No results.", ""]
    else:
        lines += ["| # | Result | Score | Lists | Ranks |", "|---|---|---|---|---|"]
        for r in report.results:
            lines.append(
                f"| {r.global_rank} | [{_link_text(r.title)}](<{r.url}>) | {r.score:.4f} "
                f"| {r.appearances}/{report.lists_ok} | {_cell(format_ranks(r, report.queries))} |"
            )
        lines += ["", "## Details", ""]
        for r in report.results:
            lines.append(f"### {r.global_rank}. {r.title}")
            lines.append("")
            lines.append(f"<{r.url}>  ")
            meta = _metadata(r)
            if meta:
                lines.append(f"{meta}  ")
            if r.snippet:
                snippet = r.snippet if len(r.snippet) <= _DETAIL_SNIPPET_CHARS else r.snippet[:_DETAIL_SNIPPET_CHARS - 1] + "…"
                lines.append(snippet)
            if r.bibtex:
                lines += ["", bibtex_caption(r.bibtex) + ":", "", "```bibtex", r.bibtex.text, "```"]
            lines.append("")

    if report.answers:
        labels = {query: f"q{i}" for i, query in enumerate(report.queries, start=1)}
        lines += ["## AI answers", ""]
        for answer in report.answers:
            lines += _answer_lines(answer, labels.get(answer.query, ""))

    if report.failures:
        lines += ["## Failures", ""]
        lines += [f"- `{f.source}` for `{f.query}`: {f.error}" for f in report.failures]
        lines.append("")
    return "\n".join(lines)


def render_bibtex(report: SearchReport) -> str:
    """Render the report's BibTeX entries as a ``.bib`` file, in ranking order.

    Args:
        report: A report searched with ``bibtex=True``; results without an
            entry are skipped.

    Returns:
        The entries separated by blank lines, or ``""`` when there are none.
    """
    entries = [r.bibtex.text for r in report.results if r.bibtex]
    return "\n\n".join(entries) + "\n" if entries else ""


def _listed_groups(infos: list[SourceInfo], groups: dict[str, list[str]]) -> dict[str, list[str]]:
    """Restrict the groups to the listed sources, dropping the groups left empty."""
    listed = {info.name for info in infos}
    restricted = {name: [m for m in members if m in listed] for name, members in groups.items()}
    return {name: members for name, members in restricted.items() if members}


def render_sources(infos: list[SourceInfo], groups: dict[str, list[str]]) -> str:
    """Render the source list as Markdown.

    Args:
        infos: Source descriptions.
        groups: Group names and their members; only the listed sources are shown.

    Returns:
        Markdown text.
    """
    lines = ["| Source | Kind | Results from | Available | Note |", "|---|---|---|---|---|"]
    for info in infos:
        lines.append(f"| `{info.name}` | {info.kind} | {info.upstream} | "
                     f"{'yes' if info.available else 'no'} | {_cell(info.note)} |")
    lines += ["", "Groups:"]
    lines += [f"- `{name}`: {', '.join(members)}" for name, members in _listed_groups(infos, groups).items()]
    return "\n".join(lines) + "\n"


def render_sources_json(infos: list[SourceInfo], groups: dict[str, list[str]], indent: int = 2) -> str:
    """Serialise the source list to JSON: ``{"sources": [...], "groups": {...}}``.

    Args:
        infos: Source descriptions, one object each with every ``SourceInfo`` field.
        groups: Group names and their members; only the listed sources are kept.
        indent: Indentation width.

    Returns:
        The JSON text.
    """
    data = {"sources": [asdict(info) for info in infos], "groups": _listed_groups(infos, groups)}
    return json.dumps(data, indent=indent, ensure_ascii=False)
