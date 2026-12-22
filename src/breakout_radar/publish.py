"""Publishes the radar as a browsable repository: daily reports, an index and an app registry.

GitHub renders the Markdown reports as pages and the registry CSV as a searchable
table, so the repository itself becomes the radar, readable on a phone, with no
hosting to run. Every file is rebuilt from the tables on each run, so a change in
the logic flows through the whole history.
"""

import csv
import datetime as dt
import os
import re
from collections.abc import Sequence
from pathlib import Path

from breakout_radar.models import RadarSummary
from breakout_radar.radar import (
    DROP_MAX_RANK,
    MIN_CLIMB,
    MIN_FALL,
    REGISTRY_COLUMNS,
    History,
    Move,
    Profile,
    RadarDay,
    RatingGrowth,
    WatchItem,
    analyse,
    chart_label,
    registry,
)
from breakout_radar.signals import EMERGING_MAX_RATINGS, EMERGING_MIN_RATINGS, describe_age
from breakout_radar.storage import DataLayout, atomic_write_bytes
from breakout_radar.tables import write_csv

REPORT_NAME = re.compile(r"\d{4}-\d{2}-\d{2}\.md")
COUNTRY_NAMES = {"in": "India", "id": "Indonesia", "sg": "Singapore", "gb": "UK", "us": "US"}
_MARKDOWN_SPECIAL = re.compile(r"([\\`*_\[\]<>|#])")
FOOTER = (
    "These signals come from public chart positions and Apple's app facts. "
    "They point at apps worth a look, not at verdicts."
)


def read_table(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def read_watchlist(path: Path | None) -> dict[str, str]:
    """Read an optional watchlist.csv with app_id and label columns, ignoring unusable rows."""
    if path is None or not path.exists():
        return {}
    return {
        row["app_id"].strip(): (row.get("label") or "watching").strip()
        for row in read_table(path)
        if (row.get("app_id") or "").strip().isdigit()
    }


def publish(
    layout: DataLayout,
    reports_dir: Path,
    country: str,
    latest: str | None = None,
    watchlist: Path | None = None,
) -> RadarSummary:
    """Rebuild every report, the index and the registry, and summarise the latest day.

    ``latest`` defaults to the newest day in the history.
    """
    charts, metrics = read_table(layout.charts_table), read_table(layout.metrics_table)
    history = History(charts, metrics, country, read_watchlist(watchlist))
    newest = history.dates[-1] if history.dates else ""
    latest = latest or newest
    days = [analyse(history, date) for date in history.dates]
    reports_dir.mkdir(parents=True, exist_ok=True)
    keep = {f"{day.date}.md" for day in days}
    for stale in reports_dir.iterdir():
        if REPORT_NAME.fullmatch(stale.name) and stale.name not in keep:
            stale.unlink()
    for day in days:
        _write(reports_dir / f"{day.date}.md", render_day(day, layout.root, reports_dir))
    _write(reports_dir / "README.md", render_index(days, layout.root, reports_dir))
    # On a day without data, such as an outage, the registry keeps describing the newest capture,
    # so it never claims that every app left the charts.
    reference = latest if latest in history.dates else newest
    write_csv(layout.root / "apps.csv", REGISTRY_COLUMNS, registry(history, reference))
    latest_day = next((day for day in days if day.date == latest), None)
    if latest_day is None:
        return RadarSummary("No charts are saved for today yet.", reports_dir / "README.md", ())
    return RadarSummary(latest_day.headline, reports_dir / f"{latest}.md", latest_day.picks)


def _write(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def long_date(date: str) -> str:
    """Write YYYY-MM-DD as, for example, 2 December 2026, leaving anything else as it was."""
    try:
        day = dt.date.fromisoformat(date[:10])
    except ValueError:
        return date
    return f"{day.day} {day:%B %Y}"


def country_name(code: str) -> str:
    return COUNTRY_NAMES.get(code, code.upper())


def md(text: str) -> str:
    """Escape text for a Markdown table cell."""
    return _MARKDOWN_SPECIAL.sub(r"\\\1", text.replace("\n", " "))


def link(name: str, url: str) -> str:
    return f"[{md(name)}]({url})" if url.startswith(("https://", "http://")) else md(name)


def _relative(target: Path, start: Path) -> str:
    """Return a forward-slash link from ``start`` to ``target``, as Markdown expects."""
    return Path(os.path.relpath(target, start)).as_posix()


def _table(header: Sequence[str], rows: Sequence[Sequence[str]], empty: str) -> list[str]:
    if not rows:
        return [empty, ""]
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return [*lines, ""]


def _change(move: Move) -> str:
    return _describe_change(move.change)


def _describe_change(change: int | None, is_new: bool = False) -> str:
    if is_new:
        return "new"
    if change is None:
        return ""
    if change == 0:
        return "same"
    return f"up {change}" if change > 0 else f"down {-change}"


def _count_text(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _landscape_row(profile: Profile) -> list[str]:
    move = profile.move
    released = f"{describe_age(profile.age_days)} ago" if profile.age_days is not None else ""
    ratings = f"{profile.ratings:,}" if profile.ratings is not None else ""
    return [
        link(move.name, move.url),
        chart_label(move.chart),
        str(move.rank),
        _describe_change(move.change, profile.is_new),
        md(profile.genre),
        released,
        ratings,
        md(", ".join(profile.signals())),
    ]


def _watch_row(item: WatchItem) -> list[str]:
    where = str(item.rank) if item.rank is not None else f"off the charts since {long_date(item.last_seen)}"
    return [
        link(item.name, item.url),
        md(item.label),
        chart_label(item.chart),
        where,
        _describe_change(item.change),
    ]


def _growth(growth: RatingGrowth) -> str:
    return f"plus {growth.change:,} ({growth.share:.0%})"


def render_day(day: RadarDay, data_root: Path, reports_dir: Path) -> str:
    """Return the Markdown report for one day."""
    registry_link = _relative(data_root / "apps.csv", reports_dir)
    lines = [f"# Breakout radar, {long_date(day.date)}", "", day.headline, ""]
    if day.previous_date:
        country, today, before = country_name(day.country), long_date(day.date), long_date(day.previous_date)
        lines.append(
            f"Movement compares the {country} charts of {today} with those of {before}. "
            f"Every app also appears in the [app registry]({registry_link})."
        )
    else:
        lines.append(f"Every app also appears in the [app registry]({registry_link}).")
    rule = (
        "Young apps from Indian private companies on today's charts. Emerging apps, which are under "
        f"two years old with {EMERGING_MIN_RATINGS:,} to {EMERGING_MAX_RATINGS:,} ratings, come first, "
        "followed by very early apps on Top Free with fewer ratings."
        if day.previous_date is None
        else "Indian private companies with momentum, with emerging apps first and very early apps next."
    )
    lines += ["", "## Worth a look", "", rule, ""]
    lines += _table(
        ("App", "Chart", "Rank", "Why"),
        [
            [link(p.name, p.url), chart_label(p.chart), str(p.rank), md(", ".join(p.reasons))]
            for p in day.picks
        ],
        "No app met the bar today.",
    )
    if day.watchlist:
        lines += ["## Watchlist", ""]
        lines += _table(
            ("App", "Label", "Chart", "Rank", "Change"), [_watch_row(i) for i in day.watchlist], ""
        )
    shown, total = len(day.indian_companies), day.indian_company_count
    remainder = f", the top {shown} shown here and the rest in the registry." if total > shown else "."
    lines += ["## Indian private companies on the charts", ""]
    lines += [f"{_count_text(total, 'app')} today{remainder} Each app appears once, at its best rank.", ""]
    lines += _table(
        ("App", "Chart", "Rank", "Change", "Genre", "Released", "Ratings", "Signals"),
        [_landscape_row(profile) for profile in day.indian_companies],
        "No Indian private company is on the charts today.",
    )
    if day.previous_date:
        lines += ["## New to the charts", ""]
        lines += _table(
            ("App", "Developer", "Chart", "Rank", "Released"),
            [
                [
                    link(m.name, m.url),
                    md(m.developer),
                    chart_label(m.chart),
                    str(m.rank),
                    long_date(m.release_date),
                ]
                for m in day.new_entrants
            ],
            "No app charted for the first time today.",
        )
        lines += [
            "## Climbed fast",
            "",
            f"Apps whose rank at least halved and gained {MIN_CLIMB} places since the last capture, "
            "because smaller moves happen within hours.",
            "",
        ]
        lines += _table(
            ("App", "Chart", "Rank", "Change"),
            [[link(m.name, m.url), chart_label(m.chart), str(m.rank), _change(m)] for m in day.climbers],
            "No app climbed that far today.",
        )
        lines += [
            "## Fell fast",
            "",
            f"Apps whose rank at least doubled and lost {MIN_FALL} places since the last capture.",
            "",
        ]
        lines += _table(
            ("App", "Chart", "Rank", "Change"),
            [[link(m.name, m.url), chart_label(m.chart), str(m.rank), _change(m)] for m in day.fallers],
            "No app fell that far today.",
        )
        lines += ["## Back on the charts", ""]
        lines += _table(
            ("App", "Chart", "Rank"),
            [[link(m.name, m.url), chart_label(m.chart), str(m.rank)] for m in day.returning],
            "No app returned today.",
        )
        lines += [
            "## Dropped off the charts",
            "",
            f"Apps that left from the top {DROP_MAX_RANK}, because exits from lower ranks "
            "happen within hours.",
            "",
        ]
        lines += _table(
            ("App", "Chart", "Last rank"),
            [[link(m.name, m.url), chart_label(m.chart), str(m.previous_rank)] for m in day.dropped],
            "No app dropped off today.",
        )
        lines += ["## Fastest rating growth", ""]
        lines += _table(
            ("App", "Ratings", "Change"),
            [[link(g.name, g.url), f"{g.ratings:,}", _growth(g)] for g in day.rating_growth],
            "No rating growth to compare yet.",
        )
    lines += ["---", "", FOOTER, ""]
    return "\n".join(lines)


def render_index(days: Sequence[RadarDay], data_root: Path, reports_dir: Path) -> str:
    """Return the Markdown index of every report, newest first."""
    registry_link = _relative(data_root / "apps.csv", reports_dir)
    lines = [
        "# Breakout radar reports",
        "",
        "Each report compares one day's App Store charts with the previous capture, newest first. "
        f"The [app registry]({registry_link}) lists every app the radar has seen.",
        "",
    ]
    lines += _table(
        ("Date", "Headline"),
        [[f"[{long_date(day.date)}]({day.date}.md)", md(day.headline)] for day in reversed(days)],
        "No reports yet. The first one appears after the first capture.",
    )
    return "\n".join(lines)
