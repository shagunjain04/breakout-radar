"""Tidy CSV tables, rebuilt from the raw files on every run.

Both tables share the key ``(date_ist, country, app_id)`` and format shared
concepts the same way: dates as YYYY-MM-DD, timestamps as ISO 8601 UTC, and App
Store links without tracking parameters. Rebuilding from raw keeps the tables
consistent and lets a schema change flow through the whole history. The cost grows
linearly, at roughly 73,000 chart rows a year for two charts of 100 apps.
"""

import csv
import io
import logging
import re
from collections.abc import Callable, Mapping, Sequence
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from breakout_radar.models import TableStats
from breakout_radar.signals import indian_languages, indian_private_company
from breakout_radar.sources.apple_charts import ranked_results
from breakout_radar.storage import DataLayout, atomic_write_bytes, read_json, read_json_object
from breakout_radar.timeutils import utc_stamp

LOG = logging.getLogger(__name__)

# The chart feed carries only these fields per app. Developer IDs, content ratings and
# reliable genres come from the Lookup API, so they live in the metrics table.
CHART_COLUMNS = (
    "date_ist",
    "country",
    "chart",
    "rank",
    "app_id",
    "name",
    "developer",
    "feed_genres",
    "release_date",
    "url",
    "feed_timestamp_utc",
    "captured_at_utc",
)

# Each pair maps a metrics column to the Apple Lookup field it comes from.
METRIC_FIELDS = (
    ("app_id", "trackId"),
    ("name", "trackName"),
    ("developer", "artistName"),
    ("developer_id", "artistId"),
    ("seller", "sellerName"),
    ("primary_genre", "primaryGenreName"),
    ("genres", "genres"),
    ("price", "price"),
    ("currency", "currency"),
    ("rating_count", "userRatingCount"),
    ("avg_rating", "averageUserRating"),
    ("rating_count_current_version", "userRatingCountForCurrentVersion"),
    ("avg_rating_current_version", "averageUserRatingForCurrentVersion"),
    ("version", "version"),
    ("current_version_release_date", "currentVersionReleaseDate"),
    ("release_date", "releaseDate"),
    ("languages", "languageCodesISO2A"),
    ("file_size_bytes", "fileSizeBytes"),
    ("minimum_os", "minimumOsVersion"),
    ("content_rating", "contentAdvisoryRating"),
    ("bundle_id", "bundleId"),
    ("seller_url", "sellerUrl"),
    ("url", "trackViewUrl"),
)
# Derived columns come last, so Apple's own fields stay together.
DERIVED_COLUMNS = ("indian_private_company", "indian_languages", "ai_terms")
METRIC_COLUMNS = ("date_ist", "country", *(column for column, _ in METRIC_FIELDS), *DERIVED_COLUMNS)

LIST_SEPARATOR = "|"
_DATE_PREFIX = re.compile(r"\d{4}-\d{2}-\d{2}")
_CHART_APP_ID = CHART_COLUMNS.index("app_id")
_METRIC_APP_ID = METRIC_COLUMNS.index("app_id")


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, list | tuple):
        return LIST_SEPARATOR.join(str(part) for part in value)
    return str(value)


def _iso_date(value: object) -> str:
    """Trim a date or timestamp to YYYY-MM-DD, leaving anything unrecognised as it was."""
    text = _cell(value)
    match = _DATE_PREFIX.match(text)
    return match.group(0) if match else text


def _iso_utc(value: object) -> str:
    """Convert an RFC 2822 timestamp, as Apple's feed uses, to ISO 8601 UTC."""
    text = _cell(value)
    try:
        moment = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return text
    return utc_stamp(moment) if moment.tzinfo is not None else text


def _store_url(value: object) -> str:
    """Drop query strings such as Apple's ``?uo=4`` so both tables link apps identically."""
    text = _cell(value)
    parts = urlsplit(text)
    if parts.scheme in ("http", "https") and parts.netloc:
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    return text


_FORMATTERS: dict[str, Callable[[object], str]] = {
    "release_date": _iso_date,
    "current_version_release_date": _iso_date,
    "feed_timestamp_utc": _iso_utc,
    "url": _store_url,
}


def _render(columns: Sequence[str], values: Mapping[str, object]) -> list[str]:
    return [_FORMATTERS.get(column, _cell)(values.get(column)) for column in columns]


def _genre_names(genres: object) -> list[str]:
    if not isinstance(genres, list):
        return []
    names = []
    for genre in genres:
        name = genre.get("name") if isinstance(genre, dict) else genre
        if name:
            names.append(str(name))
    return names


def chart_rows(date: str, country: str, chart: str, data: Any, captured_at: str) -> list[list[str]]:
    """Return one CSV row per usable app in a saved chart document."""
    feed = data.get("feed") if isinstance(data, dict) else None
    timestamp = feed.get("updated") if isinstance(feed, dict) else None
    return [
        _render(
            CHART_COLUMNS,
            {
                "date_ist": date,
                "country": country,
                "chart": chart,
                "rank": rank,
                "app_id": item.get("id"),
                "name": item.get("name"),
                "developer": item.get("artistName"),
                "feed_genres": _genre_names(item.get("genres")),
                "release_date": item.get("releaseDate"),
                "url": item.get("url"),
                "feed_timestamp_utc": timestamp,
                "captured_at_utc": captured_at,
            },
        )
        for rank, item in ranked_results(data)
    ]


def metric_row(date: str, country: str, record: Mapping[str, Any]) -> list[str]:
    """Return the CSV row for one saved Lookup record."""
    values: dict[str, object] = {"date_ist": date, "country": country}
    values.update({column: record.get(field) for column, field in METRIC_FIELDS})
    is_indian = indian_private_company(record.get("sellerName"), record.get("artistName"))
    values["indian_private_company"] = "yes" if is_indian else "no"
    values["indian_languages"] = list(indian_languages(record.get("languageCodesISO2A") or []))
    values["ai_terms"] = record.get("derivedAiTerms")
    return _render(METRIC_COLUMNS, values)


def write_csv(path: Path, header: Sequence[str], rows: Sequence[Sequence[str]]) -> None:
    """Write UTF-8 CSV with LF line endings, so Git diffs stay clean."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    atomic_write_bytes(path, buffer.getvalue().encode("utf-8"))


def rebuild_tables(layout: DataLayout, latest: str | None = None) -> TableStats:
    """Rebuild both CSV tables from every raw file.

    ``latest`` defaults to the newest day on disk. ``new_apps`` counts apps whose first
    appearance in the history falls on that day, and the coverage counts show how many
    of that day's charted apps also have Lookup facts.
    """
    day_dirs = layout.day_dirs()
    newest = latest or (day_dirs[-1].name if day_dirs else None)
    chart_table: list[list[str]] = []
    metric_table: list[list[str]] = []
    first_seen: dict[tuple[str, str], str] = {}
    charted_on_newest: set[tuple[str, str]] = set()
    facts_on_newest: set[tuple[str, str]] = set()
    for day_dir in day_dirs:
        date = day_dir.name
        manifests: dict[str, dict[str, Any]] = {}
        for data_file in layout.data_files(day_dir):
            if data_file.kind == "manifest":
                continue
            try:
                data = read_json(data_file.path)
            except (OSError, ValueError) as err:
                LOG.error("Skipping unreadable file %s: %s", data_file.path, err)
                continue
            country = data_file.country
            if data_file.kind == "lookup":
                records = data.get("records", []) if isinstance(data, dict) else []
                for record in (r for r in records if isinstance(r, dict)):
                    row = metric_row(date, country, record)
                    metric_table.append(row)
                    if date == newest:
                        facts_on_newest.add((country, row[_METRIC_APP_ID]))
                continue
            if country not in manifests:
                manifests[country] = read_json_object(layout.manifest_file(date, country))
            captured_at = _captured_at(manifests[country], data_file.kind)
            for row in chart_rows(date, country, data_file.kind, data, captured_at):
                chart_table.append(row)
                key = (country, row[_CHART_APP_ID])
                first_seen.setdefault(key, date)
                if date == newest:
                    charted_on_newest.add(key)
    write_csv(layout.charts_table, CHART_COLUMNS, chart_table)
    write_csv(layout.metrics_table, METRIC_COLUMNS, metric_table)
    return TableStats(
        chart_rows=len(chart_table),
        metric_rows=len(metric_table),
        new_apps=sum(1 for seen in first_seen.values() if seen == newest),
        charted_apps=len(charted_on_newest),
        apps_with_facts=len(charted_on_newest & facts_on_newest),
    )


def _captured_at(manifest: Mapping[str, Any], chart: str) -> str:
    charts = manifest.get("charts")
    entry = charts.get(chart) if isinstance(charts, dict) else None
    value = entry.get("captured_at_utc") if isinstance(entry, dict) else None
    return str(value) if value else ""
