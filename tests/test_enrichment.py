"""Tests for the enrichment stage."""

import unittest
from collections.abc import Sequence
from typing import Any

from breakout_radar.config import PRODUCT_TOKEN
from breakout_radar.enrichment import enrich_day
from breakout_radar.models import EnrichmentOutcome, EnrichmentStatus
from breakout_radar.robots import RobotsPolicy
from breakout_radar.storage import atomic_write_json
from tests.support import (
    FREE_IDS,
    LOOKUP_BASE,
    PAID_IDS,
    TODAY,
    DataDirTestCase,
    FakeApple,
    FakeClient,
    RecordingSleep,
    lookup_ids,
    ok,
    status,
)

ALL_IDS = FREE_IDS + PAID_IDS


class EnrichDayTests(DataDirTestCase):
    def enrich(
        self,
        apple: FakeApple | None = None,
        ids: Sequence[str] = ALL_IDS,
        sleep: RecordingSleep | None = None,
        **overrides: Any,
    ) -> tuple[EnrichmentOutcome, FakeClient]:
        client = FakeClient(apple or FakeApple())
        outcome = enrich_day(
            client=client,
            robots=RobotsPolicy(client, PRODUCT_TOKEN),
            settings=self.settings(**overrides),
            lookup_file=self.layout.lookup_file(TODAY, "in"),
            date=TODAY,
            ids=ids,
            sleep=sleep or RecordingSleep(),
            captured_at="2026-12-22T02:17:00Z",
        )
        return outcome, client

    def saved(self) -> Any:
        return self.read_json("in-lookup.json")

    def test_saves_one_record_per_app_in_chart_order(self) -> None:
        outcome, _ = self.enrich()
        self.assertEqual(outcome.status, EnrichmentStatus.OK)
        self.assertEqual((outcome.requested, outcome.saved, outcome.records_total), (6, 6, 6))
        self.assertEqual([str(r["trackId"]) for r in self.saved()["records"]], list(ALL_IDS))

    def test_never_stores_creative_text(self) -> None:
        self.enrich()
        text = self.day_file("in-lookup.json").read_text(encoding="utf-8")
        for creative in ("Creative text", "releaseNotes", "screenshotUrls", "description"):
            self.assertNotIn(creative, text)

    def test_a_normal_day_needs_two_calls_and_no_waiting(self) -> None:
        sleep = RecordingSleep()
        ids = tuple(str(n) for n in range(1000, 1200))
        _, client = self.enrich(ids=ids, sleep=sleep)
        self.assertEqual(len(client.calls_to("/lookup?")), 2)
        self.assertEqual(sleep.calls, [])

    def test_batches_are_throttled_once_the_burst_is_spent(self) -> None:
        sleep = RecordingSleep()
        _, client = self.enrich(sleep=sleep, lookup_batch_size=2, lookup_burst=1, lookup_calls_per_minute=60)
        self.assertEqual(len(client.calls_to("/lookup?")), 3)
        self.assertEqual(len(sleep.calls), 2)
        self.assertTrue(all(0.9 < wait <= 1.0 for wait in sleep.calls))

    def test_ai_mentions_are_derived_and_the_description_dropped(self) -> None:
        self.enrich(ids=("101",))
        record = self.saved()["records"][0]
        self.assertEqual(record["derivedAiTerms"], [])
        self.assertNotIn("description", record)

    def test_second_run_fetches_only_missing_apps(self) -> None:
        self.enrich(ids=FREE_IDS)
        outcome, client = self.enrich()
        (call,) = client.calls_to("/lookup?")
        self.assertEqual(lookup_ids(call), list(PAID_IDS))
        self.assertEqual((outcome.saved, outcome.records_total), (3, 6))

    def test_nothing_to_do_makes_no_requests(self) -> None:
        self.enrich()
        outcome, client = self.enrich()
        self.assertEqual(outcome.status, EnrichmentStatus.ALREADY_SAVED)
        self.assertEqual(client.calls, [])

    def test_force_refetches_everything(self) -> None:
        self.enrich()
        outcome, client = self.enrich(force=True)
        self.assertEqual(outcome.saved, 6)
        self.assertEqual(lookup_ids(client.calls_to("/lookup?")[0]), list(ALL_IDS))

    def test_not_found_apps_are_recorded(self) -> None:
        self.enrich(FakeApple(missing_lookup_ids={"202"}))
        self.assertEqual(self.saved()["not_found"], ["202"])

    def test_not_found_apps_are_not_requested_again_the_same_day(self) -> None:
        # Regression: re-asking for them rewrote the file on every run, which caused a commit.
        self.enrich(FakeApple(missing_lookup_ids={"202"}))
        before = self.day_file("in-lookup.json").read_bytes()
        outcome, client = self.enrich(FakeApple(missing_lookup_ids={"202"}))
        self.assertEqual(outcome.status, EnrichmentStatus.ALREADY_SAVED)
        self.assertEqual(client.calls, [])
        self.assertEqual(self.day_file("in-lookup.json").read_bytes(), before)

    def test_not_found_ids_survive_a_failed_retry(self) -> None:
        self.enrich(FakeApple(missing_lookup_ids={"102"}), ids=FREE_IDS)
        apple = FakeApple(lookup_script=[status(500)])
        outcome, _ = self.enrich(apple, lookup_batch_size=2)
        self.assertEqual((outcome.failed_batches, outcome.saved), (1, 1))
        self.assertEqual(self.saved()["not_found"], ["102"])

    def test_failed_batch_is_partial_and_writes_nothing_new(self) -> None:
        outcome, _ = self.enrich(FakeApple(failures={"/lookup?": status(500)}))
        self.assertEqual(outcome.status, EnrichmentStatus.PARTIAL)
        self.assertEqual(outcome.failed_batches, 1)
        self.assertFalse(self.day_file("in-lookup.json").exists())

    def test_robots_disallow_skips_without_calling_lookup(self) -> None:
        apple = FakeApple(robots={LOOKUP_BASE: b"User-agent: *\nDisallow: /lookup\n"})
        outcome, client = self.enrich(apple)
        self.assertEqual(outcome.status, EnrichmentStatus.SKIPPED)
        self.assertIn("disallows", outcome.detail)
        self.assertEqual(client.calls_to("/lookup?"), [])

    def test_duplicate_results_are_counted_once(self) -> None:
        duplicate = b'{"results": [{"trackId": 101}, {"trackId": 101}]}'
        apple = FakeApple(lookup_script=[ok(duplicate)])
        outcome, _ = self.enrich(apple, ids=("101",))
        self.assertEqual(outcome.saved, 1)

    def test_unrequested_results_are_ignored(self) -> None:
        apple = FakeApple(lookup_script=[ok(b'{"results": [{"trackId": 999}, {"trackId": 101}]}')])
        outcome, _ = self.enrich(apple, ids=("101",))
        self.assertEqual(outcome.saved, 1)
        self.assertEqual([r["trackId"] for r in self.saved()["records"]], [101])

    def test_corrupt_existing_file_is_rebuilt(self) -> None:
        path = self.layout.lookup_file(TODAY, "in")
        path.parent.mkdir(parents=True)
        path.write_text("{not json", encoding="utf-8")
        outcome, _ = self.enrich()
        self.assertEqual(outcome.saved, 6)

    def test_existing_records_without_ids_are_ignored(self) -> None:
        atomic_write_json(self.layout.lookup_file(TODAY, "in"), {"records": [{"trackName": "no id"}]})
        outcome, _ = self.enrich(ids=("101",))
        self.assertEqual(outcome.saved, 1)


if __name__ == "__main__":
    unittest.main()
