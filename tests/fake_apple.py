"""Local HTTP servers that answer like Apple's chart feed, Lookup API and robots files.

Payloads follow the field layout recorded from Apple's live feed on 22 December 2026
(see fixtures/recorded/PROVENANCE.md), so the real HTTP client, CLI and workflow can
run end to end without the internet. Three hosts run at once: a primary feed host, a
fallback feed host and a Lookup host, mirroring production.
"""

import hashlib
import http.server
import json
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Self
from urllib.parse import parse_qs, urlsplit

RECORDED = Path(__file__).parent / "fixtures" / "recorded"
ITUNES_ROBOTS = (RECORDED / "itunes_robots_2026-12-22.txt").read_bytes()
CHART_SIZE = 100
CHARTS = ("top-free", "top-paid")
FEED_ROLES = ("feed-primary", "feed-fallback")

_NAMES = ("कहानी", "Sitara", "Tara", "Dhun", "Khel", "Paisa", "Ghar", "Safar", "Swasth", "Vidya")
_GENRES = (
    ("6017", "Education"),
    ("6016", "Entertainment"),
    ("6015", "Finance"),
    ("6013", "Health & Fitness"),
    ("6024", "Shopping"),
    ("6012", "Lifestyle"),
)


def app_id(chart: str, slot: int) -> str:
    """Return a stable, realistic ten-digit App Store ID for a chart slot."""
    return str((6_600_000_000 if chart == "top-free" else 6_700_000_000) + slot)


def _seller(slot: int) -> str:
    """Most apps come from Indian companies, and every ninth from a global one."""
    base = _NAMES[slot % len(_NAMES)]
    return f"{base} Global Inc." if slot % 9 == 0 else f"{base} Labs Private Limited"


def _description(slot: int) -> str:
    """Every fifth app describes itself with AI terms, which the logger flags but never stores."""
    if slot % 5 == 0:
        return "An AI-powered coach that answers in Hindi, built on generative models."
    return "Creative text that the logger must never store."


def _name(slot: int) -> str:
    name = f"{_NAMES[slot % len(_NAMES)]} {slot:03d}"
    if slot % 7 == 0:
        name += ", Daily"
    if slot % 11 == 0:
        name = f'{name} "Pro"'
    if slot % 13 == 0:
        name += " & Friends"
    return name


def _release_date(slot: int) -> str:
    """Spread releases across years, with the newest slots released in the last few months."""
    return (datetime(2026, 12, 20) - timedelta(days=(103 - slot) * 9 + 30)).date().isoformat()


def _artwork(identifier: str) -> str:
    digest = hashlib.sha256(identifier.encode()).hexdigest()
    folder = f"{digest[:2]}/{digest[2:4]}/{digest[4:6]}"
    asset = f"{digest[:8]}-{digest[8:12]}-{digest[12:16]}-{digest[16:20]}-{digest[20:32]}"
    return f"https://is1-ssl.mzstatic.com/image/thumb/Purple221/v4/{folder}/{asset}/AppIcon-0-0-1x_U007epad-0-1-0-85-220.png/100x100bb.png"


def chart_order(day: int, size: int = CHART_SIZE) -> list[int]:
    """Return the chart's slots in rank order.

    Day 2 drops three apps, adds three new ones at ranks 5, 20 and 40, and swaps the
    apps at ranks 11 and 31, which gives later stages real movement to detect.
    """
    order = list(range(1, size + 1))
    if day >= 2:
        order = order[: size - 3]
        for position, slot in ((4, size + 1), (19, size + 2), (39, size + 3)):
            order.insert(position, slot)
        order[10], order[30] = order[30], order[10]
    return order


def india_chart(chart: str, *, day: int, served_at: datetime, size: int = CHART_SIZE) -> bytes:
    """Return an India chart document in the exact layout of Apple's real feed."""
    results = []
    for slot in chart_order(day)[:size]:
        identifier = app_id(chart, slot)
        genre_id, genre_name = _GENRES[slot % len(_GENRES)]
        genres = (
            []
            if slot % 3
            else [
                {
                    "genreId": genre_id,
                    "name": genre_name,
                    "url": f"https://itunes.apple.com/in/genre/id{genre_id}",
                }
            ]
        )
        results.append(
            {
                "artistName": _seller(slot),
                "id": identifier,
                "name": _name(slot),
                "releaseDate": _release_date(slot),
                "kind": "apps",
                "artworkUrl100": _artwork(identifier),
                "genres": genres,
                "url": f"https://apps.apple.com/in/app/app-{identifier}/id{identifier}",
            }
        )
    feed_url = f"https://rss.marketingtools.apple.com/api/v2/in/apps/{chart}/{size}/apps.json"
    feed = {
        "title": "Top Free Apps" if chart == "top-free" else "Top Paid Apps",
        "id": feed_url,
        "author": {"name": "Apple", "url": "https://www.apple.com/"},
        "links": [{"self": feed_url}],
        "copyright": "Copyright © 2026 Apple Inc. All rights reserved.",
        "country": "in",
        "icon": "https://www.apple.com/favicon.ico",
        "updated": format_datetime(served_at.astimezone(UTC).replace(microsecond=0)),
        "results": results,
    }
    return json.dumps({"feed": feed}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def lookup_record(identifier: str, *, day: int) -> dict[str, Any]:
    """Return a Lookup record with the documented field set, creative text included."""
    slot = int(identifier) % 100_000_000
    genre_id, genre_name = _GENRES[slot % len(_GENRES)]
    return {
        "isGameCenterEnabled": False,
        "features": ["iosUniversal"],
        "supportedDevices": ["iPhone15-iPhone15"],
        "advisories": [],
        "screenshotUrls": [f"https://is1-ssl.mzstatic.com/image/thumb/{identifier}/392x696bb.png"],
        "artworkUrl512": _artwork(identifier).replace("100x100", "512x512"),
        "artistViewUrl": f"https://apps.apple.com/in/developer/labs/id{identifier}?uo=4",
        "kind": "software",
        "currency": "INR",
        "releaseNotes": "Bug fixes and new stories.",
        "minimumOsVersion": "16.0",
        "description": _description(slot),
        "trackCensoredName": _name(slot),
        "languageCodesISO2A": ["EN", "HI"] if slot % 2 else ["EN", "HI", "TA", "TE"],
        "fileSizeBytes": str(50_000_000 + slot * 1_000),
        "formattedPrice": "Free",
        "contentAdvisoryRating": "4+",
        "averageUserRatingForCurrentVersion": 4.5,
        "userRatingCountForCurrentVersion": 100 + slot,
        "averageUserRating": round(3.8 + (slot % 12) / 10, 2),
        "trackViewUrl": f"https://apps.apple.com/in/app/app-{identifier}/id{identifier}?uo=4",
        "trackContentRating": "4+",
        "bundleId": f"in.example.app{slot}",
        "trackId": int(identifier),
        "trackName": _name(slot),
        "releaseDate": f"{_release_date(slot)}T07:00:00Z",
        "primaryGenreName": genre_name,
        "primaryGenreId": int(genre_id),
        "genreIds": [genre_id],
        "sellerName": _seller(slot),
        "currentVersionReleaseDate": "2026-12-18T10:12:03Z",
        "genres": [genre_name],
        "version": f"1.{slot % 10}.{day}",
        "wrapperType": "software",
        "artistId": 1_700_000_000 + slot,
        "artistName": _seller(slot),
        "price": 0.0,
        "userRatingCount": 1_000 * slot + 37 * day,
    }


@dataclass
class Behaviour:
    """Switches shared by every fake host, changed between scenarios."""

    day: int = 1
    feed_status: dict[str, int] = field(default_factory=dict)
    lookup_robots: bytes = ITUNES_ROBOTS
    missing_lookup_ids: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class Request:
    role: str
    path: str
    user_agent: str


class FakeAppleServers:
    """Starts the three fake hosts for the duration of a ``with`` block."""

    def __init__(self, behaviour: Behaviour | None = None) -> None:
        self.behaviour = behaviour or Behaviour()
        self.requests: list[Request] = []
        self._servers: dict[str, http.server.ThreadingHTTPServer] = {}

    def __enter__(self) -> Self:
        for role in (*FEED_ROLES, "lookup"):
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), self._handler(role))
            # A short poll interval lets shutdown return in milliseconds rather than half a second.
            threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
            self._servers[role] = server
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        for server in self._servers.values():
            server.shutdown()
            server.server_close()

    def origin(self, role: str) -> str:
        return f"http://127.0.0.1:{self._servers[role].server_address[1]}"

    def env(self) -> dict[str, str]:
        """Return the environment variables that point the logger at these hosts."""
        return {
            "RADAR_FEED_HOSTS": ",".join(self.origin(role) for role in FEED_ROLES),
            "RADAR_LOOKUP_BASE": self.origin("lookup"),
            "no_proxy": "127.0.0.1,localhost",
            "NO_PROXY": "127.0.0.1,localhost",
        }

    def requests_to(self, role: str | None = None, fragment: str = "") -> list[Request]:
        return [r for r in self.requests if (role is None or r.role == role) and fragment in r.path]

    def _respond(self, role: str, path: str) -> tuple[int, bytes, str]:
        parts = urlsplit(path)
        behaviour = self.behaviour
        if parts.path == "/robots.txt":
            if role == "lookup":
                return 200, behaviour.lookup_robots, "text/plain"
            return 404, b"", "text/plain"
        if role in FEED_ROLES and parts.path.endswith("/apps.json"):
            if role in behaviour.feed_status:
                return behaviour.feed_status[role], b"", "text/plain"
            segments = parts.path.split("/")
            chart, limit = segments[-3], int(segments[-2])
            body = india_chart(
                chart, day=behaviour.day, served_at=datetime.now(UTC), size=min(limit, CHART_SIZE)
            )
            return 200, body, "application/json; charset=utf-8"
        if role == "lookup" and parts.path == "/lookup":
            ids = parse_qs(parts.query)["id"][0].split(",")
            found = [
                lookup_record(i, day=behaviour.day) for i in ids if i not in behaviour.missing_lookup_ids
            ]
            body = json.dumps({"resultCount": len(found), "results": found}, ensure_ascii=False).encode(
                "utf-8"
            )
            return 200, body, "text/javascript; charset=utf-8"
        return 404, b"", "text/plain"

    def _handler(self, role: str) -> type[http.server.BaseHTTPRequestHandler]:
        servers = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                servers.requests.append(Request(role, self.path, self.headers.get("User-Agent", "")))
                code, body, kind = servers._respond(role, self.path)
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                return

        return Handler
