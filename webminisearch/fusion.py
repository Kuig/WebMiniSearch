"""Reciprocal Rank Fusion over (query, source) result lists.

Each list contributes ``weight / (k + rank)`` to every document it contains,
where ``rank`` is the document's 1-based position in that list. Summed over
all lists this rewards documents that many lists agree on: with ``k = 60`` a
document placed second by three engines outscores one placed first by a
single engine. A larger ``k`` strengthens that effect, a smaller one gives
top positions more weight.
"""
from __future__ import annotations

import urllib.parse
from dataclasses import dataclass, field

from webminisearch.identity import hit_identifiers
from webminisearch.models import AiAnswer, QueryRanking, RankedResult, SearchHit

_KEY_PRIORITY = ("doi:", "arxiv:", "url:")


@dataclass
class ResultList:
    """The ranked hits one source returned for one query.

    Attributes:
        query: The query.
        source: The source name.
        hits: Hits in source order, ranks starting at 1.
        answer: The written answer, for AI sources.
    """

    query: str
    source: str
    hits: list[SearchHit] = field(default_factory=list)
    answer: AiAnswer | None = None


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


def _canonical_key(occurrences: list[tuple[int, SearchHit]]) -> str:
    ids = {i for index, hit in occurrences for i in _identifiers(hit, index)}
    for prefix in _KEY_PRIORITY:
        matching = sorted(i for i in ids if i.startswith(prefix))
        if matching:
            return matching[0]
    return min(ids)


def _domain(url: str) -> str:
    host = urllib.parse.urlsplit(url).hostname or ""
    return host.removeprefix("www.") or url


def _first(values: list) -> object:
    return next((v for v in values if v), None)


def _merge(
    key: str,
    occurrences: list[tuple[int, SearchHit]],
    lists: list[ResultList],
    queries: list[str],
    source_order: list[str],
    rrf_k: int,
    weights: dict[str, float],
) -> RankedResult:
    ordered = sorted(occurrences, key=lambda o: (o[1].rank, o[0]))
    hits = [hit for _, hit in ordered]
    best = hits[0]
    snippets = [h.snippet for h in hits if h.snippet]

    per_query: list[QueryRanking] = []
    total = 0.0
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
            per_query.append(QueryRanking(query=query, fused_rank=0, score=score, source_ranks=ordered_ranks))
            total += score

    present = {lists[index].source for index, _ in occurrences}
    citations = [h.citation_count for h in hits if h.citation_count is not None]
    return RankedResult(
        key=key,
        global_rank=0,
        score=total,
        title=_first([h.title for h in hits]) or _domain(best.url),
        url=best.url,
        snippet=best.snippet or (max(snippets, key=len) if snippets else ""),
        appearances=len(occurrences),
        sources=[s for s in source_order if s in present],
        per_query=per_query,
        urls=list(dict.fromkeys(h.url for h in hits if h.url)),
        doi=_first([h.doi for h in hits]),
        arxiv_id=_first([h.arxiv_id for h in hits]),
        authors=_first([h.authors for h in hits]) or [],
        year=_first([h.year for h in hits]),
        venue=_first([h.venue for h in hits]),
        citation_count=max(citations) if citations else None,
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
        _merge(key, occurrences, lists, queries, sources, rrf_k, weights)
        for key, occurrences in (
            (_canonical_key(occ), occ) for occ in _group_hits(lists).values()
        )
    ]
    results.sort(key=_sort_key)
    for position, result in enumerate(results, start=1):
        result.global_rank = position

    for query in queries:
        placed = [(r, q) for r in results for q in r.per_query if q.query == query]
        placed.sort(key=lambda pair: (
            -pair[1].score, -len(pair[1].source_ranks), min(pair[1].source_ranks.values()), pair[0].key,
        ))
        for position, (_, ranking) in enumerate(placed, start=1):
            ranking.fused_rank = position
    return results
