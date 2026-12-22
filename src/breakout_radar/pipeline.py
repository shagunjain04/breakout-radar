"""Runs one snapshot from start to finish: charts, then enrichment, then tables."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from breakout_radar.config import PRODUCT_TOKEN, Settings
from breakout_radar.enrichment import enrich_day
from breakout_radar.errors import FetchError
from breakout_radar.http_client import HttpClient, Sleep
from breakout_radar.models import (
    ChartOutcome,
    ChartStatus,
    EnrichmentOutcome,
    EnrichmentStatus,
    RadarSummary,
    RunReport,
    TableStats,
)
from breakout_radar.publish import publish
from breakout_radar.robots import RobotsPolicy
from breakout_radar.sources.apple_charts import app_ids, download_chart
from breakout_radar.storage import DataLayout, Manifest, atomic_write_bytes, read_json
from breakout_radar.tables import rebuild_tables
from breakout_radar.timeutils import ist_date, utc_now, utc_stamp

LOG = logging.getLogger(__name__)

Clock = Callable[[], datetime]


@dataclass(frozen=True)
class _Run:
    """Everything the stages of one run share."""

    settings: Settings
    layout: DataLayout
    manifest: Manifest
    client: HttpClient
    robots: RobotsPolicy
    date: str
    clock: Clock
    sleep: Sleep


def run_snapshot(
    settings: Settings,
    client: HttpClient,
    *,
    clock: Clock = utc_now,
    sleep: Sleep = time.sleep,
) -> RunReport:
    """Take today's snapshot and return what happened.

    Each chart is saved at most once per IST date unless ``settings.force`` is set,
    so a second run on the same day only fills gaps.
    """
    date = ist_date(clock())
    layout = DataLayout(settings.data_dir)
    run = _Run(
        settings=settings,
        layout=layout,
        manifest=Manifest.load(layout, date, settings.country),
        client=client,
        robots=RobotsPolicy(client, PRODUCT_TOKEN),
        date=date,
        clock=clock,
        sleep=sleep,
    )
    charts = tuple(_snapshot_chart(run, chart) for chart in settings.charts)
    enrichment = _enrich(run) if settings.enrich else None
    tables = _rebuild(layout, date)
    report = RunReport(
        date_ist=date,
        country=settings.country,
        charts=charts,
        enrichment=enrichment,
        tables=tables,
        radar=_publish(settings, layout, date) if tables is not None else None,
    )
    if report.missing_charts:
        LOG.error(
            "Missing %s for %s. The catch-up run will try again.", ", ".join(report.missing_charts), date
        )
    return report


def _snapshot_chart(run: _Run, chart: str) -> ChartOutcome:
    settings = run.settings
    path = run.layout.chart_file(run.date, settings.country, chart)
    if path.exists() and not settings.force:
        LOG.info("%s for %s is already saved, so it was skipped.", chart, run.date)
        apps = run.manifest.chart_entry(chart).get("apps")
        return ChartOutcome(chart, ChartStatus.ALREADY_SAVED, apps=apps if isinstance(apps, int) else None)
    try:
        download = download_chart(
            run.client, run.robots, settings.feed_hosts, settings.country, chart, settings.limit
        )
    except FetchError as err:
        LOG.error("Could not log %s: %s", chart, err)
        return ChartOutcome(chart, ChartStatus.FAILED)
    atomic_write_bytes(path, download.raw)
    run.manifest.record_chart(
        chart, source=download.source, captured_at=utc_stamp(run.clock()), apps=download.apps
    )
    LOG.info("Saved %s with %d apps from %s.", chart, download.apps, download.source)
    return ChartOutcome(chart, ChartStatus.FETCHED, apps=download.apps, source=download.source)


def _enrich(run: _Run) -> EnrichmentOutcome:
    # Enrichment is optional, so no failure inside it may cost the chart snapshot.
    try:
        ids = _saved_app_ids(run)
        if ids:
            outcome = enrich_day(
                client=run.client,
                robots=run.robots,
                settings=run.settings,
                lookup_file=run.layout.lookup_file(run.date, run.settings.country),
                date=run.date,
                ids=ids,
                sleep=run.sleep,
                captured_at=utc_stamp(run.clock()),
            )
        else:
            outcome = EnrichmentOutcome(EnrichmentStatus.SKIPPED, detail="no charts are saved for today")
    except Exception as err:  # noqa: BLE001
        LOG.warning("Enrichment failed and was skipped: %s", err)
        outcome = EnrichmentOutcome(EnrichmentStatus.FAILED, detail=str(err))
    keeps_earlier_summary = outcome.status is EnrichmentStatus.ALREADY_SAVED and run.manifest.has_enrichment
    if run.layout.day_dir(run.date).exists() and not keeps_earlier_summary:
        run.manifest.record_enrichment(outcome.as_dict())
    return outcome


def _saved_app_ids(run: _Run) -> list[str]:
    """Return the unique app IDs saved today, in chart and rank order."""
    unique: dict[str, None] = {}
    for chart in run.settings.charts:
        path = run.layout.chart_file(run.date, run.settings.country, chart)
        if path.exists():
            unique.update(dict.fromkeys(app_ids(read_json(path))))
    return list(unique)


def _publish(settings: Settings, layout: DataLayout, date: str) -> RadarSummary | None:
    # A reporting bug must fail the run loudly, but the data is already safe on disk.
    try:
        return publish(layout, settings.reports_path, settings.country, date, settings.watchlist_path)
    except Exception:
        LOG.exception("Could not publish the radar reports.")
        return None


def _rebuild(layout: DataLayout, date: str) -> TableStats | None:
    # A rebuild bug must fail the run loudly, but the raw snapshot is already safe on disk.
    try:
        return rebuild_tables(layout, latest=date)
    except Exception:
        LOG.exception("Could not rebuild the CSV tables.")
        return None
