"""Tests for the CSV tables and their rebuild."""

import json
import unittest

from breakout_radar.storage import atomic_write_bytes, atomic_write_json
from breakout_radar.tables import (
    CHART_COLUMNS,
    METRIC_COLUMNS,
    chart_rows,
    metric_row,
    rebuild_tables,
)
from tests.support import TODAY, DataDirTestCase, feed_bytes, fixture_bytes, lookup_bytes, recorded_bytes

EXPECTED_CHART_COLUMNS = (
    "date_ist,country,chart,rank,app_id,name,developer,feed_genres,release_date,url,"
    "feed_timestamp_utc,captured_at_utc"
)
EXPECTED_METRIC_COLUMNS = (
    "date_ist,country,app_id,name,developer,developer_id,seller,primary_genre,genres,price,currency,"
    "rating_count,avg_rating,rating_count_current_version,avg_rating_current_version,version,"
    "current_version_release_date,release_date,languages,file_size_bytes,minimum_os,"
    "content_rating,bundle_id,seller_url,url,indian_private_company,indian_languages,ai_terms"
)


def as_dict(columns: tuple[str, ...], row: list[str]) -> dict[str, str]:
    return dict(zip(columns, row, strict=True))


class SchemaTests(unittest.TestCase):
    def test_column_order_is_locked(self) -> None:
        # Downstream stages read these tables, so a column change must be deliberate.
        self.assertEqual(",".join(CHART_COLUMNS), EXPECTED_CHART_COLUMNS)
        self.assertEqual(",".join(METRIC_COLUMNS), EXPECTED_METRIC_COLUMNS)

    def test_tables_share_a_join_key(self) -> None:
        for key in ("date_ist", "country", "app_id"):
            self.assertIn(key, CHART_COLUMNS)
            self.assertIn(key, METRIC_COLUMNS)


class RecordedFeedTests(unittest.TestCase):
    """Contract tests against Apple's real feed, recorded on 22 December 2026."""

    def setUp(self) -> None:
        data = json.loads(recorded_bytes("apple_gb_top_free_2026-12-22.json"))
        self.rows = [
            as_dict(CHART_COLUMNS, row)
            for row in chart_rows(TODAY, "gb", "top-free", data, "2026-12-22T05:49:10Z")
        ]

    def test_every_column_except_feed_genres_is_filled(self) -> None:
        for column in CHART_COLUMNS:
            if column == "feed_genres":
                continue
            with self.subTest(column=column):
                self.assertTrue(all(row[column] for row in self.rows))

    def test_feed_genres_are_often_empty_in_real_data(self) -> None:
        self.assertEqual(sum(1 for row in self.rows if not row["feed_genres"]), 10)

    def test_formats_line_up_with_the_capture_time(self) -> None:
        self.assertEqual(self.rows[0]["feed_timestamp_utc"], "2026-12-22T05:49:00Z")
        self.assertEqual(self.rows[0]["release_date"], "2026-11-23")
        self.assertEqual(self.rows[0]["url"], "https://apps.apple.com/gb/app/muse-from-meta/id6760173601")

    def test_names_keep_their_punctuation(self) -> None:
        names = {row["name"] for row in self.rows}
        self.assertIn("M&S - Fashion, Food & Homeware", names)
        self.assertIn("Revolut \u2014 Mobile Finance", names)
        self.assertIn("McDonald\u2019s U.K.", names)


class RowTests(unittest.TestCase):
    def test_chart_rows_follow_the_feed(self) -> None:
        data = json.loads(fixture_bytes("apple_top_free_in.json"))
        rows = [as_dict(CHART_COLUMNS, r) for r in chart_rows(TODAY, "in", "top-free", data, "")]
        self.assertEqual([row["rank"] for row in rows], ["1", "2", "3"])
        self.assertEqual(rows[1]["name"], "कहानी: Audio Shows, Daily")
        self.assertEqual(rows[1]["feed_genres"], "Entertainment|Music")
        self.assertEqual(rows[2]["feed_genres"], "")

    def test_skipped_entries_keep_the_ranks_of_later_apps(self) -> None:
        data = {"feed": {"results": [{"id": "1"}, {"name": "no id"}, "junk", {"id": "4"}]}}
        rows = [as_dict(CHART_COLUMNS, r) for r in chart_rows(TODAY, "in", "top-free", data, "")]
        self.assertEqual([(row["rank"], row["app_id"]) for row in rows], [("1", "1"), ("4", "4")])

    def test_genres_in_unexpected_shapes_are_tolerated(self) -> None:
        data = {
            "feed": {
                "results": [
                    {"id": "1", "genres": "Education"},
                    {"id": "2", "genres": [{"name": ""}, "Music"]},
                ]
            }
        }
        rows = [as_dict(CHART_COLUMNS, r) for r in chart_rows(TODAY, "in", "top-free", data, "")]
        self.assertEqual([row["feed_genres"] for row in rows], ["", "Music"])

    def test_unparseable_values_are_kept_rather_than_dropped(self) -> None:
        data = {
            "feed": {
                "updated": "sometime",
                "results": [{"id": "1", "releaseDate": "soon", "url": "app://x?y=1"}],
            }
        }
        row = as_dict(CHART_COLUMNS, chart_rows(TODAY, "in", "top-free", data, "")[0])
        self.assertEqual(
            (row["feed_timestamp_utc"], row["release_date"], row["url"]), ("sometime", "soon", "app://x?y=1")
        )

    def test_timestamps_without_a_zone_are_kept_as_given(self) -> None:
        data = {"feed": {"updated": "Tue, 22 Dec 2026 05:49:00 -0000", "results": [{"id": "1"}]}}
        row = as_dict(CHART_COLUMNS, chart_rows(TODAY, "in", "top-free", data, "")[0])
        self.assertEqual(row["feed_timestamp_utc"], "Tue, 22 Dec 2026 05:49:00 -0000")

    def test_metric_row_aligns_with_the_chart_row(self) -> None:
        item = json.loads(fixture_bytes("apple_lookup_in.json"))["results"][0]
        row = as_dict(METRIC_COLUMNS, metric_row(TODAY, "in", item))
        self.assertEqual((row["date_ist"], row["country"], row["app_id"]), (TODAY, "in", "6501000001"))
        self.assertEqual(row["developer"], "Sitara Labs Private Limited")
        self.assertEqual(
            (row["release_date"], row["current_version_release_date"]), ("2026-10-04", "2026-12-18")
        )
        self.assertEqual(row["url"], "https://apps.apple.com/in/app/sitara-learn-hindi-stories/id6501000001")
        self.assertEqual(row["seller_url"], "https://sitara.example")

    def test_derived_columns_flag_indian_companies_languages_and_ai(self) -> None:
        record = {
            "trackId": 1,
            "sellerName": "Sitara Labs Private Limited",
            "languageCodesISO2A": ["EN", "TA", "HI"],
            "derivedAiTerms": ["AI", "generative"],
        }
        row = as_dict(METRIC_COLUMNS, metric_row(TODAY, "in", record))
        self.assertEqual(
            (row["indian_private_company"], row["indian_languages"], row["ai_terms"]),
            ("yes", "HI|TA", "AI|generative"),
        )
        listed = as_dict(
            METRIC_COLUMNS, metric_row(TODAY, "in", {"trackId": 2, "sellerName": "PHONEPE LIMITED"})
        )
        self.assertEqual(
            (listed["indian_private_company"], listed["indian_languages"], listed["ai_terms"]), ("no", "", "")
        )

    def test_metric_row_fills_missing_fields_with_blanks(self) -> None:
        item = json.loads(fixture_bytes("apple_lookup_in.json"))["results"][1]
        row = as_dict(METRIC_COLUMNS, metric_row(TODAY, "in", item))
        self.assertEqual(row["avg_rating"], "")
        self.assertEqual(row["rating_count"], "0")
        self.assertEqual(row["languages"], "EN|HI|TA")


class RebuildTests(DataDirTestCase):
    def save_chart(self, date: str, ids: tuple[str, ...], chart: str = "top-free") -> None:
        atomic_write_bytes(self.layout.chart_file(date, "in", chart), feed_bytes(ids))

    def save_lookup(self, date: str, ids: tuple[str, ...]) -> None:
        records = json.loads(lookup_bytes(ids))["results"]
        atomic_write_json(self.layout.lookup_file(date, "in"), {"records": records})

    def test_rebuild_is_deterministic_quoted_and_uses_lf(self) -> None:
        self.save_chart(TODAY, ("101", "102"))
        rebuild_tables(self.layout)
        first = self.layout.charts_table.read_bytes()
        rebuild_tables(self.layout)
        self.assertEqual(self.layout.charts_table.read_bytes(), first)
        self.assertNotIn(b"\r\n", first)
        self.assertIn('"App 101, ""quoted"""', first.decode("utf-8"))

    def test_new_apps_count_first_appearances_on_the_latest_day(self) -> None:
        self.save_chart("2026-12-22", ("101", "102"))
        self.save_chart("2026-12-23", ("102", "104"))
        self.assertEqual(rebuild_tables(self.layout).new_apps, 1)
        self.assertEqual(rebuild_tables(self.layout, latest="2026-12-22").new_apps, 2)

    def test_coverage_counts_charted_apps_with_facts_on_the_latest_day(self) -> None:
        self.save_chart(TODAY, ("101", "102", "103"))
        self.save_chart(TODAY, ("103", "201"), chart="top-paid")
        self.save_lookup(TODAY, ("101", "103", "999"))
        stats = rebuild_tables(self.layout)
        self.assertEqual((stats.charted_apps, stats.apps_with_facts), (4, 2))

    def test_metrics_rows_carry_their_country(self) -> None:
        self.save_lookup(TODAY, ("101",))
        rebuild_tables(self.layout)
        self.assertTrue(self.table_lines(self.layout.metrics_table)[1].startswith(f"{TODAY},in,101,"))

    def test_capture_time_comes_from_the_manifest(self) -> None:
        self.save_chart(TODAY, ("101",))
        manifest = {"charts": {"top-free": {"captured_at_utc": "2026-12-22T02:17:00Z"}}}
        atomic_write_json(self.layout.manifest_file(TODAY, "in"), manifest)
        rebuild_tables(self.layout)
        self.assertTrue(self.table_lines(self.layout.charts_table)[1].endswith(",2026-12-22T02:17:00Z"))

    def test_unreadable_files_are_skipped(self) -> None:
        self.save_chart(TODAY, ("101",))
        broken = self.layout.chart_file(TODAY, "in", "top-paid")
        broken.write_text("{broken", encoding="utf-8")
        self.assertEqual(rebuild_tables(self.layout).chart_rows, 1)

    def test_ignores_temporary_and_foreign_files(self) -> None:
        self.save_chart(TODAY, ("101",))
        day = self.layout.day_dir(TODAY)
        (day / "in-top-free.json.tmp").write_text("{}", encoding="utf-8")
        (day / "notes.txt").write_text("hello", encoding="utf-8")
        (self.layout.raw_root / "not-a-date").mkdir()
        self.assertEqual(rebuild_tables(self.layout).chart_rows, 1)

    def test_empty_history_writes_header_only_tables(self) -> None:
        stats = rebuild_tables(self.layout)
        self.assertEqual((stats.chart_rows, stats.metric_rows, stats.new_apps), (0, 0, 0))
        self.assertEqual(self.table_lines(self.layout.charts_table), [EXPECTED_CHART_COLUMNS])


if __name__ == "__main__":
    unittest.main()
