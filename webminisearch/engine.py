"""Search orchestration: run every (query, source) pair, then fuse the lists."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from webminisearch.ai_client import apply_to_client
from webminisearch.bibtex import attach_bibtex
from webminisearch.config import SearchConfig
from webminisearch.fusion import ResultList, fuse
from webminisearch.logger import log_action, log_success, log_warning
from webminisearch.models import SearchReport, SourceFailure
from webminisearch.sources import Source, SourceError, resolve_sources


class SearchError(RuntimeError):
    """Every (query, source) request failed, so there is nothing to rank."""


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


def _run(source: Source, query: str, max_results: int, config: SearchConfig) -> ResultList:
    with source.throttle:
        raw, answer = source.search_with_answer(query, max_results, config)
    kept = raw if source.keeps_all_results else raw[:max_results]
    hits = [
        replace(hit, source=source.name, query=query, rank=position)
        for position, hit in enumerate(kept, start=1)
    ]
    return ResultList(query=query, source=source.name, hits=hits, answer=answer)


def _describe(exc: Exception) -> str:
    return str(exc) if isinstance(exc, SourceError) else f"{type(exc).__name__}: {exc}"


def search(
    queries: str | list[str],
    sources: list[str] | None = None,
    max_results: int | None = None,
    config: SearchConfig | None = None,
    bibtex: bool = False,
    bibtex_abstracts: bool = False,
) -> SearchReport:
    """Search every source with every query and fuse the results.

    A source that fails for a query is reported in ``SearchReport.failures``
    and the remaining lists are still fused.

    Args:
        queries: One query or several.
        sources: Source or group names; ``None`` uses ``config.default_sources``.
        max_results: Results per (query, source) list; ``None`` uses ``config.max_results``.
        config: Settings; ``None`` loads ``config.json`` and the API keys.
        bibtex: Also build a BibTeX entry for every result (see
            :mod:`webminisearch.bibtex`); it costs a DOI lookup per scholarly result.
        bibtex_abstracts: Also put the abstract in each entry, or the snippet as
            ``annote`` when there is none; implies ``bibtex``.

    Returns:
        The fused report.

    Raises:
        ValueError: On empty queries, an unknown source or invalid settings.
        SearchError: When every request failed.
    """
    config = config or SearchConfig.load()
    if max_results is not None:
        config = replace(config, max_results=max_results)
    config.validate()
    query_list = normalize_queries(queries)
    selected = resolve_sources(sources or config.default_sources)

    for source in selected:
        if source.key_field and not getattr(config, source.key_field):
            if source.key_required:
                log_warning(f"{source.name}: no API key found, its requests will fail")
            else:
                log_warning(f"{source.name}: no API key set, using the public rate limit")
    if any(source.kind == "ai" for source in selected):
        apply_to_client(config)

    jobs = [(query, source) for query in query_list for source in selected]
    log_action(f"Searching {len(query_list)} quer{'y' if len(query_list) == 1 else 'ies'} "
               f"on {len(selected)} source{'s' if len(selected) != 1 else ''}")
    lists: list[ResultList] = []
    failures: list[SourceFailure] = []
    with ThreadPoolExecutor(max_workers=min(config.max_workers, len(jobs))) as pool:
        futures = [pool.submit(_run, source, query, config.max_results, config) for query, source in jobs]
        for (query, source), future in zip(jobs, futures):
            try:
                lists.append(future.result())
            except Exception as exc:
                failure = SourceFailure(source=source.name, query=query, error=_describe(exc))
                log_warning(f"{failure.source} failed for '{query}': {failure.error}")
                failures.append(failure)

    if not lists:
        details = "; ".join(f"{f.source}: {f.error}" for f in failures)
        raise SearchError(f"Every source failed. {details}")

    source_names = [s.name for s in selected]
    weights = {s.name: config.source_weights.get(s.name, s.default_weight) for s in selected}
    results = fuse(lists, query_list, source_names, config.rrf_k, weights)
    log_success(f"{len(results)} results from {len(lists)}/{len(jobs)} lists")
    if (bibtex or bibtex_abstracts) and results:
        log_action(f"Building BibTeX entries for {len(results)} result{'s' if len(results) != 1 else ''}")
        attach_bibtex(results, config, abstracts=bibtex_abstracts)
    return SearchReport(
        queries=query_list,
        sources=source_names,
        results=results,
        failures=failures,
        lists_total=len(jobs),
        lists_ok=len(lists),
        rrf_k=config.rrf_k,
        max_results=config.max_results,
        answers=[result_list.answer for result_list in lists if result_list.answer is not None],
    )
