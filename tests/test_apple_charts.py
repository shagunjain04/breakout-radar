"""Tests for the Apple chart feed source."""

import json
import logging
import unittest
from typing import Any

from breakout_radar.config import PRODUCT_TOKEN
from breakout_radar.errors import FetchError, InvalidResponseError
from breakout_radar.robots import RobotsPolicy
from breakout_radar.sources.apple_charts import (
    ChartDownload,
    app_ids,
    chart_url,
    download_chart,
    ranked_results,
    validate_feed,
)
from tests.support import (
    FALLBACK_HOST,
    FREE_IDS,
    PRIMARY_HOST,
    FakeApple,
    FakeClient,
    QuietTestCase,
    feed_bytes,
    ok,
    recorded_bytes,
)


def feed_with(entries: list[Any], country: str = "in") -> dict[str, Any]:
    return {"feed": {"country": country, "results": entries}}


class ChartUrlTests(unittest.TestCase):
    def test_builds_the_v2_feed_path(self) -> None:
        self.assertEqual(
            chart_url("https://rss.marketingtools.apple.com/", "in", "top-free", 100),
            "https://rss.marketingtools.apple.com/api/v2/in/apps/top-free/100/apps.json",
        )


class ValidateFeedTests(QuietTestCase):
    def test_accepts_apples_real_feed(self) -> None:
        entries = validate_feed(json.loads(recorded_bytes("apple_gb_top_free_2026-12-22.json")), "gb")
        self.assertEqual(len(entries), 14)
        self.assertEqual(entries[0][1]["name"], "Muse from Meta")

    def test_rejects_documents_without_results(self) -> None:
        documents: tuple[Any, ...] = (
            {"feed": {}},
            {"feed": {"results": []}},
            ["not", "a", "feed"],
            {"nofeed": 1},
        )
        for document in documents:
            with self.subTest(document=document), self.assertRaises(InvalidResponseError):
                validate_feed(document, "in")

    def test_rejects_another_storefront(self) -> None:
        with self.assertRaises(InvalidResponseError):
            validate_feed(json.loads(feed_bytes(FREE_IDS, country="us")), "in")

    def test_tolerates_a_few_entries_without_an_id(self) -> None:
        entries = [{"id": str(n), "name": f"App {n}"} for n in range(1, 11)] + [{"name": "no id"}]
        self.assertEqual(len(validate_feed(feed_with(entries), "in")), 10)

    def test_rejects_a_feed_where_many_entries_lack_an_id(self) -> None:
        entries = [{"id": "1", "name": "A"}, {"name": "B"}, {"name": "C"}]
        with self.assertRaises(InvalidResponseError) as caught:
            validate_feed(feed_with(entries), "in")
        self.assertIn("2 of 3", str(caught.exception))

    def test_a_missing_name_is_not_fatal(self) -> None:
        self.assertEqual(len(validate_feed(feed_with([{"id": "1"}]), "in")), 1)


class FeedHelpersTests(unittest.TestCase):
    def test_app_ids_keep_rank_order(self) -> None:
        self.assertEqual(app_ids(json.loads(feed_bytes(("9", "3", "5")))), ["9", "3", "5"])

    def test_ranked_results_keep_apples_positions(self) -> None:
        data = feed_with([{"id": "1"}, None, {"id": ""}, {"id": "4"}])
        self.assertEqual([(rank, item["id"]) for rank, item in ranked_results(data)], [(1, "1"), (4, "4")])

    def test_ranked_results_tolerate_odd_shapes(self) -> None:
        documents: tuple[Any, ...] = (None, [], {"feed": None}, {"feed": {"results": "x"}})
        for document in documents:
            with self.subTest(document=document):
                self.assertEqual(ranked_results(document), [])


class DownloadChartTests(QuietTestCase):
    def download(self, apple: FakeApple, limit: int = 100) -> tuple[ChartDownload, FakeClient]:
        client = FakeClient(apple)
        robots = RobotsPolicy(client, PRODUCT_TOKEN)
        result = download_chart(client, robots, (PRIMARY_HOST, FALLBACK_HOST), "in", "top-free", limit)
        return result, client

    def test_returns_raw_bytes_untouched(self) -> None:
        result, _ = self.download(FakeApple())
        self.assertEqual(result.raw, feed_bytes(FREE_IDS))
        self.assertEqual(result.apps, 3)
        self.assertTrue(result.source.startswith(PRIMARY_HOST))

    def test_full_chart_needs_no_shortfall_warning(self) -> None:
        ids = tuple(str(n) for n in range(10))
        with self.assertNoLogs("breakout_radar", level=logging.WARNING):
            logging.disable(logging.NOTSET)
            try:
                result, _ = self.download(FakeApple(feeds={"top-free": feed_bytes(ids)}), limit=10)
            finally:
                logging.disable(logging.CRITICAL)
        self.assertEqual(result.apps, 10)

    def test_warns_about_duplicate_app_ids(self) -> None:
        logging.disable(logging.NOTSET)
        try:
            with self.assertLogs("breakout_radar", level=logging.WARNING) as logs:
                self.download(FakeApple(feeds={"top-free": feed_bytes(("1", "2", "1"))}), limit=3)
        finally:
            logging.disable(logging.CRITICAL)
        self.assertTrue(any("more than once" in line for line in logs.output))

    def test_falls_back_when_the_primary_host_fails(self) -> None:
        result, _ = self.download(FakeApple(failures={f"{PRIMARY_HOST}/api/": FetchError("primary down")}))
        self.assertTrue(result.source.startswith(FALLBACK_HOST))

    def test_falls_back_when_the_primary_host_serves_bad_json(self) -> None:
        result, _ = self.download(
            FakeApple(failures={f"{PRIMARY_HOST}/api/": ok(b"<html>maintenance</html>")})
        )
        self.assertTrue(result.source.startswith(FALLBACK_HOST))

    def test_respects_robots_on_every_host(self) -> None:
        closed = b"User-agent: *\nDisallow: /api/\n"
        client = FakeClient(FakeApple(robots={PRIMARY_HOST: closed, FALLBACK_HOST: closed}))
        robots = RobotsPolicy(client, PRODUCT_TOKEN)
        with self.assertRaises(FetchError) as caught:
            download_chart(client, robots, (PRIMARY_HOST, FALLBACK_HOST), "in", "top-free", 100)
        self.assertIn("disallows", str(caught.exception))
        self.assertEqual(client.calls_to("/apps.json"), [])


if __name__ == "__main__":
    unittest.main()
