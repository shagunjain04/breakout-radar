"""Tests for the Apple Lookup API source."""

import json
import unittest
from collections.abc import Callable

from breakout_radar.errors import FetchError
from breakout_radar.http_client import Response
from breakout_radar.sources.apple_lookup import LOOKUP_FIELDS, fetch_batch, lookup_url, slim_record
from tests.support import FakeClient, QuietTestCase, RecordingSleep, fixture_bytes, ok, status

LOOKUP = "https://itunes.apple.com/lookup?id=1,2&country=in"


def always(response: Response) -> Callable[[str], Response]:
    return lambda url: response


class LookupUrlTests(unittest.TestCase):
    def test_keeps_commas_readable(self) -> None:
        self.assertEqual(lookup_url("https://itunes.apple.com/", ["1", "2"], "in"), LOOKUP)


class SlimRecordTests(unittest.TestCase):
    def test_keeps_public_facts_and_drops_creative_text(self) -> None:
        item = json.loads(fixture_bytes("apple_lookup_in.json"))["results"][0]
        record = slim_record(item)
        self.assertEqual(set(record), set(LOOKUP_FIELDS))
        for creative in ("description", "releaseNotes", "screenshotUrls"):
            self.assertNotIn(creative, record)

    def test_tolerates_missing_fields(self) -> None:
        item = json.loads(fixture_bytes("apple_lookup_in.json"))["results"][1]
        record = slim_record(item)
        self.assertNotIn("sellerUrl", record)
        self.assertNotIn("averageUserRating", record)
        self.assertEqual(record["userRatingCount"], 0)


class FetchBatchTests(QuietTestCase):
    def test_returns_only_object_results(self) -> None:
        body = json.dumps({"results": [{"trackId": 1}, "junk", None]}).encode()
        items = fetch_batch(
            FakeClient(lambda url: ok(body)), LOOKUP, sleep=RecordingSleep(), rate_limit_wait=60
        )
        self.assertEqual(items, [{"trackId": 1}])

    def test_waits_once_on_403_then_retries(self) -> None:
        answers = [status(403), ok(b'{"results": []}')]
        sleep = RecordingSleep()
        items = fetch_batch(FakeClient(lambda url: answers.pop(0)), LOOKUP, sleep=sleep, rate_limit_wait=60)
        self.assertEqual(items, [])
        self.assertEqual(sleep.calls, [60])

    def test_gives_up_after_a_second_403(self) -> None:
        with self.assertRaises(FetchError):
            fetch_batch(
                FakeClient(lambda url: status(403)), LOOKUP, sleep=RecordingSleep(), rate_limit_wait=60
            )

    def test_rejects_other_errors_and_bad_payloads(self) -> None:
        for response in (status(500), ok(b"[]"), ok(b'{"results": "x"}'), ok(b"not json")):
            with self.subTest(body=response.body), self.assertRaises(FetchError):
                fetch_batch(FakeClient(always(response)), LOOKUP, sleep=RecordingSleep(), rate_limit_wait=60)


if __name__ == "__main__":
    unittest.main()
