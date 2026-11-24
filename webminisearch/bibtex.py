"""BibTeX entries for fused results, built from the richest metadata available.

Each result goes down a chain and stops at the first step that works:

1. ``doi``: the DOI's registration agency (Crossref, DataCite, mEDRA...)
   through content negotiation on doi.org, as CSL-JSON. The DOI comes from
   the result, from a publisher URL, or from its arXiv id (arXiv registers a
   DataCite DOI for every paper).
2. ``metadata``: authors, year and venue as the scholarly sources reported them.
3. ``web``: title, site, year when known, URL and access date.

Every entry is rendered here from the same fields, so keys, escaping and
name formats are uniform whatever the origin. No page is ever downloaded:
doi.org is first asked with a HEAD request where it redirects, and only a
known metadata service is followed.
"""
from __future__ import annotations

import re
import threading
import unicodedata
import urllib.parse
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal, get_args

from webminisearch._net import HttpError, Throttle, get_json, head_location
from webminisearch.config import SearchConfig
from webminisearch.identity import (
    DOI_RESOLVER_HOSTS,
    arxiv_doi,
    arxiv_id_from_doi,
    doi_from_path,
    doi_from_url,
    host,
    normalize_arxiv_id,
    normalize_doi,
)
from webminisearch.logger import log_warning
from webminisearch.models import BibEntry, RankedResult
from webminisearch.text import STOP_WORDS, abstract_text, clean_text, csl_year_month

BibtexMode = Literal["off", "entries", "abstracts"]
"""Whether a search builds BibTeX entries: none, entries, or entries with abstracts."""

BIBTEX_MODES: tuple[str, ...] = get_args(BibtexMode)

CSL_JSON = "application/vnd.citationstyles.csl+json"

METADATA_HOSTS = frozenset({
    "api.crossref.org", "data.crossref.org", "data.crosscite.org", "data.datacite.org",
    "api.datacite.org", "data.medra.org", "data.jalc.or.jp",
})
"""Hosts doi.org redirects to when an agency answers content negotiation; any other host is a landing page."""

_DOI_THROTTLE = Throttle(0.2)
"""Crossref's public pool answers through doi.org with 5 requests a second, one at a time."""

_CACHE_SIZE = 512
_cache: OrderedDict[str, dict] = OrderedDict()
_cache_lock = threading.Lock()

_CSL_TYPES = {
    "article-journal": "article", "journal-article": "article",
    "paper-conference": "inproceedings", "proceedings-article": "inproceedings",
    "book": "book", "monograph": "book", "edited-book": "book", "reference-book": "book",
    "chapter": "incollection", "book-chapter": "incollection", "book-section": "incollection",
    "report": "techreport",
    "thesis": "phdthesis", "dissertation": "phdthesis",
}
"""CSL and Crossref work types and their BibTeX type; anything else is ``misc``."""

_EDITED_TYPES = frozenset({"book", "incollection", "inproceedings"})
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_FIELD_ORDER = (
    "author", "editor", "title", "journal", "booktitle", "howpublished", "institution", "school",
    "publisher", "address", "volume", "number", "pages", "year", "month", "isbn", "issn",
    "doi", "eprint", "archiveprefix", "url", "note", "abstract", "annote",
)
_FIELD_NAMES = {"archiveprefix": "archivePrefix"}
_VERBATIM_FIELDS = frozenset({"doi", "eprint", "url"})
_NAME_FIELDS = frozenset({"author", "editor"})

_SPECIAL_RE = re.compile(r"[\\&%$#_{}~^]")
_SPECIAL = {
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
    "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
}
_TITLE_TOKEN_RE = re.compile("(\\s+|[-/:‐-―])")
_AND_RE = re.compile(r"\sand\s", re.IGNORECASE)
_KEY_WORD_RE = re.compile(r"[a-z0-9]+")
_PAGE_RANGE_RE = re.compile("\\s*[-\u2010-\u2015]+\\s*")


class _NoMetadata(Exception):
    """The DOI exists, but its agency offers no metadata through content negotiation."""


@dataclass
class BibDraft:
    """The fields of an entry before it gets a key and is rendered.

    Attributes:
        entry_type: BibTeX type.
        fields: Raw field values by lowercase name. ``author`` and
            ``editor`` hold names in BibTeX form (``Family, Given``); a name
            in braces is an organisation, already escaped. Every other value
            is plain text, escaped when rendered.
        origin: Where the fields come from: ``doi``, ``metadata`` or ``web``.
        note: Why a richer origin was not used, or ``None``.
    """

    entry_type: str
    fields: dict[str, Any] = field(default_factory=dict)
    origin: str = ""
    note: str | None = None

    @classmethod
    def of(cls, entry_type: str, fields: dict[str, Any], origin: str) -> BibDraft:
        """Build a draft, leaving out the empty fields.

        Args:
            entry_type: BibTeX type.
            fields: Field values; empty strings and lists are dropped.
            origin: ``doi``, ``metadata`` or ``web``.

        Returns:
            The draft.
        """
        return cls(entry_type, {k: v for k, v in fields.items() if v}, origin)

    @property
    def names(self) -> list[str]:
        """Authors, or the editors when there are none."""
        return self.fields.get("author") or self.fields.get("editor") or []


# --- Names ---------------------------------------------------------------------------

def csl_name(person: dict) -> str:
    """Format a CSL name as BibTeX ``von Family, Jr, Given``.

    Args:
        person: A CSL name object.

    Returns:
        The name, or ``""`` when it has none. A literal (organisation) name
        is escaped and wrapped in braces, so BibTeX keeps it whole.
    """
    if person.get("literal"):
        return "{" + escape(str(person["literal"]).strip()) + "}"
    family = " ".join(p for p in (person.get("non-dropping-particle"), person.get("family")) if p).strip()
    given = " ".join(p for p in (person.get("given"), person.get("dropping-particle")) if p).strip()
    suffix = (person.get("suffix") or "").strip()
    if not family:
        return given
    parts = [family, suffix, given] if suffix else [family, given]
    return ", ".join(p for p in parts if p)


def _source_authors(result: RankedResult) -> list[str]:
    """Return the authors the sources reported, whitespace collapsed; ``Given Family`` is read correctly by BibTeX."""
    return [" ".join(name.split()) for name in result.authors if name.strip()]


def _family(name: str) -> str:
    """Return the last word of a BibTeX name's family part."""
    family = name.split(",")[0] if "," in name else name
    words = family.replace("{", "").replace("}", "").split()
    return words[-1] if words else ""


# --- Drafts ----------------------------------------------------------------------------

def _first_text(value: Any) -> str:
    if isinstance(value, list):
        value = next((v for v in value if isinstance(v, str) and v.strip()), "")
    return clean_text(value) if isinstance(value, str) else ""


def _scalar_text(value: Any) -> str:
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return _first_text(value)


def _eprint_fields(arxiv_id: str) -> dict[str, str]:
    return {"eprint": arxiv_id, "archiveprefix": "arXiv"}


def _arxiv_fields(arxiv_id: str) -> dict[str, str]:
    return {"howpublished": f"arXiv preprint arXiv:{arxiv_id}", **_eprint_fields(arxiv_id)}


def _misc_venue(csl: dict, container: str, publisher: str, title: str) -> dict[str, str]:
    # Crossref types some whole books "other", with their own title as container.
    howpublished = next((v for v in (container, publisher) if v and v.casefold() != title.casefold()), "")
    return {"howpublished": howpublished, "publisher": publisher if publisher != howpublished else ""}


_VenueBuilder = Callable[[dict, str, str, str], dict[str, str]]
_VENUE_FIELDS: dict[str, _VenueBuilder] = {
    "article": lambda csl, container, publisher, title: {"journal": container},
    "inproceedings": lambda csl, container, publisher, title: {"booktitle": container, "publisher": publisher},
    "incollection": lambda csl, container, publisher, title: {"booktitle": container, "publisher": publisher},
    "book": lambda csl, container, publisher, title: {"publisher": publisher,
                                                      "address": _first_text(csl.get("publisher-place"))},
    "techreport": lambda csl, container, publisher, title: {"institution": publisher or container},
    "phdthesis": lambda csl, container, publisher, title: {"school": publisher or container},
    "misc": _misc_venue,
}
"""Where each BibTeX type puts the container and the publisher of a CSL record."""


def _csl_people(csl: dict, entry_type: str) -> dict[str, list[str]]:
    """Return the author and editor fields; editors stand in for missing authors outside edited volumes."""
    authors = [n for n in (csl_name(p) for p in csl.get("author") or [] if isinstance(p, dict)) if n]
    editors = [n for n in (csl_name(p) for p in csl.get("editor") or [] if isinstance(p, dict)) if n]
    edited = entry_type in _EDITED_TYPES
    if authors:
        return {"author": authors, "editor": editors if edited else []}
    # An edited volume keeps its editors; elsewhere (an RFC's "Ed.") they are the authors.
    return {"editor" if edited else "author": editors}


def csl_to_entry(csl: dict) -> BibDraft:
    """Map a CSL-JSON record, as doi.org returns it, to BibTeX fields.

    Args:
        csl: The decoded CSL-JSON object.

    Returns:
        The draft entry, of origin ``doi``.
    """
    doi = normalize_doi(csl.get("DOI"))
    arxiv_id = arxiv_id_from_doi(doi)
    entry_type = "misc" if arxiv_id else _CSL_TYPES.get(str(csl.get("type") or "").lower(), "misc")
    title = _first_text(csl.get("title"))
    year, month = csl_year_month(csl)
    fields: dict[str, Any] = {"title": title, **_csl_people(csl, entry_type)}
    if arxiv_id:
        fields.update(_arxiv_fields(arxiv_id))
    else:
        venue = _VENUE_FIELDS[entry_type]
        fields.update(venue(csl, _first_text(csl.get("container-title")), _first_text(csl.get("publisher")), title))
    fields.update(
        volume=_scalar_text(csl.get("volume")),
        number=_scalar_text(csl.get("issue")),
        pages=_PAGE_RANGE_RE.sub("--", _scalar_text(csl.get("page"))),
        year=str(year) if year else "",
        month=_MONTHS[month - 1] if month else "",
        doi=doi or "",
        isbn=_first_text(csl.get("ISBN")) if entry_type in ("book", "incollection") else "",
        issn=_first_text(csl.get("ISSN")) if entry_type == "article" else "",
    )
    url = _first_text(csl.get("URL"))
    if url and not doi_from_url(url):
        fields["url"] = url
    if isinstance(csl.get("abstract"), str):
        fields["abstract"] = abstract_text(csl["abstract"])
    return BibDraft.of(entry_type, fields, "doi")


_PUBLICATION_TYPES = {
    "article": "article", "conference-paper": "inproceedings", "chapter": "incollection",
    "book": "book", "report": "techreport", "thesis": "phdthesis",
}
"""Our publication types (``models.PUBLICATION_TYPES``) and their BibTeX type; the others have none."""

_CONTAINED_TYPES = frozenset({"article", "inproceedings", "incollection"})
"""BibTeX types that name their journal or proceedings, so they need a venue."""

_ARXIV_VENUE_RE = re.compile(r"^arxiv(?:\.org)?$", re.IGNORECASE)


def _metadata_type(result: RankedResult, venue: str, arxiv_id: str | None) -> str | None:
    """Pick the BibTeX type of a metadata entry, or ``None`` for a ``misc``.

    The sources' publication type decides, when its BibTeX type has what it
    needs: an article, paper or chapter needs a venue. Without a type a
    venue still makes an ``article``, as for an arXiv paper with a journal
    reference; a preprint elsewhere (a preprint server named as venue) stays
    a ``misc``.
    """
    entry_type = _PUBLICATION_TYPES.get(result.publication_type or "")
    if entry_type in _CONTAINED_TYPES and not venue:
        entry_type = None
    if entry_type is None and venue and (result.publication_type != "preprint" or arxiv_id):
        entry_type = "article"
    return entry_type


def metadata_entry(result: RankedResult) -> BibDraft:
    """Build an entry from the metadata the scholarly sources reported.

    The type comes from the result's publication type (see
    :func:`_metadata_type`); arXiv as a venue does not count, so an arXiv
    preprint becomes a ``misc`` with its eprint. Venue and publisher go
    where the type wants them, as for a DOI record, followed by volume,
    number and pages.

    Args:
        result: A fused result.

    Returns:
        The draft entry, of origin ``metadata``.
    """
    arxiv_id = normalize_arxiv_id(result.arxiv_id) or arxiv_id_from_doi(result.doi)
    venue = (result.venue or "").strip()
    if _ARXIV_VENUE_RE.match(venue):
        venue = ""
    publisher = (result.publisher or "").strip()
    fields: dict[str, Any] = {"author": _source_authors(result), "title": result.title}
    entry_type = _metadata_type(result, venue, arxiv_id)
    if entry_type:
        fields.update(_VENUE_FIELDS[entry_type]({}, venue, publisher, result.title))
        if arxiv_id:
            fields.update(_eprint_fields(arxiv_id))
    elif arxiv_id:
        entry_type = "misc"
        fields.update(_arxiv_fields(arxiv_id))
    else:
        entry_type = "misc"
        fields.update(_misc_venue({}, venue, publisher, result.title))
    fields.update(
        volume=result.volume or "",
        number=result.issue or "",
        pages=_PAGE_RANGE_RE.sub("--", result.pages or ""),
        year=str(result.year) if result.year else "",
        doi=normalize_doi(result.doi) or "",
    )
    if result.url and not doi_from_url(result.url):
        fields["url"] = result.url
    return BibDraft.of(entry_type, fields, "metadata")


def web_entry(result: RankedResult, accessed: date) -> BibDraft:
    """Build a ``misc`` entry for a page: title, site, year when known, URL, access date.

    Args:
        result: A fused result.
        accessed: The access date written in the note.

    Returns:
        The draft entry, of origin ``web``.
    """
    return BibDraft.of("misc", {
        "author": _source_authors(result),
        "title": result.title,
        "howpublished": (result.venue or "").strip() or host(result.url),
        "year": str(result.year) if result.year else "",
        "doi": normalize_doi(result.doi) or "",
        "url": result.url,
        "note": f"Accessed: {accessed.isoformat()}",
    }, "web")


# --- Rendering -------------------------------------------------------------------------

def escape(text: str) -> str:
    """Escape BibTeX's special characters; other Unicode is kept as is.

    Args:
        text: Plain text.

    Returns:
        Text safe inside a braced field.
    """
    return _SPECIAL_RE.sub(lambda m: _SPECIAL[m.group(0)], text)


def protect_title(title: str) -> str:
    """Escape a title and brace the words whose capitals a style must not lower.

    A word with a capital after its first letter (``BERT``, ``AlphaFold``,
    ``iPhone``) is wrapped in braces; ordinary title case is left to the style.

    Args:
        title: Plain-text title.

    Returns:
        The title, ready for the ``title`` field.
    """
    out = []
    for token in _TITLE_TOKEN_RE.split(title):
        escaped = escape(token)
        out.append("{" + escaped + "}" if any(c.isupper() for c in token[1:]) else escaped)
    return "".join(out)


def render_name(name: str) -> str:
    """Render one name of an ``author`` or ``editor`` list.

    A braced name is an organisation, already escaped by :func:`csl_name`.
    A name holding the word "and" (``Bill and Melinda Gates Foundation``) is
    braced, since BibTeX would split it into several people.

    Args:
        name: A name in BibTeX form.

    Returns:
        The name, escaped.
    """
    if name.startswith("{") and name.endswith("}"):
        return name
    return "{" + escape(name) + "}" if _AND_RE.search(name) else escape(name)


def _verbatim(value: str) -> str:
    return value.replace("{", "%7B").replace("}", "%7D").replace(" ", "%20")


def render_entry(draft: BibDraft, key: str) -> str:
    """Render a draft as a BibTeX entry.

    Args:
        draft: The entry's fields.
        key: Its citation key.

    Returns:
        The entry text, without a trailing newline.
    """
    lines = [f"@{draft.entry_type}{{{key},"]
    for name in _FIELD_ORDER:
        value = draft.fields.get(name)
        if not value:
            continue
        if name in _NAME_FIELDS:
            rendered = "{" + " and ".join(render_name(n) for n in value) + "}"
        elif name == "month":
            rendered = value
        elif name == "title":
            rendered = "{" + protect_title(value) + "}"
        elif name in _VERBATIM_FIELDS:
            rendered = "{" + _verbatim(value) + "}"
        else:
            rendered = "{" + escape(value) + "}"
        lines.append(f"  {_FIELD_NAMES.get(name, name)} = {rendered},")
    lines[-1] = lines[-1].rstrip(",")
    lines.append("}")
    return "\n".join(lines)


def _ascii_words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    return _KEY_WORD_RE.findall(plain)


def _site_label(url: str) -> str:
    labels = host(url).split(".")
    if len(labels) >= 3 and len(labels[-1]) == 2 and len(labels[-2]) <= 3:
        return labels[-3]  # bbc.co.uk
    return labels[-2] if len(labels) >= 2 else labels[0]


def base_key(draft: BibDraft, url: str = "") -> str:
    """Return the key stem: first author's family name, year, first significant title word.

    Without a name the site's label stands in (``wikipedia``, ``github``);
    without either, the stem is the title word then the year (``master2024``),
    so it still starts with a letter.

    Args:
        draft: The entry's fields.
        url: The result URL, for the site label; a DOI resolver link gives none.

    Returns:
        A lowercase ASCII stem such as ``lewis2020retrieval``.
    """
    names = draft.names
    year = draft.fields.get("year", "")
    who = "".join(_ascii_words(_family(names[0]))) if names else ""
    if not who and url and host(url) not in DOI_RESOLVER_HOSTS:
        who = "".join(_ascii_words(_site_label(url)))
    # The name is skipped in the title, so "psf/requests" by psf gives psf2011requests.
    words = [w for w in _ascii_words(draft.fields.get("title", "")) if w != who]
    word = next((w for w in words if w not in STOP_WORDS), words[0] if words else "")
    return f"{who}{year}{word}" if who else f"{word or 'entry'}{year}"


def assign_keys(stems: list[str]) -> list[str]:
    """Make key stems unique: the first keeps its stem, the next ones get ``a``, ``b``...

    Args:
        stems: Key stems in report order.

    Returns:
        Unique keys, in the same order.
    """
    used: set[str] = set()
    keys = []
    for stem in stems:
        key, index = stem, 0
        while key in used:
            key = stem + _suffix(index)
            index += 1
        used.add(key)
        keys.append(key)
    return keys


def _suffix(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(ord("a") + rest) + letters
    return letters


# --- Lookup ----------------------------------------------------------------------------

def clear_cache() -> None:
    """Forget the DOI records fetched so far in this process."""
    with _cache_lock:
        _cache.clear()


def doi_candidates(result: RankedResult) -> list[str]:
    """List the DOIs worth looking up for a result, most reliable first.

    Args:
        result: A fused result.

    Returns:
        The result's DOI, then DOIs found in its URLs, then its arXiv DOI.
    """
    candidates = [normalize_doi(result.doi)]
    for url in result.urls or [result.url]:
        candidates += [doi_from_url(url), doi_from_path(url)]
    candidates.append(arxiv_doi(result.arxiv_id))
    return [doi for doi in dict.fromkeys(candidates) if doi]


def fetch_csl(doi: str, config: SearchConfig) -> dict:
    """Fetch a DOI's CSL-JSON record from its registration agency.

    A HEAD request to doi.org reads where content negotiation points; only a
    host in :data:`METADATA_HOSTS` is then asked, so a landing page is never
    downloaded. Both requests are retried as ``max_retries`` says. Successful
    records are cached for the process.

    Args:
        doi: A normalised DOI.
        config: Timeout and retries.

    Returns:
        The CSL-JSON object.

    Raises:
        HttpError: When the DOI is unknown (status 404) or a request fails.
        _NoMetadata: When the agency offers no CSL-JSON for the DOI.
    """
    with _cache_lock:
        if doi in _cache:
            _cache.move_to_end(doi)
            return _cache[doi]
    with _DOI_THROTTLE.hold():
        location = head_location(f"https://doi.org/{urllib.parse.quote(doi, safe='/')}",
                                 headers={"Accept": CSL_JSON}, timeout=config.timeout,
                                 max_retries=config.max_retries)
        target = host(location) if location else ""
        if target not in METADATA_HOSTS:
            raise _NoMetadata(f"DOI {doi}: its agency offers no metadata"
                              + (f" (doi.org points to {target})" if target else ""))
        data = get_json(location, headers={"Accept": CSL_JSON}, timeout=config.timeout,
                        max_retries=config.max_retries)
    if not isinstance(data, dict):
        raise HttpError(f"DOI {doi}: the metadata is not a JSON object")
    with _cache_lock:
        _cache[doi] = data
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)
    return data


def _is_scholarly(result: RankedResult) -> bool:
    return bool(result.arxiv_id) or "academic" in result.kinds


def _doi_entry(doi: str, result: RankedResult, config: SearchConfig) -> BibDraft:
    draft = csl_to_entry(fetch_csl(doi, config))
    if not draft.names and result.authors:  # some agencies register a work without its authors
        draft.fields["author"] = _source_authors(result)
    return draft


def build_entry(result: RankedResult, config: SearchConfig, accessed: date) -> BibDraft:
    """Go down the chain for one result.

    Every DOI candidate is tried in turn; a failed one leaves a note and the
    next is tried. No failure escapes: the result then falls back to the
    sources' metadata or to a web entry.

    Args:
        result: A fused result.
        config: Timeout and retries for the DOI lookups.
        accessed: Access date for web entries.

    Returns:
        The draft, with its origin (``doi``, ``metadata`` or ``web``) and, in
        ``note``, why a richer origin was not used.
    """
    note = None
    reported = {normalize_doi(result.doi), arxiv_doi(result.arxiv_id)}
    for doi in doi_candidates(result):
        try:
            return _doi_entry(doi, result, config)
        except _NoMetadata as exc:
            note = str(exc)
        except HttpError as exc:
            if exc.status == 404:
                if doi in reported:  # a DOI guessed from a URL may well not exist
                    note = f"DOI {doi} is not registered"
                continue
            note = f"DOI {doi} lookup failed: {exc}"
            log_warning(f"BibTeX: {note}")
        except Exception as exc:  # a malformed record must not cost the whole report
            note = f"DOI {doi} record unreadable: {type(exc).__name__}: {exc}"
            log_warning(f"BibTeX: {note}")
    draft = metadata_entry(result) if _is_scholarly(result) else web_entry(result, accessed)
    draft.note = note
    return draft


def apply_abstract(draft: BibDraft, result: RankedResult, abstracts: bool) -> None:
    """Set or drop the abstract of a draft.

    With ``abstracts``, the abstract the DOI's agency registered comes
    first, then the whole abstract a source reported. A result with neither
    keeps its snippet in ``annote``, which bibliography styles do not print
    (``note`` would be printed, and already holds the access date).

    Args:
        draft: The entry's fields; changed in place.
        result: The result it was built for.
        abstracts: Whether the entry should carry an abstract.
    """
    if not abstracts:
        draft.fields.pop("abstract", None)
        return
    if not draft.fields.get("abstract") and result.abstract:
        draft.fields["abstract"] = result.abstract
    if not draft.fields.get("abstract") and result.snippet:
        draft.fields["annote"] = result.snippet


def check_mode(bibtex: str) -> BibtexMode:
    """Validate a BibTeX mode.

    Args:
        bibtex: ``off``, ``entries`` or ``abstracts``.

    Returns:
        The mode.

    Raises:
        ValueError: For any other value.
    """
    if bibtex not in BIBTEX_MODES:
        raise ValueError(f"bibtex must be one of {', '.join(BIBTEX_MODES)}, got {bibtex!r}")
    return bibtex  # type: ignore[return-value]


def attach_bibtex(
    results: list[RankedResult],
    config: SearchConfig,
    bibtex: BibtexMode = "entries",
    accessed: date | None = None,
) -> None:
    """Fill ``bibtex`` on every result, with keys unique across the list.

    DOI lookups run one at a time, as Crossref's public pool requires.
    Abstracts cost no request: they come with the DOI record or the search results.

    Args:
        results: Fused results, in report order; changed in place.
        config: Timeout and retries for the DOI lookups.
        bibtex: ``entries``, or ``abstracts`` to add the abstract, or the
            snippet as ``annote`` when there is none (see :func:`apply_abstract`);
            ``off`` leaves the results untouched.
        accessed: Access date for web entries; ``None`` means today.

    Raises:
        ValueError: On an unknown mode.
    """
    if check_mode(bibtex) == "off":
        return
    accessed = accessed or date.today()
    drafts = [build_entry(result, config, accessed) for result in results]
    for result, draft in zip(results, drafts):
        apply_abstract(draft, result, bibtex == "abstracts")
    keys = assign_keys([base_key(draft, result.url) for result, draft in zip(results, drafts)])
    for result, draft, key in zip(results, drafts, keys):
        result.bibtex = BibEntry(key=key, entry_type=draft.entry_type, text=render_entry(draft, key),
                                 origin=draft.origin, note=draft.note)
