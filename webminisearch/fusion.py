"""Reciprocal Rank Fusion over (query, source) result lists.

Each list contributes ``weight / (k + rank)`` to every document it contains,
where ``rank`` is the document's 1-based position in that list. Summed over
all lists this rewards documents that many lists agree on: with ``k = 60`` a
document placed second by three engines outscores one placed first by a
single engine. A larger ``k`` strengthens that effect, a smaller one gives
top positions more weight.
"""
from __future__ import annotations

from webminisearch.identity import arxiv_id_from_doi, arxiv_pdf_url, hit_identifiers, host
from webminisearch.models import QueryRanking, RankedResult, ResultList, SearchHit

_KEY_PRIORITY = ("doi:", "arxiv:", "url:")


class _UnionFind:
    def __init__(self) -> None:
        self._parent: dict[str, str] = {}

    def find(self, item: str) -> str:
        self._parent.setdefault(item, item)
        root = item
        while self._parent[root] != root:
            root = self._parent[root]
        while self._parent[item] != root:
            self._parent[item], item = root, self._parent[item]
        return root

    def union(self, a: str, b: str) -> None:
        root_a, root_b = self.find(a), self.find(b)
        if root_a != root_b:
            self._parent[root_b] = root_a


def _identifiers(hit: SearchHit, list_index: int) -> list[str]:
    return hit_identifiers(hit) or [f"hit:{list_index}:{hit.rank}"]


def _group_hits(lists: list[ResultList]) -> dict[str, list[tuple[int, SearchHit]]]:
    """Group hits into documents; a document keeps only its best rank per list."""
    union_find = _UnionFind()
    for index, result_list in enumerate(lists):
        for hit in result_list.hits:
            ids = _identifiers(hit, index)
            for other in ids[1:]:
                union_find.union(ids[0], other)

    groups: dict[str, list[tuple[int, SearchHit]]] = {}
    seen: set[tuple[str, int]] = set()
    for index, result_list in enumerate(lists):
        for hit in sorted(result_list.hits, key=lambda h: h.rank):
            root = union_find.find(_identifiers(hit, index)[0])
            if (root, index) in seen:
                continue
            seen.add((root, index))
            groups.setdefault(root, []).append((index, hit))
    return groups


def _is_arxiv_doi(identifier: str) -> bool:
    return arxiv_id_from_doi(identifier.removeprefix("doi:")) is not None


def _canonical_key(occurrences: list[tuple[int, SearchHit]]) -> str:
    """Pick the strongest identifier; among DOIs a published one beats arXiv's DataCite DOI."""
    ids = {i for index, hit in occurrences for i in _identifiers(hit, index)}
    for prefix in _KEY_PRIORITY:
        matching = sorted((i for i in ids if i.startswith(prefix)), key=lambda i: (_is_arxiv_doi(i), i))
        if matching:
            return matching[0]
    return min(ids)


def _first(values: list) -> object:
    return next((v for v in values if v), None)


def _query_rankings(
    occurrences: list[tuple[int, SearchHit]],
    lists: list[ResultList],
    queries: list[str],
    source_order: list[str],
    rrf_k: int,
    weights: dict[str, float],
) -> list[QueryRanking]:
    """Score a document for each query it appears in; ``fused_rank`` is filled in later."""
    rankings: list[QueryRanking] = []
    for query in queries:
        source_ranks: dict[str, int] = {}
        score = 0.0
        for index, hit in occurrences:
            if lists[index].query != query:
                continue
            source = lists[index].source
            source_ranks[source] = hit.rank
            score += weights.get(source, 1.0) / (rrf_k + hit.rank)
        if source_ranks:
            ordered_ranks = {s: source_ranks[s] for s in source_order if s in source_ranks}
            rankings.append(QueryRanking(query=query, fused_rank=0, score=score, source_ranks=ordered_ranks))
    return rankings


def _preferred_doi(hits: list[SearchHit]) -> str | None:
    """Return the first DOI in rank order, a published one before arXiv's DataCite DOI."""
    dois = [h.doi for h in hits if h.doi]
    return next((d for d in dois if arxiv_id_from_doi(d) is None), dois[0] if dois else None)


def _preferred_type(hits: list[SearchHit]) -> str | None:
    """Return the first publication type in rank order, a published one before ``preprint``."""
    types = [h.publication_type for h in hits if h.publication_type]
    return next((t for t in types if t != "preprint"), types[0] if types else None)


def _open_access(hits: list[SearchHit], pdf_url: str | None) -> bool | None:
    """Free to read when any source says so or a free PDF is known; closed only when every report says so."""
    reports = {h.open_access for h in hits if h.open_access is not None}
    if pdf_url or True in reports:
        return True
    return False if reports else None


def _merge(
    key: str,
    occurrences: list[tuple[int, SearchHit]],
    lists: list[ResultList],
    source_order: list[str],
    per_query: list[QueryRanking],
) -> RankedResult:
    """Build the fused result: metadata from the occurrences, best-ranked first."""
    hits = [hit for _, hit in sorted(occurrences, key=lambda o: (o[1].rank, o[0]))]
    best = hits[0]
    snippets = [h.snippet for h in hits if h.snippet]
    kind_of = {lists[index].source: lists[index].kind for index, _ in occurrences}
    sources = [s for s in source_order if s in kind_of]
    citations = [h.citation_count for h in hits if h.citation_count is not None]
    arxiv_id = _first([h.arxiv_id for h in hits]) or _first([arxiv_id_from_doi(h.doi) for h in hits])
    pdf_url = _first([h.pdf_url for h in hits]) or arxiv_pdf_url(arxiv_id)
    return RankedResult(
        key=key,
        global_rank=0,
        score=sum(ranking.score for ranking in per_query),
        title=_first([h.title for h in hits]) or host(best.url) or best.url,
        url=best.url,
        snippet=best.snippet or (max(snippets, key=len) if snippets else ""),
        appearances=len(occurrences),
        sources=sources,
        per_query=per_query,
        kinds=list(dict.fromkeys(kind_of[s] for s in sources if kind_of[s])),
        urls=list(dict.fromkeys(h.url for h in hits if h.url)),
        doi=_preferred_doi(hits),
        arxiv_id=arxiv_id,
        authors=_first([h.authors for h in hits]) or [],
        year=_first([h.year for h in hits]),
        venue=_first([h.venue for h in hits]),
        citation_count=max(citations) if citations else None,
        pdf_url=pdf_url,
        open_access=_open_access(hits, pdf_url),
        license=_first([h.license for h in hits]),
        publication_type=_preferred_type(hits),
        volume=_first([h.volume for h in hits]),
        issue=_first([h.issue for h in hits]),
        pages=_first([h.pages for h in hits]),
        publisher=_first([h.publisher for h in hits]),
        abstract=max((h.abstract for h in hits), key=len, default=""),
    )


def _sort_key(result: RankedResult) -> tuple:
    best_rank = min(r for q in result.per_query for r in q.source_ranks.values())
    return (-result.score, -result.appearances, best_rank, result.key)


def fuse(
    lists: list[ResultList],
    queries: list[str],
    sources: list[str],
    rrf_k: int = 60,
    weights: dict[str, float] | None = None,
) -> list[RankedResult]:
    """Merge result lists into one ranking with Reciprocal Rank Fusion.

    Ties on score are broken by the number of lists a result appears in,
    then by its best single rank.

    Args:
        lists: The (query, source) lists to fuse.
        queries: Queries in display order.
        sources: Sources in display order.
        rrf_k: Fusion constant ``k``.
        weights: Per-source weight; a missing source weighs 1.0.

    Returns:
        Fused results, best first, with global and per-query ranks filled in.
    """
    weights = weights or {}
    results = [
        _merge(_canonical_key(occurrences), occurrences, lists, sources,
               _query_rankings(occurrences, lists, queries, sources, rrf_k, weights))
        for occurrences in _group_hits(lists).values()
    ]
    results.sort(key=_sort_key)
    for position, result in enumerate(results, start=1):
        result.global_rank = position

    for query in queries:
        placed = [(r, ranking) for r in results if (ranking := r.ranking_for(query)) is not None]
        placed.sort(key=lambda pair: (
            -pair[1].score, -len(pair[1].source_ranks), min(pair[1].source_ranks.values()), pair[0].key,
        ))
        for position, (_, ranking) in enumerate(placed, start=1):
            ranking.fused_rank = position
    return results
