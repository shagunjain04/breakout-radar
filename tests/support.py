"""Shared builders, fakes and base classes for the test suite."""

import json
import logging
import tempfile
import unittest
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from breakout_radar.config import DEFAULT_FEED_HOSTS, DEFAULT_LOOKUP_BASE, Settings
from breakout_radar.http_client import Response
from breakout_radar.models import RunReport
from breakout_radar.pipeline import run_snapshot
from breakout_radar.storage import DataLayout

FIXTURES = Path(__file__).parent / "fixtures"
RECORDED = FIXTURES / "recorded"
PRIMARY_HOST, FALLBACK_HOST = DEFAULT_FEED_HOSTS
LOOKUP_BASE = DEFAULT_LOOKUP_BASE
FIXED_NOW = datetime(2026, 12, 22, 2, 17, tzinfo=UTC)
NEXT_DAY = datetime(2026, 12, 23, 2, 17, tzinfo=UTC)
TODAY = "2026-12-22"
FREE_IDS = ("101", "102", "103")
PAID_IDS = ("201", "202", "203")
OPEN_ROBOTS = b"User-agent: *\nDisallow: /private/\n"


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def recorded_bytes(name: str) -> bytes:
    return (RECORDED / name).read_bytes()


def feed_bytes(ids: Iterable[str], *, country: str = "in") -> bytes:
    """Build a chart document with the same fields as Apple's real feed."""
    results = [
        {
            "artistName": f"Dev {app_id}",
            "id": app_id,
            "name": f'App {app_id}, "quoted"',
            "releaseDate": "2026-11-01",
            "kind": "apps",
            "artworkUrl100": f"https://example.invalid/{app_id}/100x100bb.png",
            "genres": [{"genreId": "6017", "name": "Education", "url": "https://example.invalid/g"}],
            "url": f"https://apps.apple.com/{country}/app/id{app_id}",
        }
        for app_id in ids
    ]
    feed = {"title": "Top Apps", "country": country, "updated": "Tue, 22 Dec 2026 01:55:12 +0000"}
    return json.dumps({"feed": {**feed, "results": results}}).encode("utf-8")


def lookup_item(app_id: str) -> dict[str, Any]:
    return {
        "wrapperType": "software",
        "trackId": int(app_id),
        "trackName": f"App {app_id}",
        "sellerName": f"Dev {app_id} Pvt Ltd",
        "primaryGenreName": "Education",
        "genres": ["Education", "Productivity"],
        "price": 0.0,
        "currency": "INR",
        "averageUserRating": 4.6,
        "userRatingCount": 1000 + int(app_id),
        "version": "2.3.1",
        "languageCodesISO2A": ["EN", "HI"],
        "description": "Creative text that must never be stored.",
        "releaseNotes": "Also creative text.",
        "screenshotUrls": ["https://example.invalid/s.png"],
        "trackViewUrl": f"https://apps.apple.com/in/app/id{app_id}",
    }


def lookup_bytes(ids: Iterable[str], *, missing: Iterable[str] = ()) -> bytes:
    skipped = set(missing)
    results = [lookup_item(app_id) for app_id in ids if app_id not in skipped]
    return json.dumps({"resultCount": len(results), "results": results}).encode("utf-8")


def ok(body: bytes) -> Response:
    return Response(status=200, body=body, url="")


def status(code: int) -> Response:
    return Response(status=code, body=b"", url="")


def lookup_ids(url: str) -> list[str]:
    return parse_qs(urlsplit(url).query)["id"][0].split(",")


Failure = Response | Exception


@dataclass
class FakeApple:
    """A scriptable stand-in for Apple's endpoints.

    ``failures`` maps a URL fragment to a response or exception that takes priority
    over normal behaviour. ``lookup_script`` holds responses served, in order,
    before normal Lookup answers resume.
    """

    feeds: dict[str, bytes] = field(
        default_factory=lambda: {"top-free": feed_bytes(FREE_IDS), "top-paid": feed_bytes(PAID_IDS)}
    )
    robots: dict[str, bytes] = field(default_factory=dict)
    failures: dict[str, Failure] = field(default_factory=dict)
    missing_lookup_ids: set[str] = field(default_factory=set)
    lookup_script: list[Response] = field(default_factory=list)

    def __call__(self, url: str) -> Response:
        for fragment, failure in self.failures.items():
            if fragment in url:
                if isinstance(failure, Exception):
                    raise failure
                return failure
        parts = urlsplit(url)
        if parts.path == "/robots.txt":
            return ok(self.robots.get(f"{parts.scheme}://{parts.netloc}", OPEN_ROBOTS))
        if parts.path.endswith("/apps.json"):
            chart = parts.path.split("/")[-3]
            return ok(self.feeds[chart]) if chart in self.feeds else status(404)
        if parts.path == "/lookup":
            if self.lookup_script:
                return self.lookup_script.pop(0)
            return ok(lookup_bytes(lookup_ids(url), missing=self.missing_lookup_ids))
        return status(404)


class FakeClient:
    """An HttpClient that answers from a handler and records every URL it was asked for."""

    def __init__(self, handler: Callable[[str], Response]) -> None:
        self._handler = handler
        self.calls: list[str] = []

    def get(self, url: str) -> Response:
        self.calls.append(url)
        return self._handler(url)

    def calls_to(self, fragment: str) -> list[str]:
        return [url for url in self.calls if fragment in url]


class RecordingSleep:
    """A sleep function that records requested delays instead of waiting."""

    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


class QuietTestCase(unittest.TestCase):
    """Silences log output while the tests in a class run."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        logging.disable(logging.CRITICAL)

    @classmethod
    def tearDownClass(cls) -> None:
        logging.disable(logging.NOTSET)
        super().tearDownClass()


class DataDirTestCase(QuietTestCase):
    """Gives each test an empty data directory and helpers to run the pipeline in it."""

    def setUp(self) -> None:
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.layout = DataLayout(self.tmp / "data")

    def settings(self, **overrides: Any) -> Settings:
        return Settings(**{"data_dir": self.layout.root, **overrides})

    def snapshot(
        self,
        apple: FakeApple | None = None,
        *,
        now: datetime = FIXED_NOW,
        sleep: RecordingSleep | None = None,
        **overrides: Any,
    ) -> tuple[RunReport, FakeClient]:
        client = FakeClient(apple or FakeApple())
        report = run_snapshot(
            self.settings(**overrides), client, clock=lambda: now, sleep=sleep or RecordingSleep()
        )
        return report, client

    def day_file(self, name: str, date: str = TODAY) -> Path:
        return self.layout.day_dir(date) / name

    def read_json(self, name: str, date: str = TODAY) -> Any:
        return json.loads(self.day_file(name, date).read_text(encoding="utf-8"))

    def table_lines(self, path: Path) -> list[str]:
        return path.read_text(encoding="utf-8").splitlines()

    def snapshot_of_files(self) -> dict[Path, bytes]:
        return {path: path.read_bytes() for path in self.layout.root.rglob("*") if path.is_file()}
