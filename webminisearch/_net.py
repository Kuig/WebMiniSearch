"""HTTP helpers for the JSON and XML search APIs.

Every API request goes through :func:`get`, so certificate verification,
the User-Agent, timeouts and retries are configured in one place.
"""
from __future__ import annotations

import gzip
import json
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from functools import lru_cache
from typing import Any

from webminisearch.logger import log_warning

USER_AGENT = "WebMiniSearch (+https://github.com/Kuig/WebMiniSearch)"
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

_RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
_BASE_DELAY = 1.0
_MAX_RETRY_AFTER = 10.0


class HttpError(RuntimeError):
    """A request failed with an HTTP status or a network error.

    Attributes:
        status: The HTTP status, or ``None`` for a network failure.
    """

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@lru_cache(maxsize=1)
def ssl_context() -> ssl.SSLContext:
    """Return a verifying ``SSLContext`` backed by an up-to-date trust store.

    Prefers the OS-native verifier via ``truststore``, falls back to the
    ``certifi`` bundle, then to the stdlib default.

    Returns:
        A certificate-verifying SSL context.
    """
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        pass
    except (OSError, ssl.SSLError) as exc:
        log_warning(f"OS trust store unavailable, using the certifi bundle: {exc}")
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _retry_delay(attempt: int, retry_after: str | None) -> float:
    if retry_after and retry_after.strip().isdigit():
        return min(float(retry_after), _MAX_RETRY_AFTER)
    return _BASE_DELAY * 2**attempt


def _body(raw: bytes, encoding: str | None) -> bytes:
    """Undo a gzip ``Content-Encoding``, which some APIs apply even unasked."""
    if encoding and encoding.strip().lower() == "gzip":
        try:
            return gzip.decompress(raw)
        except (OSError, EOFError) as exc:
            raise HttpError(f"Corrupt gzip response: {exc}") from exc
    return raw


def _status_message(exc: urllib.error.HTTPError) -> str:
    message = f"HTTP {exc.code}"
    reason = str(exc.reason or "").strip()
    if reason:
        message += f" {reason}"
    try:
        body = _body(exc.read(), exc.headers.get("Content-Encoding"))
    except HttpError:
        body = b""
    detail = body[:300].decode("utf-8", errors="replace").strip()
    return f"{message}: {detail}" if detail else message


def get(
    url: str,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 20,
    max_retries: int = 2,
    user_agent: str = USER_AGENT,
) -> bytes:
    """GET a URL, retrying on rate limits, server errors and dropped connections.

    Args:
        url: Base URL.
        params: Query-string parameters; ``None`` values are left out.
        headers: Extra request headers.
        timeout: Socket timeout in seconds.
        max_retries: Retries after the first attempt.
        user_agent: User-Agent header; APIs get the tool's own, scraped
            pages a browser's.

    Returns:
        The response body, decompressed when the server sent it gzipped.

    Raises:
        HttpError: On a non-retryable HTTP status, once retries run out, or
            on a corrupt gzip body.
    """
    if params:
        query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        url = f"{url}?{query}"
    request = urllib.request.Request(url, headers={"User-Agent": user_agent, **(headers or {})})
    for attempt in range(max_retries + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout, context=ssl_context()) as response:
                return _body(response.read(), response.headers.get("Content-Encoding"))
        except urllib.error.HTTPError as exc:
            with exc:
                if exc.code not in _RETRYABLE_STATUS or attempt == max_retries:
                    raise HttpError(_status_message(exc), exc.code) from exc
                delay = _retry_delay(attempt, exc.headers.get("Retry-After"))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            if attempt == max_retries:
                reason = getattr(exc, "reason", exc)
                raise HttpError(f"Network error: {reason}") from exc
            delay = _retry_delay(attempt, None)
        time.sleep(delay)
    raise AssertionError("unreachable")


def get_json(url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
    """GET a URL and decode the JSON body.

    Args:
        url: Base URL.
        params: Query-string parameters.
        **kwargs: Forwarded to :func:`get`.

    Returns:
        The decoded JSON value.

    Raises:
        HttpError: As :func:`get`, or when the body is not valid JSON.
    """
    body = get(url, params, **kwargs)
    try:
        return json.loads(body)
    except ValueError as exc:
        raise HttpError(f"Invalid JSON response: {exc}") from exc


class Throttle:
    """Serialise calls across threads, spaced by a minimum interval.

    Used as a context manager around a request: the block runs only after
    ``min_interval`` seconds have passed since the previous block ended, and
    no two blocks run at once, which is what APIs with a concurrency limit of
    one expect. An interval of zero means no throttling at all.
    """

    def __init__(self, min_interval: float) -> None:
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._last = 0.0

    def __enter__(self) -> Throttle:
        if self.min_interval > 0:
            self._lock.acquire()
            remaining = self._last + self.min_interval - time.monotonic()
            if remaining > 0:
                time.sleep(remaining)
        return self

    def __exit__(self, *exc_info: object) -> None:
        if self.min_interval > 0:
            self._last = time.monotonic()
            self._lock.release()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def head_location(url: str, headers: dict[str, str] | None = None, timeout: float = 10) -> str | None:
    """Send one HEAD request and return where it redirects, without following it.

    The target is never requested, so a redirect to a page downloads nothing.

    Args:
        url: The URL to ask.
        headers: Extra request headers, such as ``Accept`` for content negotiation.
        timeout: Socket timeout in seconds.

    Returns:
        The absolute ``Location`` of a redirect, or ``None`` when the answer is not one.

    Raises:
        HttpError: On an HTTP error status, a network failure or an invalid URL.
    """
    opener = urllib.request.build_opener(
        _NoRedirect(), urllib.request.HTTPSHandler(context=ssl_context())
    )
    request_headers = {"User-Agent": USER_AGENT, **(headers or {})}
    try:
        request = urllib.request.Request(url, method="HEAD", headers=request_headers)
        with opener.open(request, timeout=timeout):
            return None
    except urllib.error.HTTPError as exc:
        with exc:
            if 300 <= exc.code < 400:
                location = exc.headers.get("Location")
                return urllib.parse.urljoin(url, location) if location else None
            raise HttpError(f"HTTP {exc.code} {exc.reason or ''}".strip(), exc.code) from exc
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise HttpError(f"Network error: {getattr(exc, 'reason', exc)}") from exc
    except ValueError as exc:
        raise HttpError(f"Invalid URL: {exc}") from exc


def resolve_redirect(url: str, timeout: float = 10) -> str:
    """Return where a redirect link points, without following it.

    Sends one HEAD request and reads its ``Location`` header, so the target
    page itself is never downloaded.

    Args:
        url: A redirect link.
        timeout: Socket timeout in seconds.

    Returns:
        The target URL, or ``url`` itself when the request fails or does not redirect.
    """
    try:
        return head_location(url, timeout=timeout) or url
    except HttpError:
        return url
