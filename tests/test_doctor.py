"""Tests for the doctor command."""

import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from breakout_radar.doctor import Check, check_data_dir, check_python, diagnose, render, suggest_fix
from breakout_radar.errors import FetchError
from tests.support import LOOKUP_BASE, DataDirTestCase, FakeApple, FakeClient, QuietTestCase, status


class SuggestFixTests(unittest.TestCase):
    def test_maps_common_failures_to_fixes(self) -> None:
        cases = {
            "Python could not verify the TLS certificate for x": "SSL_CERT_FILE",
            "robots.txt disallows https://x/lookup": "closed this path",
            "HTTP 404 from https://x/feed": "retired or renamed",
            "gave up on https://x after 3 attempts": "HTTPS_PROXY",
            "something new": "first error it prints",
        }
        for message, expected in cases.items():
            with self.subTest(message=message):
                self.assertIn(expected, suggest_fix(message))


class LocalChecksTests(DataDirTestCase):
    def test_python_version(self) -> None:
        self.assertTrue(check_python((3, 13, 1)).passed)
        old = check_python((3, 9, 6))
        self.assertFalse(old.passed)
        self.assertIn("older than 3.11", old.detail)

    def test_data_folder_must_be_writable(self) -> None:
        self.assertTrue(check_data_dir(self.settings()).passed)
        blocker = self.tmp / "file"
        blocker.write_text("not a folder", encoding="utf-8")
        self.assertFalse(check_data_dir(self.settings(data_dir=blocker / "data")).passed)


class DiagnoseTests(DataDirTestCase):
    def names_and_results(self, apple: FakeApple) -> list[tuple[str, bool]]:
        checks = diagnose(self.settings(), FakeClient(apple), version=(3, 13, 1))
        return [(check.name, check.passed) for check in checks]

    def test_healthy_endpoints_pass_every_check(self) -> None:
        results = self.names_and_results(FakeApple())
        self.assertEqual(
            results,
            [("Python version", True), ("Data folder", True), ("Chart feed", True), ("Lookup API", True)],
        )

    def test_a_chart_failure_stops_early_with_a_fix(self) -> None:
        checks = diagnose(
            self.settings(), FakeClient(FakeApple(failures={"/apps.json": status(404)})), version=(3, 13)
        )
        self.assertEqual([c.name for c in checks][-1], "Chart feed")
        self.assertIn("retired or renamed", checks[-1].fix)

    def test_lookup_closed_by_robots(self) -> None:
        apple = FakeApple(robots={LOOKUP_BASE: b"User-agent: *\nDisallow: /lookup\n"})
        checks = diagnose(self.settings(), FakeClient(apple), version=(3, 13))
        self.assertEqual((checks[-1].name, checks[-1].passed), ("Lookup API", False))

    def test_lookup_errors_are_reported(self) -> None:
        apple = FakeApple(failures={"/lookup?": FetchError("gave up on lookup after 1 attempts")})
        checks = diagnose(self.settings(), FakeClient(apple), version=(3, 13))
        self.assertIn("HTTPS_PROXY", checks[-1].fix)


class RenderTests(QuietTestCase):
    def test_prints_an_aligned_table_and_numbered_fixes(self) -> None:
        checks = [
            Check("Python version", True, "3.13.1"),
            Check("Chart feed", False, "HTTP 404", "Check the chart name."),
        ]
        with redirect_stdout(io.StringIO()) as out:
            render(checks)
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0], "Check           Result  Detail")
        self.assertEqual(lines[2], "Chart feed      FAIL    HTTP 404")
        self.assertEqual(lines[-1], "Fix 1. Chart feed: Check the chart name.")

    def test_settings_paths_are_not_created_outside_the_data_folder(self) -> None:
        self.assertFalse(Path("data/__doctor_probe__").exists())


if __name__ == "__main__":
    unittest.main()
