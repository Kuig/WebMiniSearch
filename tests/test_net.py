from __future__ import annotations

import gzip
import io
import threading
import time
import unittest
import urllib.error
from email.message import Message
from unittest.mock import MagicMock, patch

from _support import setUpModule, tearDownModule  # noqa: F401

from webminisearch._net import HttpError, Throttle, get, get_json, head_location, resolve_redirect


def _http_error(code: int, body: bytes = b"", retry_after: str | None = None) -> urllib.error.HTTPError:
    headers = Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("https://x.org", code, "", headers, io.BytesIO(body))


def _response(body: bytes, encoding: str | None = None) -> MagicMock:
    response = MagicMock()
    response.__enter__.return_value.read.return_value = body
    response.__enter__.return_value.headers = {"Content-Encoding": encoding} if encoding else {}
    return response


class GetTest(unittest.TestCase):
    def setUp(self) -> None:
        sleeper = patch("webminisearch._net.time.sleep")
        self.sleep = sleeper.start()
        self.addCleanup(sleeper.stop)

    def test_retries_then_succeeds(self) -> None:
        with patch("urllib.request.urlopen", side_effect=[_http_error(503), _response(b'{"ok": 1}')]) as urlopen:
            self.assertEqual(get_json("https://x.org", {"q": "a b", "skip": None}), {"ok": 1})
        self.assertEqual(urlopen.call_count, 2)
        self.assertEqual(urlopen.call_args[0][0].full_url, "https://x.org?q=a+b")
        self.assertIn("WebMiniSearch", urlopen.call_args[0][0].get_header("User-agent"))

    def test_retry_after_is_honoured_and_capped(self) -> None:
        with patch("urllib.request.urlopen", side_effect=[_http_error(429, retry_after="99"), _response(b"x")]):
            get("https://x.org")
        self.sleep.assert_called_once_with(10.0)

    def test_client_error_is_not_retried(self) -> None:
        with patch("urllib.request.urlopen", side_effect=[_http_error(404, b"missing")]) as urlopen:
            with self.assertRaises(HttpError) as ctx:
                get("https://x.org", max_retries=3)
        self.assertEqual(urlopen.call_count, 1)
        self.assertEqual(ctx.exception.status, 404)
        self.assertEqual(str(ctx.exception), "HTTP 404: missing")

    def test_network_errors_exhaust_retries(self) -> None:
        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("down")) as urlopen:
            with self.assertRaisesRegex(HttpError, "Network error: down"):
                get("https://x.org", max_retries=1)
        self.assertEqual(urlopen.call_count, 2)

    def test_gzip_bodies_are_decompressed(self) -> None:
        packed = gzip.compress(b'{"ok": 1}')
        with patch("urllib.request.urlopen", return_value=_response(packed, "gzip")):
            self.assertEqual(get_json("https://x.org"), {"ok": 1})
        with patch("urllib.request.urlopen", return_value=_response(b"not gzip", "gzip")):
            with self.assertRaisesRegex(HttpError, "Corrupt gzip"):
                get("https://x.org")

    def test_gzip_error_bodies_are_decompressed_for_the_message(self) -> None:
        error = _http_error(400, gzip.compress(b'{"error_id": 400}'))
        error.headers["Content-Encoding"] = "gzip"
        with patch("urllib.request.urlopen", side_effect=[error]):
            with self.assertRaisesRegex(HttpError, 'HTTP 400: {"error_id": 400}'):
                get("https://x.org")

    def test_invalid_json(self) -> None:
        with patch("urllib.request.urlopen", return_value=_response(b"<html>")):
            with self.assertRaisesRegex(HttpError, "Invalid JSON"):
                get_json("https://x.org")


class ThrottleTest(unittest.TestCase):
    def test_calls_are_spaced_and_serialised(self) -> None:
        throttle = Throttle(0.05)
        spans: list[tuple[float, float]] = []

        def work() -> None:
            with throttle:
                start = time.monotonic()
                time.sleep(0.01)
                spans.append((start, time.monotonic()))

        threads = [threading.Thread(target=work) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        spans.sort()
        for (_, previous_end), (next_start, _) in zip(spans, spans[1:]):
            self.assertGreaterEqual(next_start - previous_end, 0.045)

    def test_zero_interval_is_a_no_op(self) -> None:
        with Throttle(0):
            pass


class HeadLocationTest(unittest.TestCase):
    def _opener(self, outcome: object) -> MagicMock:
        opener = MagicMock()
        if isinstance(outcome, Exception):
            opener.open.side_effect = outcome
        else:
            opener.open.return_value = outcome
        return opener

    def test_redirect_is_read_not_followed(self) -> None:
        headers = Message()
        headers["Location"] = "/v1/works/x"
        redirect = urllib.error.HTTPError("https://doi.org/x", 302, "Found", headers, io.BytesIO(b""))
        with patch("urllib.request.build_opener", return_value=self._opener(redirect)) as build:
            location = head_location("https://doi.org/x", headers={"Accept": "a/b"})
        self.assertEqual(location, "https://doi.org/v1/works/x")
        request = build.return_value.open.call_args[0][0]
        self.assertEqual((request.get_method(), request.get_header("Accept")), ("HEAD", "a/b"))

    def test_errors_and_plain_answers(self) -> None:
        with patch("urllib.request.build_opener", return_value=self._opener(_http_error(404))):
            with self.assertRaises(HttpError) as ctx:
                head_location("https://doi.org/x")
        self.assertEqual(ctx.exception.status, 404)
        with patch("urllib.request.build_opener", return_value=self._opener(MagicMock())):
            self.assertIsNone(head_location("https://doi.org/x"))
        with patch("urllib.request.build_opener", return_value=self._opener(urllib.error.URLError("down"))):
            with self.assertRaisesRegex(HttpError, "Network error: down"):
                head_location("https://doi.org/x")
            self.assertEqual(resolve_redirect("https://doi.org/x"), "https://doi.org/x")


if __name__ == "__main__":
    unittest.main()
