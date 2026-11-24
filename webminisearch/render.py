"""Rendering of a search report (Markdown, JSON, BibTeX) and of the source list (Markdown, JSON).

The format tables :data:`REPORT_FORMATS` and :data:`SOURCE_FORMATS` are the
one place every interface reads its formats from.
"""
from __future__ import annotations

import json
import re
import urllib.parse
from collections.abc import Callable
from dataclasses import asdict
from typing import Literal

from webminisearch.models import AiAnswer, BibEntry, RankedResult, SearchReport, SourceInfo

ReportFormat = Literal["markdown", "json", "bibtex"]
SourceFormat = Literal["markdown", "json"]

_DETAIL_SNIPPET_CHARS = 300
_ORIGIN_LABELS = {"doi": "DOI metadata", "metadata": "the sources' metadata", "web": "the page's title and URL"}
_MARKDOWN_SPECIAL_RE = re.compile(r"([\\`*_\[\]<>&|])")
_BACKTICKS_RE = re.compile(r"`+")


def escape_markdown(text: str) -> str:
    """Make text show as written in Markdown, inside a table cell too.

    Markup characters, angle brackets and ``&`` are backslash-escaped, so a
    title such as ``<use>`` or ``__init__`` is not read as HTML or emphasis,
    and line breaks become spaces.

    Args:
        text: Plain text.

    Returns:
        The escaped text, on one line.
    """
    return _MARKDOWN_SPECIAL_RE.sub(r"\\\1", " ".join(text.split()))


def code_span(text: str) -> str:
    """Wrap text in a Markdown code span that its own backticks cannot close.

    Args:
        text: Plain text, such as a query or an error message.

    Returns:
        The code span, on one line.
    """
    text = " ".join(text.split())
    fence = "`" * (max((len(run) for run in _BACKTICKS_RE.findall(text)), default=0) + 1)
    padding = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{padding}{text}{padding}{fence}"


def format_ranks(result: RankedResult, report: SearchReport) -> str:
    """Summarise a result's ranks as ``q1: duckduckgo 2, wikipedia 1 · q2: arxiv 1``.

    Args:
        result: A fused result.
        report: The report holding it, to number the queries.

    Returns:
        The compact rank summary.
    """
    parts = []
    for ranking in result.per_query:
        ranks = ", ".join(f"{source} {rank}" for source, rank in ranking.source_ranks.items())
        parts.append(f"{report.query_label(ranking.query) or ranking.query}: {ranks}")
    return " · ".join(parts)


def _volume_issue(result: RankedResult) -> str:
    """Return ``vol. 12(3)``, ``vol. 12``, ``no. 3`` or ``""``."""
    if result.volume:
        return f"vol. {result.volume}" + (f"({result.issue})" if result.issue else "")
    return f"no. {result.issue}" if result.issue else ""


def _pages(pages: str | None) -> str:
    """Return ``pp. 45-67`` for a range, ``p. 1919972`` for one page or an article number."""
    if not pages:
        return ""
    return f"pp. {pages}" if "-" in pages else f"p. {pages}"


def metadata_parts(result: RankedResult, max_authors: int = 3) -> list[str]:
    """List a result's bibliographic details, for one line of details.

    The parts are the authors, venue, volume and issue, pages, publisher
    (unless it repeats the venue), year, citations, open access with its
    licence, and DOI.

    Args:
        result: A fused result.
        max_authors: Authors named before ``et al.``.

    Returns:
        The non-empty parts, as plain text.
    """
    authors = ", ".join(result.authors[:max_authors]) + (" et al." if len(result.authors) > max_authors else "")
    publisher = result.publisher if (result.publisher or "").casefold() != (result.venue or "").casefold() else ""
    parts = [p for p in (
        authors, result.venue, _volume_issue(result), _pages(result.pages),
        publisher, str(result.year) if result.year else "",
    ) if p]
    if result.citation_count is not None:
        parts.append(f"{result.citation_count} citation{'' if result.citation_count == 1 else 's'}")
    if result.open_access:
        parts.append(f"open access ({result.license})" if result.license else "open access")
    if result.doi:
        parts.append(f"DOI {result.doi}")
    return parts


def failure_lines(report: SearchReport) -> list[str]:
    """Render the failed requests as Markdown list items.

    Args:
        report: The search report.

    Returns:
        One ``- `source` for `query`: error`` line per failure; the error is
        a code span, so an HTML error page shows as text.
    """
    return [f"- `{f.source}` for {code_span(f.query)}: {code_span(f.error)}" for f in report.failures]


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
    lines = [f"### {label} {code_span(answer.query)} ({answer.source})", "", *quoted, ""]
    if answer.search_queries:
        links = ", ".join(
            f"[{escape_markdown(q)}](<https://www.google.com/search?q={urllib.parse.quote_plus(q)}>)"
            for q in answer.search_queries
        )
        lines += [f"Searched for: {links}", ""]
    return lines


def _detail_lines(result: RankedResult) -> list[str]:
    lines = [f"### {result.global_rank}. {escape_markdown(result.title)}", "", f"<{result.url}>  "]
    if result.pdf_url:
        lines.append(f"PDF: <{result.pdf_url}>  ")
    meta = metadata_parts(result)
    if meta:
        lines.append(escape_markdown(" · ".join(meta)) + "  ")
    if result.snippet:
        snippet = result.snippet
        if len(snippet) > _DETAIL_SNIPPET_CHARS:
            snippet = snippet[:_DETAIL_SNIPPET_CHARS - 1] + "…"
        lines.append(escape_markdown(snippet))
    if result.bibtex:
        lines += ["", bibtex_caption(result.bibtex) + ":", "", "```bibtex", result.bibtex.text, "```"]
    return [*lines, ""]


def render_markdown(report: SearchReport) -> str:
    """Render a report as Markdown: a ranking table, details, AI answers, then failures.

    Titles, snippets and errors are escaped, so they show as written.

    Args:
        report: The search report.

    Returns:
        Markdown text.
    """
    queries = " · ".join(f"{report.query_label(q)} {code_span(q)}" for q in report.queries)
    lines = [
        "# Search results", "",
        f"**Queries:** {queries}  ",
        f"**Sources:** {', '.join(report.sources)}  ",
        f"**Lists:** {report.lists_ok} of {report.lists_total} returned · "
        f"RRF k = {report.rrf_k} · up to {report.max_results} results per list",
        "",
    ]
    if not report.results:
        lines += ["No results.", ""]
    else:
        lines += ["| # | Result | Score | Lists | Ranks |", "|---|---|---|---|---|"]
        for r in report.results:
            lines.append(
                f"| {r.global_rank} | [{escape_markdown(r.title)}](<{r.url}>) | {r.score:.4f} "
                f"| {r.appearances}/{report.lists_ok} | {escape_markdown(format_ranks(r, report))} |"
            )
        lines += ["", "## Details", ""]
        for r in report.results:
            lines += _detail_lines(r)

    if report.answers:
        lines += ["## AI answers", ""]
        for answer in report.answers:
            lines += _answer_lines(answer, report.query_label(answer.query))

    if report.failures:
        lines += ["## Failures", "", *failure_lines(report), ""]
    return "\n".join(lines)


def render_json(report: SearchReport) -> str:
    """Render a report as JSON, every field included, ending with a newline.

    Args:
        report: The search report.

    Returns:
        The JSON text.
    """
    return report.to_json() + "\n"


def render_bibtex(report: SearchReport) -> str:
    """Render the report's BibTeX entries as a ``.bib`` file, in ranking order.

    Args:
        report: A report searched with BibTeX entries; results without an
            entry are skipped.

    Returns:
        The entries separated by blank lines, or ``""`` when there are none.
    """
    entries = [r.bibtex.text for r in report.results if r.bibtex]
    return "\n\n".join(entries) + "\n" if entries else ""


REPORT_FORMATS: dict[str, Callable[[SearchReport], str]] = {
    "markdown": render_markdown, "json": render_json, "bibtex": render_bibtex,
}
"""Every report format and its renderer, the keys being :data:`ReportFormat`."""


def bibtex_for_format(output_format: str, bibtex: str) -> str:
    """Return the BibTeX mode a report needs: the ``bibtex`` format needs entries, at least.

    Args:
        output_format: A :data:`ReportFormat`.
        bibtex: The BibTeX mode asked for: ``off``, ``entries`` or ``abstracts``.

    Returns:
        ``entries`` for the ``bibtex`` format asked with ``off``, else ``bibtex``.
    """
    return "entries" if output_format == "bibtex" and bibtex == "off" else bibtex


def render_report(report: SearchReport, output_format: str) -> str:
    """Render a report in one of :data:`REPORT_FORMATS`.

    Args:
        report: The search report.
        output_format: ``markdown``, ``json`` or ``bibtex``.

    Returns:
        The rendered text.

    Raises:
        ValueError: On an unknown format.
    """
    return _renderer(REPORT_FORMATS, output_format)(report)


def _renderer(table: dict[str, Callable], output_format: str) -> Callable:
    try:
        return table[output_format]
    except KeyError:
        raise ValueError(f"output_format must be one of {', '.join(table)}, got {output_format!r}") from None


def listed_groups(infos: list[SourceInfo]) -> dict[str, list[str]]:
    """Return the groups of the listed sources, holding only those sources.

    Each source lists its groups in registry order, kinds before ``all``, so
    a group sorts by the latest position it takes in any source's list, then
    by first appearance: kinds in registry order, then ``all``.

    Args:
        infos: Source descriptions.

    Returns:
        Group names and their listed members.
    """
    position: dict[str, int] = {}
    members: dict[str, list[str]] = {}
    for info in infos:
        for index, group in enumerate(info.groups):
            position[group] = max(position.get(group, index), index)
            members.setdefault(group, []).append(info.name)
    order = sorted(members, key=lambda group: position[group])
    return {group: members[group] for group in order}


def render_sources(infos: list[SourceInfo]) -> str:
    """Render the source list as Markdown: a table of sources, then the groups.

    Args:
        infos: Source descriptions.

    Returns:
        Markdown text.
    """
    lines = ["| Source | Kind | Results from | Usable | Note |", "|---|---|---|---|---|"]
    for info in infos:
        lines.append(f"| `{info.name}` | {info.kind} | {info.upstream} | "
                     f"{'yes' if info.usable else 'no'} | {escape_markdown(info.note)} |")
    lines += ["", "Groups:"]
    lines += [f"- `{name}`: {', '.join(names)}" for name, names in listed_groups(infos).items()]
    return "\n".join(lines) + "\n"


def render_sources_json(infos: list[SourceInfo], indent: int = 2) -> str:
    """Serialise the source list to JSON: ``{"sources": [...], "groups": {...}}``, ending with a newline.

    Args:
        infos: Source descriptions, one object each with every ``SourceInfo`` field.
        indent: Indentation width.

    Returns:
        The JSON text.
    """
    data = {"sources": [asdict(info) for info in infos], "groups": listed_groups(infos)}
    return json.dumps(data, indent=indent, ensure_ascii=False) + "\n"


SOURCE_FORMATS: dict[str, Callable[[list[SourceInfo]], str]] = {
    "markdown": render_sources, "json": render_sources_json,
}
"""Every source-list format and its renderer, the keys being :data:`SourceFormat`."""


def render_source_list(infos: list[SourceInfo], output_format: str) -> str:
    """Render a source list in one of :data:`SOURCE_FORMATS`.

    Args:
        infos: Source descriptions.
        output_format: ``markdown`` or ``json``.

    Returns:
        The rendered text.

    Raises:
        ValueError: On an unknown format.
    """
    return _renderer(SOURCE_FORMATS, output_format)(infos)
