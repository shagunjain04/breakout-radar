"""GitHub Actions integration: log annotations, the step summary and step outputs."""

import logging
import sys
from collections.abc import Mapping
from pathlib import Path

from breakout_radar.models import EnrichmentOutcome, EnrichmentStatus, RunReport
from breakout_radar.radar import chart_label

PACKAGE_LOGGER = "breakout_radar"


def _escape(message: str) -> str:
    """Escape a message so GitHub keeps a multi-line annotation in one piece."""
    return message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


class ActionsFormatter(logging.Formatter):
    """Turns warnings and errors into GitHub Actions annotations."""

    def format(self, record: logging.LogRecord) -> str:
        message = super().format(record)
        if record.levelno >= logging.ERROR:
            return f"::error::{_escape(message)}"
        if record.levelno >= logging.WARNING:
            return f"::warning::{_escape(message)}"
        return message


def configure_logging(*, in_actions: bool) -> None:
    """Send the package's logs to stdout, as annotations when running in Actions."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        ActionsFormatter("%(message)s") if in_actions else logging.Formatter("%(levelname)s %(message)s")
    )
    logger = logging.getLogger(PACKAGE_LOGGER)
    logger.handlers.clear()
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def render_summary(report: RunReport) -> str:
    """Return the Markdown that GitHub shows on the run's summary page."""
    lines = [
        f"### {report.country.upper()} chart snapshot for {report.date_ist} (IST)",
        "",
        "| Chart | Status | Apps |",
        "| --- | --- | --- |",
    ]
    lines += [
        f"| {outcome.chart} | {outcome.status} | {'' if outcome.apps is None else outcome.apps} |"
        for outcome in report.charts
    ]
    lines.append("")
    if report.enrichment is not None:
        lines.append(_describe_enrichment(report.enrichment))
    if report.radar is not None:
        lines += [
            "",
            f"**Radar.** {report.radar.headline} The full report is `{report.radar.report.as_posix()}`.",
        ]
        lines += [
            f"- {pick.name} ({chart_label(pick.chart)} #{pick.rank}): {', '.join(pick.reasons)}"
            for pick in report.radar.picks[:3]
        ]
        lines.append("")
    if report.tables is not None:
        tables = report.tables
        lines.append(
            f"Facts are saved for {tables.apps_with_facts} of {tables.charted_apps} apps charting today."
        )
        lines.append(f"Apps charting for the first time in this history: {tables.new_apps}.")
    else:
        lines.append("The CSV tables could not be rebuilt. Check the log for details.")
    return "\n".join(lines) + "\n"


def _describe_enrichment(outcome: EnrichmentOutcome) -> str:
    if outcome.status in (EnrichmentStatus.OK, EnrichmentStatus.PARTIAL):
        return (
            f"Enrichment saved facts for {outcome.saved} of {outcome.requested} requested apps, "
            f"and {outcome.not_found} were not found."
        )
    detail = f" ({outcome.detail})" if outcome.detail else ""
    return f"Enrichment status: {outcome.status}{detail}."


def publish_report(report: RunReport, env: Mapping[str, str]) -> None:
    """Write the step summary and step outputs when running inside GitHub Actions."""
    if summary_path := env.get("GITHUB_STEP_SUMMARY"):
        _append(Path(summary_path), render_summary(report))
    if output_path := env.get("GITHUB_OUTPUT"):
        missing = ",".join(report.missing_charts)
        _append(Path(output_path), f"date_ist={report.date_ist}\nmissing_charts={missing}\n")


def _append(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(text)
