"""Tests for the command-line interface."""

import argparse
import io
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from breakout_radar.cli import build_parser, main, settings_from_args, with_default_command
from breakout_radar.config import DEFAULT_FEED_HOSTS
from breakout_radar.storage import atomic_write_bytes
from tests.fake_apple import Behaviour, FakeAppleServers
from tests.support import FREE_IDS, TODAY, DataDirTestCase, feed_bytes


def parse(*argv: str) -> argparse.Namespace:
    return build_parser().parse_args(with_default_command(list(argv)))


class ParserTests(unittest.TestCase):
    def test_a_bare_call_or_run_options_mean_run(self) -> None:
        self.assertEqual(with_default_command([]), ["run"])
        self.assertEqual(with_default_command(["--force"]), ["run", "--force"])
        self.assertEqual(with_default_command(["doctor"]), ["doctor"])
        self.assertEqual(with_default_command(["--version"]), ["--version"])

    def test_rejects_bad_arguments_with_exit_code_2(self) -> None:
        bad_inputs = (["--country", "ind"], ["--limit", "200"], ["--charts", "lookup"], ["--charts", "../x"])
        for argv in bad_inputs:
            with (
                self.subTest(argv=argv),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as caught,
            ):
                parse(*argv)
            self.assertEqual(caught.exception.code, 2)

    def test_normalises_case(self) -> None:
        self.assertEqual(parse("--country", "IN").country, "in")

    def test_version_flag(self) -> None:
        with redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit):
            build_parser().parse_args(["--version"])
        self.assertTrue(out.getvalue().startswith("breakout-radar "))


class SettingsFromArgsTests(unittest.TestCase):
    def test_reads_overrides_from_the_environment(self) -> None:
        env = {
            "RADAR_FEED_HOSTS": " http://127.0.0.1:1 , http://127.0.0.1:2 ",
            "RADAR_LOOKUP_BASE": "http://127.0.0.1:3",
            "RADAR_CONTACT": "https://github.com/me/r",
        }
        settings = settings_from_args(parse(), env)
        self.assertEqual(settings.feed_hosts, ("http://127.0.0.1:1", "http://127.0.0.1:2"))
        self.assertEqual(settings.lookup_base, "http://127.0.0.1:3")
        self.assertIn("(+https://github.com/me/r)", settings.user_agent)

    def test_commands_without_run_options_use_run_defaults(self) -> None:
        settings = settings_from_args(parse("rebuild"), {"RADAR_FEED_HOSTS": " , "})
        self.assertEqual((settings.limit, settings.force, settings.enrich), (100, False, True))
        self.assertEqual(settings.feed_hosts, DEFAULT_FEED_HOSTS)
        self.assertIsNone(settings.contact)


class EntryPointTests(unittest.TestCase):
    def test_python_dash_m_prints_help(self) -> None:
        src = Path(__file__).resolve().parents[1] / "src"
        env = {**os.environ, "PYTHONPATH": str(src)}
        result = subprocess.run(
            [sys.executable, "-m", "breakout_radar", "--help"],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage: breakout-radar", result.stdout)


class MainTests(DataDirTestCase):
    def argv(self, *extra: str) -> list[str]:
        return [*extra, "--data-dir", str(self.layout.root)]

    def test_invalid_environment_exits_with_code_2(self) -> None:
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            main(self.argv(), env={"RADAR_FEED_HOSTS": "file:///etc"})
        self.assertEqual(caught.exception.code, 2)

    def test_rebuild_works_offline_and_publishes_the_radar(self) -> None:
        atomic_write_bytes(self.layout.chart_file(TODAY, "in", "top-free"), feed_bytes(FREE_IDS))
        with mock.patch("breakout_radar.cli.UrllibClient") as client_class:
            code = main(self.argv("rebuild"), env={})
        self.assertEqual(code, 0)
        client_class.assert_not_called()
        self.assertEqual(len(self.table_lines(self.layout.charts_table)), 1 + 3)
        self.assertTrue((self.tmp / "reports" / f"{TODAY}.md").exists())

    def test_doctor_passes_against_healthy_endpoints(self) -> None:
        with (
            FakeAppleServers() as apple,
            mock.patch.dict(os.environ, {"no_proxy": "127.0.0.1"}),
            redirect_stdout(io.StringIO()) as out,
        ):
            code = main(self.argv("doctor"), env=apple.env())
        self.assertEqual(code, 0)
        self.assertIn("Chart feed", out.getvalue())
        self.assertNotIn("FAIL", out.getvalue())
        self.assertEqual(list(self.layout.root.iterdir()), [])

    def test_doctor_names_the_failure_and_a_fix(self) -> None:
        behaviour = Behaviour(feed_status={"feed-primary": 404, "feed-fallback": 404})
        with (
            FakeAppleServers(behaviour) as apple,
            mock.patch.dict(os.environ, {"no_proxy": "127.0.0.1"}),
            redirect_stdout(io.StringIO()) as out,
        ):
            code = main(self.argv("doctor"), env=apple.env())
        self.assertEqual(code, 1)
        self.assertIn("FAIL", out.getvalue())
        self.assertIn("Fix 1. Chart feed:", out.getvalue())


if __name__ == "__main__":
    unittest.main()
