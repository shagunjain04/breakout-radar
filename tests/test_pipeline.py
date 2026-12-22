"""Tests for the snapshot pipeline as a whole."""

import unittest
from unittest import mock

from breakout_radar.errors import FetchError
from breakout_radar.models import ChartStatus, EnrichmentStatus
from tests.support import (
    FALLBACK_HOST,
    FREE_IDS,
    LOOKUP_BASE,
    NEXT_DAY,
    PAID_IDS,
    PRIMARY_HOST,
    DataDirTestCase,
    FakeApple,
    feed_bytes,
    lookup_ids,
    status,
)


class SnapshotTests(DataDirTestCase):
    def test_happy_path_saves_raw_bytes_tables_and_provenance(self) -> None:
        report, _ = self.snapshot()
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(self.day_file("in-top-free.json").read_bytes(), feed_bytes(FREE_IDS))
        self.assertEqual(self.day_file("in-top-paid.json").read_bytes(), feed_bytes(PAID_IDS))
        self.assertEqual(len(self.table_lines(self.layout.charts_table)), 1 + 6)
        self.assertEqual(len(self.table_lines(self.layout.metrics_table)), 1 + 6)
        manifest = self.read_json("in-manifest.json")
        self.assertEqual(manifest["charts"]["top-free"]["captured_at_utc"], "2026-12-22T02:17:00Z")
        self.assertTrue(manifest["charts"]["top-free"]["source"].startswith(PRIMARY_HOST))
        self.assertEqual(manifest["lookup"]["status"], "ok")
        self.assertEqual(report.tables.new_apps if report.tables else None, 6)
        self.assertIsNotNone(report.radar)
        self.assertTrue((self.tmp / "reports" / "2026-12-22.md").exists())
        self.assertTrue((self.layout.root / "apps.csv").exists())

    def test_second_run_same_day_makes_no_requests_and_changes_nothing(self) -> None:
        self.snapshot()
        before = self.snapshot_of_files()
        report, client = self.snapshot()
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(client.calls, [])
        self.assertEqual({o.status for o in report.charts}, {ChartStatus.ALREADY_SAVED})
        self.assertEqual(self.snapshot_of_files(), before)

    def test_catch_up_with_apps_apple_cannot_find_changes_nothing(self) -> None:
        # Regression found by the workflow simulation: this case used to commit every run.
        self.snapshot(FakeApple(missing_lookup_ids={"102"}))
        before = self.snapshot_of_files()
        report, client = self.snapshot(FakeApple(missing_lookup_ids={"102"}))
        self.assertEqual(client.calls, [])
        self.assertEqual(
            report.enrichment.status if report.enrichment else None, EnrichmentStatus.ALREADY_SAVED
        )
        self.assertEqual(self.snapshot_of_files(), before)

    def test_force_refetches_today(self) -> None:
        self.snapshot()
        _, client = self.snapshot(force=True)
        self.assertTrue(client.calls_to("/top-free/"))
        self.assertTrue(client.calls_to("/lookup?"))

    def test_fallback_host_is_recorded_in_the_manifest(self) -> None:
        self.snapshot(FakeApple(failures={f"{PRIMARY_HOST}/api/": FetchError("down")}))
        manifest = self.read_json("in-manifest.json")
        self.assertTrue(manifest["charts"]["top-paid"]["source"].startswith(FALLBACK_HOST))

    def test_partial_failure_exits_1_but_keeps_the_good_chart(self) -> None:
        report, _ = self.snapshot(FakeApple(failures={"/top-paid/": status(404)}))
        self.assertEqual(report.exit_code, 1)
        self.assertEqual(report.missing_charts, ("top-paid",))
        self.assertTrue(self.day_file("in-top-free.json").exists())
        self.assertFalse(self.day_file("in-top-paid.json").exists())

    def test_catch_up_run_fills_only_the_gap(self) -> None:
        self.snapshot(FakeApple(failures={"/top-paid/": FetchError("timeout")}))
        report, client = self.snapshot()
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(client.calls_to("/top-free/"), [])
        (call,) = client.calls_to("/lookup?")
        self.assertEqual(lookup_ids(call), list(PAID_IDS))

    def test_closed_robots_keeps_the_logger_out(self) -> None:
        closed = b"User-agent: *\nDisallow: /\n"
        apple = FakeApple(robots={PRIMARY_HOST: closed, FALLBACK_HOST: closed})
        report, client = self.snapshot(apple)
        self.assertEqual(report.exit_code, 1)
        self.assertEqual(client.calls_to("/apps.json"), [])
        self.assertFalse(self.layout.day_dir("2026-12-22").exists())

    def test_unreadable_robots_counts_as_disallowed(self) -> None:
        report, client = self.snapshot(FakeApple(failures={"/robots.txt": FetchError("unreachable")}))
        self.assertEqual(report.exit_code, 1)
        self.assertEqual(client.calls_to("/apps.json"), [])

    def test_lookup_trouble_never_costs_the_chart_snapshot(self) -> None:
        report, _ = self.snapshot(FakeApple(failures={"/lookup?": status(500)}))
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.enrichment.status if report.enrichment else None, EnrichmentStatus.PARTIAL)
        self.assertTrue(self.day_file("in-top-free.json").exists())

    def test_robots_closed_for_lookup_skips_enrichment_only(self) -> None:
        apple = FakeApple(robots={LOOKUP_BASE: b"User-agent: *\nDisallow: /lookup\n"})
        report, client = self.snapshot(apple)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(client.calls_to("/lookup?"), [])
        self.assertTrue(self.read_json("in-manifest.json")["lookup"]["status"].startswith("skipped"))

    def test_skip_enrich_leaves_lookup_alone(self) -> None:
        report, client = self.snapshot(enrich=False)
        self.assertIsNone(report.enrichment)
        self.assertEqual(client.calls_to("/lookup?"), [])

    def test_catch_up_keeps_the_morning_enrichment_summary(self) -> None:
        self.snapshot()
        self.snapshot()
        self.assertEqual(self.read_json("in-manifest.json")["lookup"]["saved"], 6)

    def test_unexpected_enrichment_error_is_contained(self) -> None:
        with mock.patch("breakout_radar.pipeline.enrich_day", side_effect=RuntimeError("bug")):
            report, _ = self.snapshot()
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.enrichment.status if report.enrichment else None, EnrichmentStatus.FAILED)
        self.assertEqual(self.read_json("in-manifest.json")["lookup"]["detail"], "bug")

    def test_rebuild_failure_fails_the_run_but_keeps_raw_files(self) -> None:
        with mock.patch("breakout_radar.pipeline.rebuild_tables", side_effect=RuntimeError("bug")):
            report, _ = self.snapshot()
        self.assertIsNone(report.tables)
        self.assertEqual(report.exit_code, 1)
        self.assertTrue(self.day_file("in-top-free.json").exists())

    def test_publishing_failure_fails_the_run_but_keeps_the_data(self) -> None:
        with mock.patch("breakout_radar.pipeline.publish", side_effect=RuntimeError("bug")):
            report, _ = self.snapshot()
        self.assertIsNone(report.radar)
        self.assertEqual(report.exit_code, 1)
        self.assertTrue(self.layout.charts_table.exists())

    def test_a_watchlist_next_to_the_data_folder_appears_in_the_report(self) -> None:
        (self.tmp / "watchlist.csv").write_text("app_id,label\n102,portfolio\n", encoding="utf-8")
        self.snapshot()
        report = (self.tmp / "reports" / "2026-12-22.md").read_text(encoding="utf-8")
        self.assertIn("## Watchlist", report)
        self.assertIn("| portfolio | Top Free | 2 |", report)

    def test_each_day_gets_its_own_snapshot(self) -> None:
        self.snapshot()
        report, client = self.snapshot(now=NEXT_DAY)
        self.assertEqual(report.date_ist, "2026-12-23")
        self.assertTrue(client.calls_to("/top-free/"))
        self.assertEqual(report.tables.new_apps if report.tables else None, 0)


if __name__ == "__main__":
    unittest.main()
