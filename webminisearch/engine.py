"""Search orchestration: run every (query, source) pair, then fuse the lists."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from webminisearch import logger
from webminisearch.bibtex import BibtexMode, attach_bibtex, check_mode
from webminisearch.config import SearchConfig
from webminisearch.fusion import fuse
from webminisearch.logger import log_action, log_success, log_warning
from webminisearch.models import RankedResult, ResultList, SearchReport, SourceFailure
from webminisearch.sources import Source, SourceError, resolve_sources
from webminisearch.sources.base import KEY_NOTES

_Outcome = ResultList | SourceFailure


class SearchError(RuntimeError):
    """Every (query, source) request failed, so there is nothing to rank."""


def describe_error(exc: BaseException) -> str:
    """Describe an error for people: a source's own message as it is, anything else with its type.

    Every interface reports errors through this, so the same failure reads
    the same in the report, the CLI, the MCP tools and the GUI.

    Args:
        exc: The error.

    Returns:
        ``message`` for a :class:`SourceError` or :class:`SearchError`,
        ``Type: message`` otherwise.
    """
    return str(exc) if isinstance(exc, (SourceError, SearchError)) else f"{type(exc).__name__}: {exc}"


def normalize_queries(queries: str | list[str]) -> list[str]:
    """Strip, drop empty and deduplicate queries, keeping their order.

    Args:
        queries: One query or several.

    Returns:
        The usable queries.

    Raises:
        ValueError: When no query is left.
    """
    items = [queries] if isinstance(queries, str) else list(queries)
    cleaned = list(dict.fromkeys(q.strip() for q in items if q and q.strip()))
    if not cleaned:
        raise ValueError("At least one non-empty query is required")
    return cleaned


def _warn_missing_keys(selected: list[Source], config: SearchConfig) -> None:
    for source in selected:
        state = source.key_state(config)
        if state == "optional_missing":
            log_warning(f"{source.name}: {KEY_NOTES[state]}")


def _plan(selected: list[Source], queries: list[str], config: SearchConfig) -> list[tuple[Source, list[str]]]:
    """Split the work into jobs: one per throttled source, one per (query, source) for the others.

    A throttled source runs one request at a time anyway, so giving it a
    single job keeps the other workers free for the sources that need no
    spacing, instead of waiting on its throttle.
    """
    jobs: list[tuple[Source, list[str]]] = []
    for source in selected:
        if source.interval(config) > 0:
            jobs.append((source, queries))
        else:
            jobs.extend((source, [query]) for query in queries)
    return jobs


def _run_job(source: Source, queries: list[str], config: SearchConfig
             ) -> tuple[dict[str, _Outcome], list[tuple[str, str]]]:
    """Run a source for some queries; a failure is kept per query, logs are held for the main thread."""
    outcomes: dict[str, _Outcome] = {}
    with logger.collect() as records:
        for query in queries:
            try:
                outcomes[query] = source.run(query, config.max_results, config)
            except Exception as exc:
                outcomes[query] = SourceFailure(source=source.name, query=query, error=describe_error(exc))
    return outcomes, records


def _run_jobs(selected: list[Source], queries: list[str], config: SearchConfig
              ) -> tuple[list[ResultList], list[SourceFailure]]:
    """Run every (query, source) pair; return the lists and the failures, query by query, in source order."""
    jobs = _plan(selected, queries, config)
    outcomes: dict[tuple[str, str], _Outcome] = {}
    with ThreadPoolExecutor(max_workers=min(config.max_workers, len(jobs))) as pool:
        futures = [pool.submit(_run_job, source, job_queries, config) for source, job_queries in jobs]
        for (source, _), future in zip(jobs, futures):
            done, records = future.result()
            logger.replay(records)
            for query, outcome in done.items():
                if isinstance(outcome, SourceFailure):
                    log_warning(f"{outcome.source} failed for '{query}': {outcome.error}")
                outcomes[(query, source.name)] = outcome
    ordered = [outcomes[(query, source.name)] for query in queries for source in selected]
    return ([o for o in ordered if isinstance(o, ResultList)],
            [o for o in ordered if isinstance(o, SourceFailure)])


def _fuse(lists: list[ResultList], queries: list[str], selected: list[Source],
          config: SearchConfig) -> list[RankedResult]:
    weights = {source.name: source.weight(config) for source in selected}
    return fuse(lists, queries, [source.name for source in selected], config.rrf_k, weights)


def search(
    queries: str | list[str],
    sources: str | list[str] | None = None,
    max_results: int | None = None,
    config: SearchConfig | None = None,
    bibtex: BibtexMode = "off",
) -> SearchReport:
    """Search every source with every query and fuse the results.

    A source that fails for a query is reported in ``SearchReport.failures``
    and the remaining lists are still fused.

    Args:
        queries: One query or several.
        sources: One source or group name, or several; ``None`` uses
            ``config.default_sources``. A group skips the sources whose
            required API key is missing.
        max_results: Results per (query, source) list; ``None`` uses ``config.max_results``.
        config: Settings; ``None`` loads ``config.json`` and the API keys.
        bibtex: ``off``; ``entries`` to build a BibTeX entry for every result
            (see :mod:`webminisearch.bibtex`), at the cost of a DOI lookup per
            scholarly result; ``abstracts`` to put the abstract in each entry
            too, or the snippet as ``annote`` when there is none.

    Returns:
        The fused report.

    Raises:
        ValueError: On empty queries, an unknown or unusable source, an
            unknown BibTeX mode or invalid settings.
        SearchError: When every request failed.
    """
    config = config or SearchConfig.load()
    if max_results is not None:
        config = replace(config, max_results=max_results)
    config.validate()
    check_mode(bibtex)
    query_list = normalize_queries(queries)
    selected = resolve_sources(sources or config.default_sources, config)
    _warn_missing_keys(selected, config)

    total = len(query_list) * len(selected)
    log_action(f"Searching {len(query_list)} quer{'y' if len(query_list) == 1 else 'ies'} "
               f"on {len(selected)} source{'s' if len(selected) != 1 else ''}")
    lists, failures = _run_jobs(selected, query_list, config)
    if not lists:
        details = "; ".join(f"{f.source}: {f.error}" for f in failures)
        raise SearchError(f"Every source failed. {details}")

    results = _fuse(lists, query_list, selected, config)
    log_success(f"{len(results)} results from {len(lists)}/{total} lists")
    if bibtex != "off" and results:
        log_action(f"Building BibTeX entries for {len(results)} result{'s' if len(results) != 1 else ''}")
        attach_bibtex(results, config, bibtex)
    return SearchReport(
        queries=query_list,
        sources=[source.name for source in selected],
        results=results,
        failures=failures,
        lists_total=total,
        lists_ok=len(lists),
        rrf_k=config.rrf_k,
        max_results=config.max_results,
        answers=[result_list.answer for result_list in lists if result_list.answer is not None],
    )
