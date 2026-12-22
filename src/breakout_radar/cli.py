"""Command-line interface, available as ``breakout-radar`` or ``python -m breakout_radar``.

Environment variables:
    RADAR_CONTACT       A URL added to the User-Agent so server owners can reach you.
    RADAR_FEED_HOSTS    Comma-separated chart feed origins. Used by the tests.
    RADAR_LOOKUP_BASE   The Lookup API origin. Used by the tests.
"""

import argparse
import logging
import os
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from breakout_radar.config import (
    DEFAULT_CHARTS,
    DEFAULT_FEED_HOSTS,
    DEFAULT_LOOKUP_BASE,
    FEED_LIMITS,
    Settings,
    validate_chart,
    validate_country,
)
from breakout_radar.github_actions import configure_logging, publish_report
from breakout_radar.http_client import Sleep, UrllibClient
from breakout_radar.pipeline import Clock, run_snapshot
from breakout_radar.storage import DataLayout
from breakout_radar.tables import rebuild_tables
from breakout_radar.timeutils import utc_now

LOG = logging.getLogger(__name__)


def _argument(validator: Callable[[str], str]) -> Callable[[str], str]:
    """Adapt a config validator so argparse shows its message on bad input."""

    def parse(value: str) -> str:
        try:
            return validator(value.strip().lower())
        except ValueError as err:
            raise argparse.ArgumentTypeError(str(err)) from err

    return parse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="breakout-radar",
        description="Log App Store top charts for one country and rebuild the CSV tables.",
    )
    parser.add_argument("--data-dir", type=Path, default=Path("data"), help="where data is stored")
    parser.add_argument(
        "--country", type=_argument(validate_country), default="in", help="App Store country code"
    )
    parser.add_argument(
        "--charts",
        type=_argument(validate_chart),
        nargs="+",
        default=list(DEFAULT_CHARTS),
        help="charts to log",
    )
    parser.add_argument("--limit", type=int, choices=FEED_LIMITS, default=100, help="apps per chart")
    parser.add_argument("--force", action="store_true", help="re-fetch today's snapshot even if it exists")
    parser.add_argument("--skip-enrich", action="store_true", help="skip the Lookup API step")
    parser.add_argument("--rebuild-only", action="store_true", help="only rebuild the CSV tables")
    return parser


def settings_from_args(args: argparse.Namespace, env: Mapping[str, str]) -> Settings:
    """Combine parsed arguments and environment variables into validated settings."""
    hosts = tuple(host.strip() for host in env.get("RADAR_FEED_HOSTS", "").split(",") if host.strip())
    return Settings(
        data_dir=args.data_dir,
        country=args.country,
        charts=tuple(args.charts),
        limit=args.limit,
        force=args.force,
        enrich=not args.skip_enrich,
        feed_hosts=hosts or DEFAULT_FEED_HOSTS,
        lookup_base=env.get("RADAR_LOOKUP_BASE", "").strip() or DEFAULT_LOOKUP_BASE,
        contact=env.get("RADAR_CONTACT", "").strip() or None,
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    clock: Clock = utc_now,
    sleep: Sleep = time.sleep,
) -> int:
    """Run the command line and return the process exit code."""
    env = os.environ if env is None else env
    parser = build_parser()
    args = parser.parse_args(argv)
    configure_logging(in_actions=env.get("GITHUB_ACTIONS") == "true")
    try:
        settings = settings_from_args(args, env)
    except ValueError as err:
        parser.error(str(err))

    if args.rebuild_only:
        stats = rebuild_tables(DataLayout(settings.data_dir))
        LOG.info("Rebuilt %d chart rows and %d metric rows.", stats.chart_rows, stats.metric_rows)
        return 0

    client = UrllibClient(settings.user_agent, sleep=sleep)
    report = run_snapshot(settings, client, clock=clock, sleep=sleep)
    publish_report(report, env)
    return report.exit_code
