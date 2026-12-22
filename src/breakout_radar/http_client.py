"""HTTP access with a clear User-Agent, timeouts, a size limit and polite retries."""

import http.client
import json
import logging
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlsplit

from breakout_radar.errors import FetchError, InvalidResponseError

LOG = logging.getLogger(__name__)

Sleep = Callable[[float], None]

DEFAULT_MAX_BYTES = 10 * 1024 * 1024


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes
    url: str

    def json(self) -> Any:
        """Decode the body as UTF-8 JSON.

        Raises:
            InvalidResponseError: The body is not valid UTF-8 JSON.
        """
        try:
            return json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as err:
            raise InvalidResponseError(f"response from {self.url} is not valid JSON: {err}") from err


class HttpClient(Protocol):
    """The single HTTP operation the pipeline needs, so tests can pass a fake."""

    def get(self, url: str) -> Response: ...


class UrllibClient:
    """Standard-library HTTP client.

    Network errors, HTTP 429 and HTTP 5xx are retried with exponential backoff.
    Certificate errors fail at once, because retrying cannot fix them. Any other
    status is returned to the caller, which decides what it means.
    """

    RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

    def __init__(
        self,
        user_agent: str,
        *,
        timeout: float = 30.0,
        retries: int = 3,
        backoff: float = 2.0,
        max_bytes: int = DEFAULT_MAX_BYTES,
        sleep: Sleep = time.sleep,
        opener: Callable[..., Any] = urllib.request.urlopen,
    ) -> None:
        if retries < 1:
            raise ValueError("retries must be at least 1")
        self._headers = {
            "User-Agent": user_agent,
            "Accept": "application/json, text/plain;q=0.9, */*;q=0.1",
        }
        self._timeout = timeout
        self._retries = retries
        self._backoff = backoff
        self._max_bytes = max_bytes
        self._sleep = sleep
        self._opener = opener

    def get(self, url: str) -> Response:
        """Fetch ``url`` and return the response, retrying transient failures.

        Raises:
            FetchError: Every attempt failed, or the body exceeded the size limit.
        """
        last_error: BaseException | None = None
        for attempt in range(1, self._retries + 1):
            request = urllib.request.Request(url, headers=self._headers)
            try:
                with self._opener(request, timeout=self._timeout) as resp:
                    return Response(status=resp.status, body=self._read_limited(resp, url), url=url)
            except urllib.error.HTTPError as err:
                if err.code not in self.RETRY_STATUSES:
                    return Response(status=err.code, body=_read_error_body(err), url=url)
                last_error = err
            except (ssl.SSLError, urllib.error.URLError) as err:
                reason = err.reason if isinstance(err, urllib.error.URLError) else err
                if isinstance(reason, ssl.SSLError):
                    raise FetchError(certificate_message(url, reason)) from err
                last_error = err
            except (OSError, http.client.HTTPException) as err:
                last_error = err
            if attempt < self._retries:
                delay = self._backoff * 3 ** (attempt - 1)
                LOG.info("Retrying %s in %.0f seconds after: %s", url, delay, last_error)
                self._sleep(delay)
        raise FetchError(f"gave up on {url} after {self._retries} attempts: {last_error}")

    def _read_limited(self, resp: Any, url: str) -> bytes:
        body: bytes = resp.read(self._max_bytes + 1)
        if len(body) > self._max_bytes:
            raise FetchError(f"response from {url} is larger than {self._max_bytes} bytes")
        return body


class RateLimiter:
    """Token bucket that allows short bursts but keeps the average under a limit.

    A normal run makes two Lookup calls, which fit inside the burst and wait for
    nothing. A long run settles at the documented rate instead of a fixed pause.
    """

    def __init__(
        self,
        *,
        per_minute: float,
        burst: int,
        sleep: Sleep = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if per_minute <= 0 or burst < 1:
            raise ValueError("per_minute must be positive and burst at least 1")
        self._interval = 60.0 / per_minute
        self._capacity = float(burst)
        self._tokens = float(burst)
        self._sleep = sleep
        self._clock = clock
        self._last = clock()

    def acquire(self) -> float:
        """Take one token, waiting first if the bucket is empty, and return the seconds waited."""
        now = self._clock()
        # Never count time backwards, so a clock that did not advance during a wait cannot owe tokens.
        elapsed = max(0.0, now - self._last)
        self._tokens = min(self._capacity, self._tokens + elapsed / self._interval)
        self._last = max(now, self._last)
        waited = 0.0
        if self._tokens < 1.0:
            waited = (1.0 - self._tokens) * self._interval
            self._sleep(waited)
            self._tokens = 1.0
            self._last += waited
        self._tokens -= 1.0
        return waited


def certificate_message(url: str, reason: object) -> str:
    """Explain a TLS certificate failure in terms of its usual causes and fixes."""
    host = urlsplit(url).netloc
    return (
        f"Python could not verify the TLS certificate for {host} ({reason}). This usually means a "
        "corporate proxy re-signs HTTPS traffic or Python lacks root certificates. Point SSL_CERT_FILE "
        "at a trusted certificate bundle, or let GitHub Actions run the logger."
    )


def _read_error_body(err: urllib.error.HTTPError) -> bytes:
    try:
        return err.read() or b""
    except (OSError, ValueError, http.client.HTTPException):
        return b""


def get_json(client: HttpClient, url: str) -> tuple[bytes, Any]:
    """Return the raw body and decoded JSON for ``url``.

    Raises:
        FetchError: The status was not 200.
        InvalidResponseError: The body was not valid JSON.
    """
    response = client.get(url)
    if response.status != 200:
        raise FetchError(f"HTTP {response.status} from {url}")
    return response.body, response.json()
