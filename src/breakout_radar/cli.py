"""Command-line interface, available as ``breakout-radar`` or ``python -m breakout_radar``.

Commands:
    run       Take today's snapshot, then rebuild the tables and the radar. This is the default.
    rebuild   Rebuild the tables and the radar from saved data, without touching the network.
    doctor    Check this machine and Apple's live endpoints in seconds.

Environment variables:
    RADAR_CONTACT       A URL added to the User-Agent so server owners can reach you.
    RADAR_FEED_HOSTS    Comma-separated chart feed origins. Used by the tests.
    RADAR_LOOKUP_BASE   The Lookup API origin. Used by the tests.
"""

import argparse
import logging
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from breakout_radar import __version__
from breakout_radar.config import (
    DEFAULT_CHARTS,
    DEFAULT_FEED_HOSTS,
    DEFAULT_LOOKUP_BASE,
    FEED_LIMITS,
    Settings,
    validate_chart,
    validate_country,
)
from breakout_radar.doctor import diagnose, render
from breakout_radar.github_actions import configure_logging, publish_report
from breakout_radar.http_client import Sleep, UrllibClient
from breakout_radar.pipeline import Clock, run_snapshot
from breakout_radar.publish import publish
from breakout_radar.storage import DataLayout
from breakout_radar.tables import rebuild_tables
from breakout_radar.timeutils import utc_now

LOG = logging.getLogger(__name__)

TOP_LEVEL_FLAGS = frozenset({"-h", "--help", "--version"})


def _argument(validator: Callable[[str], str]) -> Callable[[str], str]:
    """Adapt a config validator so argparse shows its message on bad input."""

    def parse(value: str) -> str:
        try:
            return validator(value.strip().lower())
        except ValueError as err:
            raise argparse.ArgumentTypeError(str(err)) from err

    return parse


def _add_shared(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--data-dir", type=Path, default=Path("data"), help="where data is stored")
    parser.add_argument(
        "--reports-dir", type=Path, help="where reports go (default: next to the data folder)"
    )
    parser.add_argument("--country", type=_argument(validate_country), default="in", help="App Store country")
    parser.add_argument(
        "--charts",
        type=_argument(validate_chart),
        nargs="+",
        default=list(DEFAULT_CHARTS),
        help="charts to log",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="breakout-radar",
        description="Log App Store top charts and publish a daily breakout radar.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="command")
    run = commands.add_parser("run", help="take today's snapshot and publish the radar (default)")
    _add_shared(run)
    run.add_argument("--limit", type=int, choices=FEED_LIMITS, default=100, help="apps per chart")
    run.add_argument("--force", action="store_true", help="re-fetch today's snapshot even if it exists")
    run.add_argument("--skip-enrich", action="store_true", help="skip the Lookup API step")
    _add_shared(commands.add_parser("rebuild", help="rebuild the tables and the radar offline"))
    _add_shared(commands.add_parser("doctor", help="check this machine and Apple's endpoints"))
    return parser


def with_default_command(argv: Sequence[str]) -> list[str]:
    """Treat a bare call, or one that starts with run options, as the run command."""
    if not argv or (argv[0].startswith("-") and argv[0] not in TOP_LEVEL_FLAGS):
        return ["run", *argv]
    return list(argv)


def settings_from_args(args: argparse.Namespace, env: Mapping[str, str]) -> Settings:
    """Combine parsed arguments and environment variables into validated settings."""
    hosts = tuple(host.strip() for host in env.get("RADAR_FEED_HOSTS", "").split(",") if host.strip())
    return Settings(
        data_dir=args.data_dir,
        reports_dir=args.reports_dir,
        country=args.country,
        charts=tuple(args.charts),
        limit=getattr(args, "limit", 100),
        force=getattr(args, "force", False),
        enrich=not getattr(args, "skip_enrich", False),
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
    args = parser.parse_args(with_default_command(list(sys.argv[1:] if argv is None else argv)))
    configure_logging(in_actions=env.get("GITHUB_ACTIONS") == "true")
    try:
        settings = settings_from_args(args, env)
    except ValueError as err:
        parser.error(str(err))

    if args.command == "doctor":
        # The table already reports every problem, so routine warnings would only repeat it.
        logging.getLogger("breakout_radar").setLevel(logging.ERROR)
        checks = diagnose(settings, UrllibClient(settings.user_agent, retries=1, timeout=15.0, sleep=sleep))
        render(checks)
        return 0 if all(check.passed for check in checks) else 1

    if args.command == "rebuild":
        layout = DataLayout(settings.data_dir)
        stats = rebuild_tables(layout)
        summary = publish(layout, settings.reports_path, settings.country, watchlist=settings.watchlist_path)
        LOG.info("Rebuilt %d chart rows and %d metric rows.", stats.chart_rows, stats.metric_rows)
        LOG.info("%s The latest report is %s.", summary.headline, summary.report.as_posix())
        return 0

    client = UrllibClient(settings.user_agent, sleep=sleep)
    report = run_snapshot(settings, client, clock=clock, sleep=sleep)
    publish_report(report, env)
    return report.exit_code
