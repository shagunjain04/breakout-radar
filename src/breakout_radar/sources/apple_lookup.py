"""Apple's documented iTunes Lookup API, used for public app facts."""

import logging
from collections.abc import Callable, Mapping, Sequence
from typing import Any
from urllib.parse import urlencode

from breakout_radar.errors import FetchError
from breakout_radar.http_client import HttpClient, Sleep

LOG = logging.getLogger(__name__)

# Public facts kept from each record. Descriptions, release notes and screenshots
# are creative work owned by developers, so they are never stored.
LOOKUP_FIELDS = (
    "trackId",
    "trackName",
    "artistName",
    "bundleId",
    "sellerName",
    "artistId",
    "sellerUrl",
    "primaryGenreName",
    "genres",
    "price",
    "currency",
    "averageUserRating",
    "userRatingCount",
    "averageUserRatingForCurrentVersion",
    "userRatingCountForCurrentVersion",
    "version",
    "currentVersionReleaseDate",
    "releaseDate",
    "contentAdvisoryRating",
    "languageCodesISO2A",
    "fileSizeBytes",
    "minimumOsVersion",
    "trackViewUrl",
)


def lookup_url(base: str, ids: Sequence[str], country: str) -> str:
    query = urlencode({"id": ",".join(ids), "country": country}, safe=",")
    return f"{base.rstrip('/')}/lookup?{query}"


def slim_record(item: Mapping[str, Any]) -> dict[str, Any]:
    """Keep only the public facts listed in ``LOOKUP_FIELDS``."""
    return {key: item[key] for key in LOOKUP_FIELDS if key in item}


def fetch_batch(
    client: HttpClient,
    url: str,
    *,
    sleep: Sleep,
    rate_limit_wait: float,
    throttle: Callable[[], object] = lambda: None,
) -> list[dict[str, Any]]:
    """Return the records for one Lookup call.

    Apple signals rate limiting with HTTP 403, so a 403 earns one long pause and
    one retry before the batch is given up for this run.

    Raises:
        FetchError: The call failed or the response did not contain a results list.
    """
    throttle()
    response = client.get(url)
    if response.status == 403:
        LOG.warning(
            "Lookup returned HTTP 403, Apple's rate-limit signal. Waiting %.0f seconds.", rate_limit_wait
        )
        sleep(rate_limit_wait)
        throttle()
        response = client.get(url)
    if response.status != 200:
        raise FetchError(f"HTTP {response.status} from {url}")
    data = response.json()
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        raise FetchError("Lookup response has no results list")
    return [item for item in results if isinstance(item, dict)]
