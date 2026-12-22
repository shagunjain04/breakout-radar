"""Tests for settings validation and time helpers."""

import importlib
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest import mock

import breakout_radar
from breakout_radar import __version__
from breakout_radar.config import Settings, validate_chart, validate_country, validate_origin
from breakout_radar.timeutils import ist_date, utc_now, utc_stamp


class ValidatorTests(unittest.TestCase):
    def test_country_codes(self) -> None:
        self.assertEqual(validate_country("in"), "in")
        for bad in ("IN", "ind", "i", "1n", ""):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                validate_country(bad)

    def test_chart_names(self) -> None:
        self.assertEqual(validate_chart("top-free"), "top-free")
        for bad in ("lookup", "manifest", "../x", "Top-Free", "-x", ""):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                validate_chart(bad)

    def test_origins(self) -> None:
        self.assertEqual(validate_origin("http://127.0.0.1:8000"), "http://127.0.0.1:8000")
        for bad in ("file:///etc", "ftp://x.test", "https://x.test/path", "https://x.test?q=1", "x.test"):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                validate_origin(bad)


class SettingsTests(unittest.TestCase):
    def test_defaults_are_valid(self) -> None:
        settings = Settings()
        self.assertEqual(settings.charts, ("top-free", "top-paid"))
        self.assertEqual(settings.limit, 100)

    def test_rejects_invalid_combinations(self) -> None:
        cases: dict[str, dict[str, Any]] = {
            "no charts": {"charts": ()},
            "repeated chart": {"charts": ("top-free", "top-free")},
            "bad limit": {"limit": 200},
            "no hosts": {"feed_hosts": ()},
            "bad host": {"feed_hosts": ("file:///tmp",)},
            "bad lookup base": {"lookup_base": "https://x.test/lookup"},
            "zero batch": {"lookup_batch_size": 0},
            "zero rate": {"lookup_calls_per_minute": 0.0},
            "negative wait": {"rate_limit_wait_seconds": -1.0},
            "zero burst": {"lookup_burst": 0},
        }
        for name, overrides in cases.items():
            with self.subTest(case=name), self.assertRaises(ValueError):
                Settings(**overrides)

    def test_reports_sit_next_to_the_data_folder_by_default(self) -> None:
        self.assertEqual(Settings(data_dir=Path("/tmp/x/data")).reports_path, Path("/tmp/x/reports"))
        self.assertEqual(Settings(reports_dir=Path("/elsewhere")).reports_path, Path("/elsewhere"))

    def test_user_agent_names_the_project_and_contact(self) -> None:
        self.assertEqual(Settings().user_agent, f"breakout-radar/{__version__}")
        with_contact = Settings(contact="https://github.com/me/r")
        self.assertEqual(with_contact.user_agent, f"breakout-radar/{__version__} (+https://github.com/me/r)")


class VersionGuardTests(unittest.TestCase):
    def test_old_python_gets_a_clear_message(self) -> None:
        with mock.patch.object(sys, "version_info", (3, 9, 6)), self.assertRaises(SystemExit) as caught:
            importlib.reload(breakout_radar)
        self.assertIn("needs Python 3.11 or newer, but this is Python 3.9", str(caught.exception))
        importlib.reload(breakout_radar)


class TimeTests(unittest.TestCase):
    def test_ist_date_rolls_over_at_1830_utc(self) -> None:
        self.assertEqual(ist_date(datetime(2026, 12, 22, 18, 29, tzinfo=UTC)), "2026-12-22")
        self.assertEqual(ist_date(datetime(2026, 12, 22, 18, 30, tzinfo=UTC)), "2026-12-23")

    def test_utc_stamp_has_second_precision(self) -> None:
        self.assertEqual(utc_stamp(datetime(2026, 12, 22, 2, 17, 5, 999, tzinfo=UTC)), "2026-12-22T02:17:05Z")

    def test_utc_now_is_timezone_aware(self) -> None:
        self.assertIsNotNone(utc_now().tzinfo)

    def test_naive_datetimes_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            ist_date(datetime(2026, 12, 22))


if __name__ == "__main__":
    unittest.main()
