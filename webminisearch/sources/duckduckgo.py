"""DuckDuckGo web search, scraped from its HTML-only results page.

The page is requested with a plain GET and a browser User-Agent: the same
endpoint answers the POST of its own search form with a bot challenge far
more often. Only the first page is read, because further pages require that
POST; a query therefore yields at most about ten results.
"""
from __future__ import annotations

import urllib.parse
from html.parser import HTMLParser

from webminisearch._net import BROWSER_USER_AGENT
from webminisearch.config import SearchConfig
from webminisearch.identity import host
from webminisearch.models import SearchHit
from webminisearch.sources.base import Source, SourceError
from webminisearch.text import SNIPPET_MAX_CHARS, plain_text

_SAFESEARCH_PARAM = {"on": "1", "moderate": "-1", "off": "-2"}
_CHALLENGE_MARKERS = (
    "captcha", "complete this challenge", "complete the following challenge",
    "unusual traffic", "are you a robot", "verifying your request", "bots use duckduckgo",
)


def resolve_result_url(href: str) -> str:
    """Turn a DuckDuckGo result link into the target URL.

    Args:
        href: The ``href`` of a result link, usually a ``/l/?uddg=`` redirect.

    Returns:
        The target URL; ``""`` for links that stay on DuckDuckGo (ads, internal pages).
    """
    url = f"https:{href}" if href.startswith("//") else href
    parsed = urllib.parse.urlsplit(url)
    target = urllib.parse.parse_qs(parsed.query).get("uddg")
    if target:
        url = target[0]
        parsed = urllib.parse.urlsplit(url)
    name = host(url)
    if not parsed.scheme.startswith("http") or name == "duckduckgo.com" or name.endswith(".duckduckgo.com"):
        return ""
    return url


class _ResultParser(HTMLParser):
    """Collect title, link and snippet of each ``result__a`` / ``result__snippet`` pair."""

    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict[str, str]] = []
        self._field: str | None = None
        self._depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._field is not None:
            if tag == "a":
                self._depth += 1
            return
        if tag != "a":
            return
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        if "result__a" in classes:
            self.results.append({"href": attributes.get("href") or "", "title": "", "snippet": ""})
            self._field, self._depth = "title", 0
        elif "result__snippet" in classes and self.results:
            self._field, self._depth = "snippet", 0

    def handle_endtag(self, tag: str) -> None:
        if self._field is None or tag != "a":
            return
        if self._depth:
            self._depth -= 1
        else:
            self._field = None

    def handle_data(self, data: str) -> None:
        if self._field is not None:
            self.results[-1][self._field] += data


def parse_duckduckgo(page: str) -> list[SearchHit]:
    """Extract the organic results from a DuckDuckGo HTML results page.

    The parser has already decoded the page's entities and dropped its tags,
    so titles and snippets are plain text: a title such as ``The <div>
    element`` keeps its brackets.

    Args:
        page: The page body.

    Returns:
        Hits in page order, ads and DuckDuckGo-internal links left out.
    """
    parser = _ResultParser()
    parser.feed(page)
    hits: list[SearchHit] = []
    for result in parser.results:
        url = resolve_result_url(result["href"])
        if url:
            hits.append(SearchHit(
                title=plain_text(result["title"]) or url,
                url=url,
                snippet=plain_text(result["snippet"], SNIPPET_MAX_CHARS),
            ))
    return hits


def raise_unreadable_page(page: str) -> None:
    """Explain why a results page yielded no hits.

    A real web query practically never has zero hits, so an empty first page
    is either a bot challenge or a page layout the parser no longer knows.

    Args:
        page: The page body.

    Raises:
        SourceError: Always, naming the likely cause.
    """
    lowered = page.lower()
    if any(marker in lowered for marker in _CHALLENGE_MARKERS):
        raise SourceError("blocked by a bot challenge (captcha)")
    raise SourceError("no results could be read from the page (blocked, or the page layout changed)")


class DuckDuckGoSource(Source):
    """DuckDuckGo, which serves Bing results; one page, about ten results per query."""

    name = "duckduckgo"
    kind = "web"
    description = "DuckDuckGo web search (scraped HTML page)"
    upstream = "bing"
    min_interval = 1.0

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        body = self._get(
            "https://html.duckduckgo.com/html/",
            {"q": query, "kl": config.duckduckgo_region, "kp": _SAFESEARCH_PARAM.get(config.duckduckgo_safesearch)},
            config,
            user_agent=BROWSER_USER_AGENT,
        )
        page = body.decode("utf-8", errors="replace")
        hits = parse_duckduckgo(page)
        if not hits:
            raise_unreadable_page(page)
        return hits[:max_results]
