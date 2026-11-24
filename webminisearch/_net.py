"""HTTP helpers for the JSON and XML search APIs.

Every API request goes through :func:`get`, so certificate verification,
the User-Agent, timeouts and retries are configured in one place.
"""
from __future__ import annotations

import gzip
import http.client
import json
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, TypeVar

T = TypeVar("T")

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


def _retry_delay(attempt: int, retry_after: str | None) -> float | None:
    """Return the seconds to wait before the next attempt, or ``None`` when waiting is pointless.

    A ``Retry-After`` longer than :data:`_MAX_RETRY_AFTER` means the quota is
    gone for a while: retrying sooner would only be refused again.
    """
    if retry_after and retry_after.strip().isdigit():
        seconds = float(retry_after)
        return seconds if seconds <= _MAX_RETRY_AFTER else None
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


def _network_reason(exc: BaseException) -> str:
    return str(getattr(exc, "reason", None) or exc) or type(exc).__name__


def _with_retries(attempt_once: Callable[[], T], max_retries: int) -> T:
    """Run one request, retrying on rate limits, server errors and dropped connections.

    A read that breaks halfway (``IncompleteRead``, a TLS error) counts as a
    dropped connection, like a refused one.
    """
    for attempt in range(max_retries + 1):
        try:
            return attempt_once()
        except urllib.error.HTTPError as exc:
            with exc:
                message = _status_message(exc)
                if exc.code not in _RETRYABLE_STATUS or attempt == max_retries:
                    raise HttpError(message, exc.code) from exc
                retry_after = exc.headers.get("Retry-After")
                delay = _retry_delay(attempt, retry_after)
                if delay is None:
                    raise HttpError(f"{message} (asked to retry after {retry_after} s)", exc.code) from exc
        except (http.client.HTTPException, OSError) as exc:
            if attempt == max_retries:
                raise HttpError(f"Network error: {_network_reason(exc)}") from exc
            delay = _retry_delay(attempt, None)
        time.sleep(delay)
    raise AssertionError("unreachable")


def get(
    url: str,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 20,
    max_retries: int = 2,
    user_agent: str = USER_AGENT,
) -> bytes:
    """GET a URL, retrying on rate limits, server errors and dropped connections.

    A ``Retry-After`` of more than ten seconds is not waited for: the request
    fails at once, since a retry would be refused again.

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

    def attempt_once() -> bytes:
        with urllib.request.urlopen(request, timeout=timeout, context=ssl_context()) as response:
            return _body(response.read(), response.headers.get("Content-Encoding"))

    return _with_retries(attempt_once, max_retries)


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
    """Serialise requests across threads, spaced by a minimum interval.

    :meth:`hold` wraps one request: the block runs only after the interval
    has passed since the previous block ended, and no two blocks run at once,
    which is what APIs with a concurrency limit of one expect. An interval of
    zero means no throttling, unless :meth:`defer` asked for a pause.

    Args:
        min_interval: Interval used when :meth:`hold` is given none.
    """

    def __init__(self, min_interval: float = 0.0) -> None:
        self.min_interval = min_interval
        self._lock = threading.RLock()
        self._last = 0.0
        self._not_before = 0.0

    @contextmanager
    def hold(self, interval: float | None = None) -> Iterator[None]:
        """Run the block once the interval, and any pause asked by :meth:`defer`, has passed.

        Args:
            interval: Seconds since the previous block; ``None`` uses ``min_interval``.
        """
        interval = self.min_interval if interval is None else interval
        if interval <= 0 and self._not_before <= time.monotonic():
            yield
            return
        with self._lock:
            wait = max(self._last + interval, self._not_before) - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                yield
            finally:
                self._last = time.monotonic()

    def defer(self, seconds: float) -> None:
        """Make the next block wait at least ``seconds`` from now, as an API's backoff asks.

        Args:
            seconds: The pause.
        """
        with self._lock:
            self._not_before = max(self._not_before, time.monotonic() + seconds)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def head_location(
    url: str, headers: dict[str, str] | None = None, timeout: float = 10, max_retries: int = 0,
) -> str | None:
    """Send one HEAD request and return where it redirects, without following it.

    The target is never requested, so a redirect to a page downloads nothing.
    Rate limits, server errors and dropped connections are retried as :func:`get` does.

    Args:
        url: The URL to ask.
        headers: Extra request headers, such as ``Accept`` for content negotiation.
        timeout: Socket timeout in seconds.
        max_retries: Retries after the first attempt.

    Returns:
        The absolute ``Location`` of a redirect, or ``None`` when the answer is not one.

    Raises:
        HttpError: On an HTTP error status, a network failure or an invalid URL.
    """
    opener = urllib.request.build_opener(
        _NoRedirect(), urllib.request.HTTPSHandler(context=ssl_context())
    )
    try:
        request = urllib.request.Request(url, method="HEAD",
                                         headers={"User-Agent": USER_AGENT, **(headers or {})})
    except ValueError as exc:
        raise HttpError(f"Invalid URL: {exc}") from exc

    def attempt_once() -> str | None:
        try:
            with opener.open(request, timeout=timeout):
                return None
        except urllib.error.HTTPError as exc:
            if not 300 <= exc.code < 400:
                raise
            with exc:
                location = exc.headers.get("Location")
                return urllib.parse.urljoin(url, location) if location else None

    return _with_retries(attempt_once, max_retries)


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
