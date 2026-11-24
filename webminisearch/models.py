"""Data models: raw hits, fused results, and the search report."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

PUBLICATION_TYPES = (
    "article", "conference-paper", "book", "chapter", "report", "thesis", "preprint", "dataset", "standard",
)
"""The publication types a hit can carry; each source maps its own vocabulary onto these."""


@dataclass
class SearchHit:
    """One result as returned by one source for one query.

    Attributes:
        title: Result title.
        url: Result URL.
        snippet: Short description or abstract excerpt.
        abstract: The whole abstract, only from sources that report a real one.
        doi: DOI, lowercase, when the source reports one.
        arxiv_id: arXiv identifier without version, when known.
        authors: Author names, for scholarly sources.
        year: Publication year, for scholarly sources.
        venue: Journal, conference or archive name.
        citation_count: Citations as counted by the source, when it reports them.
        pdf_url: A PDF the source reports as free to read; paywalled links are left out.
        open_access: Whether the source reports the work as free to read; ``None`` when it does not say.
        license: The licence, normalised by :func:`webminisearch.text.normalize_license`
            (``cc-by``, ``cc-by-nc-nd``, ``publisher-specific-oa``).
        publication_type: One of :data:`PUBLICATION_TYPES`, or ``None`` when the
            source's type has no match there.
        volume: Journal or series volume.
        issue: Journal issue.
        pages: Page range such as ``45-67``, or an article number.
        publisher: Publisher name.
        source: Name of the source that returned the hit.
        query: The query that produced the hit.
        rank: 1-based position in the source's list for that query.
    """

    title: str
    url: str
    snippet: str = ""
    abstract: str = ""
    doi: str | None = None
    arxiv_id: str | None = None
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    venue: str | None = None
    citation_count: int | None = None
    pdf_url: str | None = None
    open_access: bool | None = None
    license: str | None = None
    publication_type: str | None = None
    volume: str | None = None
    issue: str | None = None
    pages: str | None = None
    publisher: str | None = None
    source: str = ""
    query: str = ""
    rank: int = 0


@dataclass
class AiAnswer:
    """The answer an AI source wrote for a query, grounded on its searches.

    Attributes:
        query: The query.
        source: The AI source name.
        text: The answer.
        search_queries: The searches the model ran.
        search_suggestions: HTML the search provider requires to be shown next
            to the answer (Google's search suggestions), when it sent any.
    """

    query: str
    source: str
    text: str
    search_queries: list[str] = field(default_factory=list)
    search_suggestions: str | None = None


@dataclass
class ResultList:
    """The ranked hits one source returned for one query.

    Attributes:
        query: The query.
        source: The source name.
        hits: Hits in source order, ranks starting at 1.
        answer: The written answer, for AI sources.
        kind: The source's kind, such as ``academic``.
    """

    query: str
    source: str
    hits: list[SearchHit] = field(default_factory=list)
    answer: AiAnswer | None = None
    kind: str = ""


@dataclass
class QueryRanking:
    """How one fused result placed for one query.

    Attributes:
        query: The query.
        fused_rank: 1-based rank after fusing that query's lists.
        score: Fusion score over that query's lists.
        source_ranks: Rank in each source's list where the result appeared.
    """

    query: str
    fused_rank: int
    score: float
    source_ranks: dict[str, int] = field(default_factory=dict)


@dataclass
class BibEntry:
    """A BibTeX entry for a result.

    Attributes:
        key: Citation key, unique within the report.
        entry_type: BibTeX type, such as ``article`` or ``misc``.
        text: The entry, ready to paste into a ``.bib`` file.
        origin: Where its fields come from: ``doi`` (the DOI's registration
            agency), ``metadata`` (the search sources) or ``web`` (title,
            URL and site only).
        note: Why a richer origin was not used, such as a failed DOI lookup.
    """

    key: str
    entry_type: str
    text: str
    origin: str
    note: str | None = None


@dataclass
class RankedResult:
    """A document after deduplication and rank fusion.

    Attributes:
        key: Stable identity: ``doi:...``, ``arxiv:...`` or ``url:...``.
        global_rank: 1-based rank over every list of every query.
        score: Fusion score over every list.
        title: The first non-empty title in rank order, else the URL's domain.
        url: URL from the best-ranked occurrence.
        snippet: Snippet from the best-ranked occurrence, or the longest available.
        appearances: Number of (query, source) lists the result appears in.
        sources: Sources that returned it, in the order the search named them.
        per_query: Placement for each query where it appeared.
        kinds: Kinds of those sources, such as ``academic``, in the same order.
        urls: Every distinct URL the occurrences pointed at.
        doi: DOI, when any occurrence carried one; a published DOI is
            preferred to arXiv's DataCite DOI (``10.48550/arxiv.*``).
        arxiv_id: arXiv identifier, when any occurrence carried one or an
            arXiv DOI.
        authors: Authors, from the first occurrence that listed them.
        year: Publication year, from the first occurrence that had it.
        venue: Venue, from the first occurrence that had it.
        citation_count: Highest citation count any source reported; not used for ranking.
        pdf_url: The first free PDF in rank order, else arXiv's PDF when the
            result has an arXiv id.
        open_access: ``True`` when a source reports it free to read or a free
            PDF is known, ``False`` when only ``False`` was reported, else ``None``.
        license: Licence, from the first occurrence that had one.
        publication_type: Type, from the first occurrence that had one; a
            published type is preferred to ``preprint``.
        volume: Volume, from the first occurrence that had it.
        issue: Issue, from the first occurrence that had it.
        pages: Pages, from the first occurrence that had them.
        publisher: Publisher, from the first occurrence that had it.
        abstract: The longest whole abstract any source reported, or ``""``.
        bibtex: BibTeX entry, only when the search asked for one.
    """

    key: str
    global_rank: int
    score: float
    title: str
    url: str
    snippet: str
    appearances: int
    sources: list[str]
    per_query: list[QueryRanking]
    kinds: list[str] = field(default_factory=list)
    urls: list[str] = field(default_factory=list)
    doi: str | None = None
    arxiv_id: str | None = None
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    venue: str | None = None
    citation_count: int | None = None
    pdf_url: str | None = None
    open_access: bool | None = None
    license: str | None = None
    publication_type: str | None = None
    volume: str | None = None
    issue: str | None = None
    pages: str | None = None
    publisher: str | None = None
    abstract: str = ""
    bibtex: BibEntry | None = None

    def ranking_for(self, query: str) -> QueryRanking | None:
        """Return the result's placement for a query, or ``None`` when it did not appear there.

        Args:
            query: One of the report's queries.

        Returns:
            The matching :class:`QueryRanking`, or ``None``.
        """
        return next((ranking for ranking in self.per_query if ranking.query == query), None)


@dataclass
class SourceFailure:
    """A (query, source) request that produced no list.

    Attributes:
        source: The source name.
        query: The query.
        error: Human-readable reason.
    """

    source: str
    query: str
    error: str


@dataclass
class SourceInfo:
    """Description of a search source.

    Attributes:
        name: Source name, as passed to a search.
        kind: ``web``, ``reference``, ``academic``, ``technical``, ``standards``
            or ``ai``.
        description: What the source searches.
        upstream: Where the results really come from, for web engines that
            resell another index (for example DuckDuckGo serves Bing results).
        note: The state of its API key, for people; ``""`` when it takes no key.
        usable: Whether a search can use it now: its API key is set when it
            needs one. A group skips the sources that are not usable.
        key_required: Whether it cannot work without an API key.
        key_set: Whether its API key is set, as the client that sends it
            finds it; ``None`` when it takes no key.
        billed: Whether every query is a paid call.
        default_weight: Its own fusion weight.
        weight: The fusion weight a search uses: ``source_weights`` or the default.
        in_default: Whether it is searched when no sources are given.
        groups: The groups that contain it.
    """

    name: str
    kind: str
    description: str
    upstream: str
    note: str = ""
    usable: bool = False
    key_required: bool = False
    key_set: bool | None = None
    billed: bool = False
    default_weight: float = 1.0
    weight: float = 1.0
    in_default: bool = False
    groups: list[str] = field(default_factory=list)


@dataclass
class SearchReport:
    """Outcome of a search.

    Attributes:
        queries: The queries, deduplicated, in order.
        sources: The sources searched, in order.
        results: Fused results, best first.
        failures: Requests that failed; the other lists are still fused.
        lists_total: Number of (query, source) requests.
        lists_ok: Number of requests that returned a list (possibly empty).
        rrf_k: Fusion constant used.
        max_results: Results requested per list.
        answers: Answers written by AI sources, one per (query, AI source).
    """

    queries: list[str]
    sources: list[str]
    results: list[RankedResult]
    failures: list[SourceFailure]
    lists_total: int
    lists_ok: int
    rrf_k: int
    max_results: int
    answers: list[AiAnswer] = field(default_factory=list)

    def query_label(self, query: str) -> str:
        """Return the short label of a query, ``q1`` for the first one.

        Args:
            query: One of the report's queries.

        Returns:
            The label, or ``""`` for a query the report does not hold.
        """
        return f"q{self.queries.index(query) + 1}" if query in self.queries else ""

    def to_dict(self) -> dict:
        """Return the report as plain JSON-serialisable data."""
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        """Serialise the report to JSON.

        Args:
            indent: Indentation width.

        Returns:
            The report as a JSON string.
        """
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)
