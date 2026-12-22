"""Tests for the command-line interface."""

import io
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from breakout_radar.cli import build_parser, main, settings_from_args
from breakout_radar.config import DEFAULT_FEED_HOSTS
from breakout_radar.storage import atomic_write_bytes
from tests.support import FREE_IDS, TODAY, DataDirTestCase, feed_bytes


class ParserTests(unittest.TestCase):
    def test_rejects_bad_arguments_with_exit_code_2(self) -> None:
        parser = build_parser()
        bad_inputs = (["--country", "ind"], ["--limit", "200"], ["--charts", "lookup"], ["--charts", "../x"])
        for argv in bad_inputs:
            with (
                self.subTest(argv=argv),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as caught,
            ):
                parser.parse_args(argv)
            self.assertEqual(caught.exception.code, 2)

    def test_normalises_case(self) -> None:
        self.assertEqual(build_parser().parse_args(["--country", "IN"]).country, "in")


class SettingsFromArgsTests(unittest.TestCase):
    def test_reads_overrides_from_the_environment(self) -> None:
        args = build_parser().parse_args([])
        env = {
            "RADAR_FEED_HOSTS": " http://127.0.0.1:1 , http://127.0.0.1:2 ",
            "RADAR_LOOKUP_BASE": "http://127.0.0.1:3",
            "RADAR_CONTACT": "https://github.com/me/r",
        }
        settings = settings_from_args(args, env)
        self.assertEqual(settings.feed_hosts, ("http://127.0.0.1:1", "http://127.0.0.1:2"))
        self.assertEqual(settings.lookup_base, "http://127.0.0.1:3")
        self.assertIn("(+https://github.com/me/r)", settings.user_agent)

    def test_blank_environment_falls_back_to_defaults(self) -> None:
        settings = settings_from_args(build_parser().parse_args([]), {"RADAR_FEED_HOSTS": " , "})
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
    def test_invalid_environment_exits_with_code_2(self) -> None:
        argv = ["--data-dir", str(self.layout.root)]
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            main(argv, env={"RADAR_FEED_HOSTS": "file:///etc"})
        self.assertEqual(caught.exception.code, 2)

    def test_rebuild_only_makes_no_network_calls(self) -> None:
        atomic_write_bytes(self.layout.chart_file(TODAY, "in", "top-free"), feed_bytes(FREE_IDS))
        with mock.patch("breakout_radar.cli.UrllibClient") as client_class:
            code = main(["--data-dir", str(self.layout.root), "--rebuild-only"], env={})
        self.assertEqual(code, 0)
        client_class.assert_not_called()
        self.assertEqual(len(self.table_lines(self.layout.charts_table)), 1 + 3)


if __name__ == "__main__":
    unittest.main()
