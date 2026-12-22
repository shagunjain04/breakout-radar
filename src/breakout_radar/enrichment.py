"""Adds public app facts for today's charted apps, fetching only what is missing."""

import logging
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from breakout_radar.config import Settings
from breakout_radar.errors import FetchError
from breakout_radar.http_client import HttpClient, RateLimiter, Sleep
from breakout_radar.models import EnrichmentOutcome, EnrichmentStatus
from breakout_radar.robots import RobotsPolicy, RobotsVerdict
from breakout_radar.signals import ai_terms
from breakout_radar.sources import apple_lookup
from breakout_radar.storage import atomic_write_json, read_json_object

LOG = logging.getLogger(__name__)

DERIVED_AI_TERMS = "derivedAiTerms"


def enrich_day(
    *,
    client: HttpClient,
    robots: RobotsPolicy,
    settings: Settings,
    lookup_file: Path,
    date: str,
    ids: Sequence[str],
    sleep: Sleep,
    captured_at: str,
) -> EnrichmentOutcome:
    """Save Lookup facts for ``ids``, skipping apps already settled for ``date``.

    An app is settled once Apple has either returned it or answered without it. A
    second run on the same day only requests unsettled apps, so it makes no requests
    and rewrites nothing when the first run finished cleanly.
    """
    records, earlier_not_found = _load_existing(lookup_file, force=settings.force)
    todo = [app_id for app_id in ids if app_id not in records and app_id not in earlier_not_found]
    if not todo:
        return EnrichmentOutcome(EnrichmentStatus.ALREADY_SAVED, records_total=len(records))

    probe = apple_lookup.lookup_url(settings.lookup_base, todo[:1], settings.country)
    if robots.check(probe) is not RobotsVerdict.ALLOWED:
        reason = robots.explain(probe)
        LOG.warning("Skipping enrichment because %s.", reason)
        return EnrichmentOutcome(EnrichmentStatus.SKIPPED, detail=reason)

    limiter = RateLimiter(
        per_minute=settings.lookup_calls_per_minute, burst=settings.lookup_burst, sleep=sleep
    )
    answered: set[str] = set()
    newly_saved: set[str] = set()
    failed_batches = 0
    for number, batch in enumerate(_chunked(todo, settings.lookup_batch_size), start=1):
        url = apple_lookup.lookup_url(settings.lookup_base, batch, settings.country)
        try:
            items = apple_lookup.fetch_batch(
                client,
                url,
                sleep=sleep,
                rate_limit_wait=settings.rate_limit_wait_seconds,
                throttle=limiter.acquire,
            )
        except FetchError as err:
            failed_batches += 1
            LOG.warning("Lookup batch %d failed and will be retried on the next run: %s", number, err)
            continue
        answered.update(batch)
        wanted = set(batch)
        for item in items:
            app_id = str(item.get("trackId"))
            if app_id in wanted:
                record = apple_lookup.slim_record(item)
                # A derived fact, kept so the description itself never needs storing.
                record[DERIVED_AI_TERMS] = list(ai_terms(item.get("trackName"), item.get("description")))
                records[app_id] = record
                newly_saved.add(app_id)

    not_found = [app_id for app_id in todo if app_id in answered and app_id not in records]
    carried = {app_id for app_id in earlier_not_found if app_id not in answered and app_id not in records}
    day_records = [records[app_id] for app_id in ids if app_id in records]
    if newly_saved or not_found:
        atomic_write_json(
            lookup_file,
            {
                "date_ist": date,
                "country": settings.country,
                "captured_at_utc": captured_at,
                "records": day_records,
                "not_found": sorted(set(not_found) | carried),
            },
        )
    return EnrichmentOutcome(
        EnrichmentStatus.PARTIAL if failed_batches else EnrichmentStatus.OK,
        requested=len(todo),
        saved=len(newly_saved),
        not_found=len(not_found),
        failed_batches=failed_batches,
        records_total=len(day_records),
    )


def _load_existing(lookup_file: Path, *, force: bool) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """Return records already saved today, keyed by app ID, and the IDs Apple could not find."""
    if force:
        return {}, set()
    saved = read_json_object(lookup_file)
    records = {
        str(record["trackId"]): record
        for record in saved.get("records", [])
        if isinstance(record, dict) and record.get("trackId") is not None
    }
    return records, {str(app_id) for app_id in saved.get("not_found", [])}


def _chunked(items: Sequence[str], size: int) -> Iterator[Sequence[str]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]
