"""Tests for the GitHub Actions integration."""

import logging
import unittest
from pathlib import Path
from pathlib import Path as _Path
from tempfile import TemporaryDirectory

from breakout_radar.github_actions import ActionsFormatter, publish_report, render_summary
from breakout_radar.models import (
    ChartOutcome,
    ChartStatus,
    EnrichmentOutcome,
    EnrichmentStatus,
    Pick,
    RadarSummary,
    RunReport,
    TableStats,
)


def report(**overrides: object) -> RunReport:
    values: dict[str, object] = {
        "date_ist": "2026-12-22",
        "country": "in",
        "charts": (
            ChartOutcome("top-free", ChartStatus.FETCHED, apps=100),
            ChartOutcome("top-paid", ChartStatus.FAILED),
        ),
        "enrichment": EnrichmentOutcome(EnrichmentStatus.OK, requested=100, saved=99, not_found=1),
        "tables": TableStats(
            chart_rows=100, metric_rows=99, new_apps=12, charted_apps=100, apps_with_facts=99
        ),
    }
    values.update(overrides)
    return RunReport(**values)  # type: ignore[arg-type]


WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"


class WorkflowFileTests(unittest.TestCase):
    def test_logging_checks_out_the_branch_tip_so_reruns_start_from_the_newest_data(self) -> None:
        # On 22 December 2026, a re-run of the first run checked out its original commit,
        # captured the day again and failed to push over the snapshot already on main.
        text = (WORKFLOWS / "log-charts.yml").read_text(encoding="utf-8")
        checkout = text.split("uses: actions/checkout@", 1)[1].split("- name:", 1)[0]
        self.assertIn("ref: ${{ github.ref_name }}", checkout)


class FormatterTests(unittest.TestCase):
    def format(self, level: int, message: str) -> str:
        record = logging.LogRecord("breakout_radar", level, __file__, 1, message, None, None)
        return ActionsFormatter("%(message)s").format(record)

    def test_maps_levels_to_annotations(self) -> None:
        self.assertEqual(self.format(logging.INFO, "hello"), "hello")
        self.assertEqual(self.format(logging.WARNING, "careful"), "::warning::careful")
        self.assertEqual(self.format(logging.ERROR, "broken"), "::error::broken")

    def test_escapes_newlines_and_percent_signs(self) -> None:
        self.assertEqual(self.format(logging.ERROR, "50% done\nnext"), "::error::50%25 done%0Anext")


class SummaryTests(unittest.TestCase):
    def test_lists_every_chart_and_the_enrichment_result(self) -> None:
        text = render_summary(report())
        self.assertIn("IN chart snapshot for 2026-12-22 (IST)", text)
        self.assertIn("| top-free | fetched | 100 |", text)
        self.assertIn("| top-paid | failed |  |", text)
        self.assertIn("saved facts for 99 of 100 requested apps", text)
        self.assertIn("Facts are saved for 99 of 100 apps charting today.", text)
        self.assertIn("first time in this history: 12", text)

    def test_shows_the_radar_headline_and_top_picks(self) -> None:
        picks = tuple(
            Pick(str(n), f"App {n}", "", "top-free", n, ("New to the charts",)) for n in range(1, 5)
        )
        radar = RadarSummary(
            "3 apps entered the charts for the first time.", _Path("reports/2026-12-22.md"), picks
        )
        text = render_summary(report(radar=radar))
        self.assertIn("**Radar.** 3 apps entered the charts for the first time. The full report is", text)
        self.assertIn("- App 3 (Top Free #3): New to the charts", text)
        self.assertNotIn("App 4", text)

    def test_explains_skips_and_missing_tables(self) -> None:
        skipped = EnrichmentOutcome(EnrichmentStatus.SKIPPED, detail="robots.txt disallows x")
        text = render_summary(report(enrichment=skipped, tables=None))
        self.assertIn("Enrichment status: skipped (robots.txt disallows x).", text)
        self.assertIn("could not be rebuilt", text)

    def test_omits_enrichment_when_it_was_switched_off(self) -> None:
        self.assertNotIn("Enrichment", render_summary(report(enrichment=None)))

    def test_publish_writes_summary_and_outputs(self) -> None:
        with TemporaryDirectory() as tmp:
            summary, outputs = Path(tmp, "summary.md"), Path(tmp, "outputs.txt")
            env = {"GITHUB_STEP_SUMMARY": str(summary), "GITHUB_OUTPUT": str(outputs)}
            publish_report(report(), env)
            self.assertIn("chart snapshot", summary.read_text(encoding="utf-8"))
            self.assertEqual(
                outputs.read_text(encoding="utf-8"), "date_ist=2026-12-22\nmissing_charts=top-paid\n"
            )

    def test_publish_does_nothing_outside_actions(self) -> None:
        publish_report(report(), {})


if __name__ == "__main__":
    unittest.main()
