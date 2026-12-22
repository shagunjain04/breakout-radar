"""Tests for the standard-library HTTP client."""

import http.client
import io
import ssl
import unittest
import urllib.error
from typing import Any

from breakout_radar.errors import FetchError, InvalidResponseError
from breakout_radar.http_client import RateLimiter, Response, UrllibClient, get_json
from tests.support import FakeClient, QuietTestCase, RecordingSleep, ok, status


class FakeHTTPResponse:
    def __init__(self, body: bytes = b"{}", code: int = 200) -> None:
        self.status = code
        self._body = io.BytesIO(body)

    def read(self, size: int = -1) -> bytes:
        return self._body.read(size)

    def __enter__(self) -> "FakeHTTPResponse":
        return self

    def __exit__(self, *exc: object) -> None:
        return None


class ScriptedOpener:
    """Plays back a list of responses and exceptions, one per call."""

    def __init__(self, script: list[Any]) -> None:
        self._script = list(script)
        self.requests: list[Any] = []

    def __call__(self, request: Any, timeout: float) -> Any:
        self.requests.append(request)
        item = self._script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://x.test", code, "error", {}, io.BytesIO(b"oops"))  # type: ignore[arg-type]


class UrllibClientTests(QuietTestCase):
    def test_retries_5xx_with_backoff_then_succeeds(self) -> None:
        sleep = RecordingSleep()
        opener = ScriptedOpener([http_error(503), http_error(502), FakeHTTPResponse(b"ok")])
        response = UrllibClient("ua/1", sleep=sleep, opener=opener).get("https://x.test/a")
        self.assertEqual((response.status, response.body), (200, b"ok"))
        self.assertEqual(sleep.calls, [2.0, 6.0])
        self.assertEqual(opener.requests[0].get_header("User-agent"), "ua/1")

    def test_returns_4xx_without_retrying(self) -> None:
        opener = ScriptedOpener([http_error(404)])
        response = UrllibClient("ua/1", sleep=RecordingSleep(), opener=opener).get("https://x.test/a")
        self.assertEqual((response.status, response.body), (404, b"oops"))
        self.assertEqual(len(opener.requests), 1)

    def test_unreadable_error_body_becomes_empty(self) -> None:
        closed = io.BytesIO(b"x")
        closed.close()
        error = urllib.error.HTTPError("https://x.test", 404, "gone", {}, closed)  # type: ignore[arg-type]
        response = UrllibClient("ua/1", sleep=RecordingSleep(), opener=ScriptedOpener([error])).get(
            "https://x"
        )
        self.assertEqual((response.status, response.body), (404, b""))

    def test_gives_up_after_the_last_attempt(self) -> None:
        sleep = RecordingSleep()
        opener = ScriptedOpener([urllib.error.URLError("down")] * 3)
        with self.assertRaises(FetchError):
            UrllibClient("ua/1", sleep=sleep, opener=opener).get("https://x.test/a")
        self.assertEqual(sleep.calls, [2.0, 6.0])

    def test_dropped_connections_are_retried(self) -> None:
        sleep = RecordingSleep()
        opener = ScriptedOpener(
            [http.client.RemoteDisconnected("closed"), ConnectionResetError(), FakeHTTPResponse(b"ok")]
        )
        response = UrllibClient("ua/1", sleep=sleep, opener=opener).get("https://x.test/a")
        self.assertEqual((response.body, sleep.calls), (b"ok", [2.0, 6.0]))

    def test_bare_ssl_errors_also_fail_at_once(self) -> None:
        opener = ScriptedOpener([ssl.SSLError("handshake failure")])
        with self.assertRaises(FetchError):
            UrllibClient("ua/1", sleep=RecordingSleep(), opener=opener).get("https://x.test/a")
        self.assertEqual(len(opener.requests), 1)

    def test_certificate_errors_fail_at_once_with_a_fix(self) -> None:
        sleep = RecordingSleep()
        failure = urllib.error.URLError(ssl.SSLCertVerificationError(1, "certificate verify failed"))
        opener = ScriptedOpener([failure, failure, failure])
        with self.assertRaises(FetchError) as caught:
            UrllibClient("ua/1", sleep=sleep, opener=opener).get("https://rss.example/feed")
        self.assertEqual((len(opener.requests), sleep.calls), (1, []))
        self.assertIn("rss.example", str(caught.exception))
        self.assertIn("SSL_CERT_FILE", str(caught.exception))

    def test_rejects_oversized_bodies_without_retrying(self) -> None:
        opener = ScriptedOpener([FakeHTTPResponse(b"x" * 11)])
        client = UrllibClient("ua/1", max_bytes=10, sleep=RecordingSleep(), opener=opener)
        with self.assertRaises(FetchError):
            client.get("https://x.test/a")
        self.assertEqual(len(opener.requests), 1)

    def test_requires_at_least_one_attempt(self) -> None:
        with self.assertRaises(ValueError):
            UrllibClient("ua/1", retries=0)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class RateLimiterTests(unittest.TestCase):
    def test_bursts_go_out_without_waiting(self) -> None:
        sleep = RecordingSleep()
        limiter = RateLimiter(per_minute=20, burst=5, sleep=sleep, clock=FakeClock())
        self.assertEqual([limiter.acquire() for _ in range(5)], [0.0] * 5)
        self.assertEqual(sleep.calls, [])

    def test_waits_once_the_burst_is_spent(self) -> None:
        sleep = RecordingSleep()
        limiter = RateLimiter(per_minute=20, burst=2, sleep=sleep, clock=FakeClock())
        limiter.acquire()
        limiter.acquire()
        self.assertEqual(limiter.acquire(), 3.0)
        self.assertEqual(sleep.calls, [3.0])

    def test_refills_with_time(self) -> None:
        clock, sleep = FakeClock(), RecordingSleep()
        limiter = RateLimiter(per_minute=60, burst=1, sleep=sleep, clock=clock)
        limiter.acquire()
        clock.now = 1.0
        self.assertEqual(limiter.acquire(), 0.0)

    def test_rejects_impossible_settings(self) -> None:
        with self.assertRaises(ValueError):
            RateLimiter(per_minute=0, burst=1)
        with self.assertRaises(ValueError):
            RateLimiter(per_minute=20, burst=0)


class JsonHelpersTests(unittest.TestCase):
    def test_response_json_rejects_invalid_bodies(self) -> None:
        with self.assertRaises(InvalidResponseError):
            Response(status=200, body=b"<html>", url="https://x.test").json()

    def test_get_json_requires_http_200(self) -> None:
        with self.assertRaises(FetchError):
            get_json(FakeClient(lambda url: status(500)), "https://x.test/a")
        raw, data = get_json(FakeClient(lambda url: ok(b'{"a": 1}')), "https://x.test/a")
        self.assertEqual((raw, data), (b'{"a": 1}', {"a": 1}))


if __name__ == "__main__":
    unittest.main()
