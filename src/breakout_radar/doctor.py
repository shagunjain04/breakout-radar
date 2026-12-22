"""Checks that this machine can run the logger, in seconds, with a fix for anything that fails.

The doctor writes no data. It calls each live endpoint once with a small request,
so it doubles as a quick test of Apple's India feed from wherever it runs.
"""

import json
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from breakout_radar import MIN_PYTHON
from breakout_radar.config import PRODUCT_TOKEN, Settings
from breakout_radar.errors import FetchError
from breakout_radar.http_client import HttpClient
from breakout_radar.robots import RobotsPolicy, RobotsVerdict
from breakout_radar.sources import apple_lookup
from breakout_radar.sources.apple_charts import app_ids, download_chart

PROBE_SIZE = 10


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str
    fix: str = ""


def suggest_fix(message: str) -> str:
    """Map a failure message to the most likely fix."""
    lowered = message.lower()
    if "certificate" in lowered:
        return (
            "Set SSL_CERT_FILE to your company's certificate bundle, or skip local runs and let "
            "GitHub Actions run the logger, which is unaffected."
        )
    if "robots.txt disallows" in lowered:
        return "Apple has closed this path to automated clients. Stop and review the README before running."
    if "http 404" in lowered:
        return "Apple may have retired or renamed this chart. Check the chart name in the README."
    if "gave up" in lowered or "timed out" in lowered or "unreachable" in lowered:
        return "Check the internet connection, and set HTTPS_PROXY if this network requires a proxy."
    return "Run the logger with the same settings and read the first error it prints."


def check_python(version: Sequence[int]) -> Check:
    found = ".".join(str(part) for part in version[:3])
    if tuple(version[:2]) >= MIN_PYTHON:
        return Check("Python version", True, found)
    wanted = ".".join(str(part) for part in MIN_PYTHON)
    return Check("Python version", False, f"{found} is older than {wanted}", "Run `make setup`.")


def check_data_dir(settings: Settings) -> Check:
    try:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=settings.data_dir):
            pass
    except OSError as err:
        return Check(
            "Data folder",
            False,
            f"{settings.data_dir} is not writable ({err})",
            "Choose a writable --data-dir.",
        )
    return Check("Data folder", True, f"{settings.data_dir} is writable")


def diagnose(settings: Settings, client: HttpClient, version: Sequence[int] | None = None) -> list[Check]:
    """Run every check and return the results in order."""
    checks = [check_python(version or sys.version_info[:3]), check_data_dir(settings)]
    robots = RobotsPolicy(client, PRODUCT_TOKEN)
    chart = settings.charts[0]
    try:
        download = download_chart(client, robots, settings.feed_hosts, settings.country, chart, PROBE_SIZE)
    except FetchError as err:
        checks.append(Check("Chart feed", False, str(err), suggest_fix(str(err))))
        return checks
    detail = f"{download.apps} apps in {settings.country}/{chart} from {download.source}"
    checks.append(Check("Chart feed", True, detail))
    ids = app_ids(json.loads(download.raw))[:2]
    probe = apple_lookup.lookup_url(settings.lookup_base, ids, settings.country)
    if robots.check(probe) is not RobotsVerdict.ALLOWED:
        reason = robots.explain(probe)
        checks.append(Check("Lookup API", False, reason, suggest_fix(reason)))
        return checks
    try:
        records = apple_lookup.fetch_batch(client, probe, sleep=lambda _: None, rate_limit_wait=0)
    except FetchError as err:
        checks.append(Check("Lookup API", False, str(err), suggest_fix(str(err))))
        return checks
    checks.append(Check("Lookup API", True, f"{len(records)} of {len(ids)} sample apps returned"))
    return checks


def render(checks: Sequence[Check], write: Callable[[str], object] = print) -> None:
    """Print an aligned table, then a numbered fix for each failure."""
    width = max(len(check.name) for check in checks)
    write(f"{'Check':<{width}}  Result  Detail")
    for check in checks:
        write(f"{check.name:<{width}}  {'PASS' if check.passed else 'FAIL':<6}  {check.detail}")
    fixes = [check for check in checks if not check.passed]
    if fixes:
        write("")
        for number, check in enumerate(fixes, start=1):
            write(f"Fix {number}. {check.name}: {check.fix}")
