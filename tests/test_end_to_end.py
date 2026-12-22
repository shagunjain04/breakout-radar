"""End-to-end tests: the real CLI and HTTP client against local Apple-shaped servers."""

import csv
import os
import unittest
from pathlib import Path
from unittest import mock

from breakout_radar.cli import main
from tests.fake_apple import CHART_SIZE, Behaviour, FakeAppleServers
from tests.support import FIXED_NOW, DataDirTestCase


class EndToEndTests(DataDirTestCase):
    def run_cli(self, behaviour: Behaviour | None = None) -> tuple[int, FakeAppleServers, Path]:
        summary = self.tmp / "summary.md"
        with FakeAppleServers(behaviour) as apple:
            env = {
                **apple.env(),
                "RADAR_CONTACT": "https://github.com/me/r",
                "GITHUB_STEP_SUMMARY": str(summary),
            }
            with mock.patch.dict(os.environ, {"no_proxy": env["no_proxy"], "NO_PROXY": env["NO_PROXY"]}):
                code = main(
                    ["--data-dir", str(self.layout.root)],
                    env=env,
                    clock=lambda: FIXED_NOW,
                    sleep=lambda s: None,
                )
        return code, apple, summary

    def rows(self, path: Path) -> list[dict[str, str]]:
        with path.open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

    def test_full_run_produces_aligned_tables(self) -> None:
        code, _, summary = self.run_cli(Behaviour(missing_lookup_ids={"6600000007"}))
        self.assertEqual(code, 0)
        charts, metrics = self.rows(self.layout.charts_table), self.rows(self.layout.metrics_table)
        self.assertEqual(len(charts), 2 * CHART_SIZE)
        self.assertEqual(len(metrics), 2 * CHART_SIZE - 1)
        for chart in ("top-free", "top-paid"):
            ranks = [int(row["rank"]) for row in charts if row["chart"] == chart]
            self.assertEqual(ranks, list(range(1, CHART_SIZE + 1)))
        chart_keys = {(r["date_ist"], r["country"], r["app_id"]) for r in charts}
        metric_keys = {(r["date_ist"], r["country"], r["app_id"]) for r in metrics}
        self.assertEqual(chart_keys - metric_keys, {("2026-12-22", "in", "6600000007")})
        self.assertTrue(all("?" not in row["url"] for row in metrics))
        text = summary.read_text(encoding="utf-8")
        self.assertIn("Facts are saved for 199 of 200 apps charting today.", text)
        self.assertIn("**Radar.** First capture of 200 charted apps, including", text)
        self.assertTrue((self.tmp / "reports" / "2026-12-22.md").exists())
        self.assertTrue((self.tmp / "reports" / "README.md").exists())
        self.assertEqual(len(self.rows(self.layout.root / "apps.csv")), 2 * CHART_SIZE)

    def test_requests_are_polite_and_identified(self) -> None:
        _, apple, _ = self.run_cli()
        self.assertEqual(len(apple.requests_to("lookup", "/lookup?")), 2)
        self.assertEqual(apple.requests_to("feed-fallback"), [])
        self.assertTrue(all(r.user_agent.endswith("(+https://github.com/me/r)") for r in apple.requests))

    def test_fallback_host_takes_over_when_the_primary_errors(self) -> None:
        code, apple, _ = self.run_cli(Behaviour(feed_status={"feed-primary": 404}))
        self.assertEqual(code, 0)
        self.assertEqual(len(apple.requests_to("feed-fallback", "/apps.json")), 2)
        manifest = self.read_json("in-manifest.json")
        self.assertTrue(manifest["charts"]["top-free"]["source"].startswith(apple.origin("feed-fallback")))


if __name__ == "__main__":
    unittest.main()
