"""Apple's public marketing-tools chart feed."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from breakout_radar.errors import FetchError, InvalidResponseError
from breakout_radar.http_client import HttpClient, get_json
from breakout_radar.robots import RobotsPolicy, RobotsVerdict

LOG = logging.getLogger(__name__)

FEED_PATH = "/api/v2/{country}/apps/{chart}/{limit}/apps.json"

# A few unusable entries should not cost a day of history, but many suggest a broken response.
MAX_INVALID_SHARE = 0.1


@dataclass(frozen=True)
class ChartDownload:
    raw: bytes
    source: str
    apps: int


def chart_url(host: str, country: str, chart: str, limit: int) -> str:
    return host.rstrip("/") + FEED_PATH.format(country=country, chart=chart, limit=limit)


def _raw_results(data: Any) -> list[Any]:
    feed = data.get("feed") if isinstance(data, dict) else None
    results = feed.get("results") if isinstance(feed, dict) else None
    return results if isinstance(results, list) else []


def ranked_results(data: Any) -> list[tuple[int, dict[str, Any]]]:
    """Return ``(rank, entry)`` pairs for usable entries.

    The rank is the entry's position in Apple's list, so skipping an unusable entry
    never shifts the ranks of the apps after it.
    """
    return [
        (rank, item)
        for rank, item in enumerate(_raw_results(data), start=1)
        if isinstance(item, dict) and item.get("id")
    ]


def app_ids(data: Any) -> list[str]:
    """Return the app IDs in a feed document, in rank order."""
    return [str(item["id"]) for _, item in ranked_results(data)]


def validate_feed(data: Any, country: str) -> list[tuple[int, dict[str, Any]]]:
    """Return the usable ranked entries if the document is a chart for ``country``.

    Raises:
        InvalidResponseError: The document is not a chart for ``country``, or too many
            of its entries lack an app ID to trust it.
    """
    if not isinstance(data, dict) or not isinstance(data.get("feed"), dict):
        raise InvalidResponseError("feed JSON has no 'feed' object")
    total = len(_raw_results(data))
    if not total:
        raise InvalidResponseError("feed has no results")
    entries = ranked_results(data)
    invalid = total - len(entries)
    if not entries or invalid > MAX_INVALID_SHARE * total:
        raise InvalidResponseError(
            f"{invalid} of {total} feed entries have no app ID, so the feed looks broken"
        )
    served = str(data["feed"].get("country") or "").lower()
    if served and served != country:
        raise InvalidResponseError(f"feed is for storefront '{served}', expected '{country}'")
    if invalid:
        LOG.warning("Skipping %d of %d feed entries that have no app ID.", invalid, total)
    return entries


def download_chart(
    client: HttpClient,
    robots: RobotsPolicy,
    hosts: Sequence[str],
    country: str,
    chart: str,
    limit: int,
) -> ChartDownload:
    """Download one chart, trying each host in order until one succeeds.

    Raises:
        FetchError: No host was allowed and able to serve a valid chart.
    """
    errors: list[str] = []
    for host in hosts:
        url = chart_url(host, country, chart, limit)
        verdict = robots.check(url)
        if verdict is not RobotsVerdict.ALLOWED:
            errors.append(verdict.explain(url))
            continue
        try:
            raw, data = get_json(client, url)
            entries = validate_feed(data, country)
        except FetchError as err:
            errors.append(str(err))
            continue
        _warn_about_shape(chart, entries, limit)
        return ChartDownload(raw=raw, source=url, apps=len(entries))
    raise FetchError(" | ".join(errors) or "no feed hosts configured")


def _warn_about_shape(chart: str, entries: list[tuple[int, dict[str, Any]]], limit: int) -> None:
    if len(entries) < limit:
        LOG.warning("%s returned %d of %d apps.", chart, len(entries), limit)
    ids = [str(item["id"]) for _, item in entries]
    duplicates = len(ids) - len(set(ids))
    if duplicates:
        LOG.warning("%s lists %d app IDs more than once.", chart, duplicates)
