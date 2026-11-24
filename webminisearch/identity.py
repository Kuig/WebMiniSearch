"""Document identity: URL normalisation and DOI / arXiv extraction.

Two hits are the same document when they share any identifier: a DOI, an
arXiv id, or a normalised URL. Fusion links identifiers transitively, so a
paper reported with a DOI by one source and only with its arXiv URL by
another still becomes one result when a third source reports both.
"""
from __future__ import annotations

import re
import urllib.parse

from webminisearch.models import SearchHit

DOI_RESOLVER_HOSTS = frozenset({"doi.org", "dx.doi.org"})
"""Hosts of DOI resolver links, as :func:`host` returns them."""

_ARXIV_HOSTS = frozenset({"arxiv.org", "export.arxiv.org"})
_DOI_RE = re.compile(r"10\.\d{4,9}/\S+", re.IGNORECASE)
_ARXIV_DOI_RE = re.compile(r"^10\.48550/arxiv\.(.+)$", re.IGNORECASE)
_ARXIV_ID_RE = re.compile(
    r"^(?P<id>\d{4}\.\d{4,5}|[a-z][a-z.\-]*/\d{7})(?:v\d+)?(?:\.pdf)?$", re.IGNORECASE
)
_TRACKING_PARAMS = frozenset({
    "fbclid", "gclid", "dclid", "msclkid", "yclid", "mc_cid", "mc_eid", "_ga", "igshid", "ref_src",
})
_DEFAULT_PORTS = {"http": 80, "https": 443}
# Escapes that stand for a character with a meaning in a URL: decoding them
# would turn "/a%3Fb=1" into "/a?b=1", another URL.
_RESERVED_ESCAPE_RE = re.compile(r"(%(?:2F|3F|23))", re.IGNORECASE)


def normalize_doi(value: str | None) -> str | None:
    """Return a DOI in canonical form: lowercase, without resolver prefix.

    Args:
        value: A bare DOI, a ``doi:`` string or a ``doi.org`` URL.

    Returns:
        The DOI, or ``None`` when ``value`` holds none.
    """
    if not value:
        return None
    match = _DOI_RE.search(urllib.parse.unquote(value.strip()))
    if not match:
        return None
    return match.group(0).rstrip(".,;)").lower()


def normalize_arxiv_id(value: str | None) -> str | None:
    """Return an arXiv identifier without version or ``.pdf`` suffix.

    Args:
        value: An identifier such as ``2005.11401v3`` or ``hep-th/9901001``.

    Returns:
        The identifier, lowercase, or ``None`` when ``value`` is not one.
    """
    if not value:
        return None
    match = _ARXIV_ID_RE.match(value.strip())
    return match.group("id").lower() if match else None


def _host(parsed: urllib.parse.SplitResult) -> str:
    name = (parsed.hostname or "").lower()
    if name.startswith("www."):
        name = name[4:]
    if name.endswith(".wikipedia.org"):
        name = name.replace(".m.wikipedia.org", ".wikipedia.org")
    return name


def host(url: str) -> str:
    """Return a URL's host for comparison: lowercase, without ``www.``, Wikipedia's mobile host made desktop.

    Args:
        url: Any URL.

    Returns:
        The host, or ``""`` when the URL has none.
    """
    return _host(urllib.parse.urlsplit(url.strip()))


def doi_from_url(url: str) -> str | None:
    """Extract the DOI from a ``doi.org`` resolver URL.

    Args:
        url: Any URL.

    Returns:
        The DOI, or ``None`` when the URL is not a resolver link.
    """
    parsed = urllib.parse.urlsplit(url.strip())
    if _host(parsed) not in DOI_RESOLVER_HOSTS:
        return None
    return normalize_doi(parsed.path.lstrip("/"))


_DOI_PATH_RE = re.compile(r"10\.\d{4,9}/[^\s?#&]+", re.IGNORECASE)
_DOI_PATH_SUFFIX_RE = re.compile(r"(?:/(?:full|abstract|abs|pdf|epdf|html|meta|fulltext)|\.pdf)/?$", re.IGNORECASE)


def doi_from_path(url: str) -> str | None:
    """Find a DOI embedded in a publisher URL's path or query.

    Publisher pages such as ``dl.acm.org/doi/10.1145/...`` or
    ``journals.plos.org/...?id=10.1371/...`` carry the DOI in the URL. View
    suffixes (``/full``, ``/abstract``, ``/pdf``, ``.pdf``...) are dropped.
    The result is a guess: a lookup confirms it.

    Args:
        url: Any URL.

    Returns:
        The DOI, or ``None`` when the URL holds none.
    """
    parsed = urllib.parse.urlsplit(url.strip())
    values = [urllib.parse.unquote(parsed.path)]
    values += [v for _, v in urllib.parse.parse_qsl(parsed.query)]
    for value in values:
        match = _DOI_PATH_RE.search(value)
        if match:
            candidate = match.group(0).rstrip("/")
            while _DOI_PATH_SUFFIX_RE.search(candidate):
                candidate = _DOI_PATH_SUFFIX_RE.sub("", candidate)
            return normalize_doi(candidate)
    return None


def arxiv_doi(arxiv_id: str | None) -> str | None:
    """Return the DataCite DOI arXiv registers for every paper.

    Args:
        arxiv_id: An arXiv identifier.

    Returns:
        A DOI such as ``10.48550/arxiv.2005.11401``, or ``None``.
    """
    normalized = normalize_arxiv_id(arxiv_id)
    return f"10.48550/arxiv.{normalized}" if normalized else None


def arxiv_pdf_url(arxiv_id: str | None) -> str | None:
    """Return the URL of an arXiv paper's latest PDF; every arXiv paper is free to read.

    Args:
        arxiv_id: An arXiv identifier, with or without version.

    Returns:
        A URL such as ``https://arxiv.org/pdf/2005.11401``, or ``None``.
    """
    normalized = normalize_arxiv_id(arxiv_id)
    return f"https://arxiv.org/pdf/{normalized}" if normalized else None


def arxiv_id_from_doi(doi: str | None) -> str | None:
    """Return the arXiv identifier of an arXiv DataCite DOI.

    Args:
        doi: Any DOI.

    Returns:
        The identifier, or ``None`` when the DOI is not an arXiv one.
    """
    match = _ARXIV_DOI_RE.match(normalize_doi(doi) or "")
    return normalize_arxiv_id(match.group(1)) if match else None


def arxiv_id_from_url(url: str) -> str | None:
    """Extract the arXiv identifier from an ``arxiv.org`` abstract or PDF URL.

    Args:
        url: Any URL.

    Returns:
        The identifier, or ``None`` when the URL is not an arXiv paper link.
    """
    parsed = urllib.parse.urlsplit(url.strip())
    if _host(parsed) not in _ARXIV_HOSTS:
        return None
    match = re.match(r"^/(?:abs|pdf|html)/(.+?)/?$", parsed.path)
    return normalize_arxiv_id(match.group(1)) if match else None


def normalize_url(url: str) -> str:
    """Reduce a URL to a comparison key.

    The scheme, ``www.``, Wikipedia's mobile host, default ports, fragments,
    trailing slashes and tracking parameters are dropped; the path is
    percent-decoded, except for the escapes of ``/``, ``?`` and ``#``, and
    the remaining parameters are sorted.

    Args:
        url: Any URL.

    Returns:
        The comparison key, such as ``example.org/a/b?x=1``.
    """
    parsed = urllib.parse.urlsplit(url.strip())
    host = _host(parsed)
    try:
        port = parsed.port
    except ValueError:
        port = None
    if port and port != _DEFAULT_PORTS.get(parsed.scheme.lower()):
        host = f"{host}:{port}"
    path = "".join(
        part.upper() if _RESERVED_ESCAPE_RE.fullmatch(part) else urllib.parse.unquote(part)
        for part in _RESERVED_ESCAPE_RE.split(parsed.path)
    ).rstrip("/")
    params = sorted(
        (k, v)
        for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
    )
    query = urllib.parse.urlencode(params)
    return f"{host}{path}?{query}" if query else f"{host}{path}"


def hit_identifiers(hit: SearchHit) -> list[str]:
    """List every identifier a hit can be matched on, strongest first.

    Args:
        hit: A search hit.

    Returns:
        Identifiers prefixed with their kind: ``doi:``, ``arxiv:``, ``url:``.
    """
    doi = normalize_doi(hit.doi) or (doi_from_url(hit.url) if hit.url else None)
    arxiv_id = normalize_arxiv_id(hit.arxiv_id) or (arxiv_id_from_url(hit.url) if hit.url else None)
    if doi and not arxiv_id:
        arxiv_id = arxiv_id_from_doi(doi)
    identifiers: list[str] = []
    if doi:
        identifiers.append(f"doi:{doi}")
    if arxiv_id:
        identifiers.append(f"arxiv:{arxiv_id}")
    if hit.url:
        identifiers.append(f"url:{normalize_url(hit.url)}")
    return identifiers
