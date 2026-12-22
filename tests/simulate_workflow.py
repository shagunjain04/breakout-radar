"""Replay the scheduled workflow end to end in a controlled environment.

Run with:  PYTHONPATH=src python -m tests.simulate_workflow

The harness starts local servers that answer like Apple, clones this repository into
a scratch directory with a bare Git remote, and runs the shell steps of
.github/workflows/log-charts.yml unchanged, in a scrubbed environment, the way a
GitHub runner would. The checkout and setup-python steps are replaced by the clone
and by the interpreter running this script. Every scenario is checked, and the
results print as an aligned table.
"""

import csv
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml

from breakout_radar import __version__
from breakout_radar.timeutils import ist_date
from tests.fake_apple import CHART_SIZE, ITUNES_ROBOTS, Behaviour, FakeAppleServers

REPO = Path(__file__).resolve().parents[1]
WORKFLOW = REPO / ".github" / "workflows" / "log-charts.yml"
SERVER_URL = "https://github.com"
REPOSITORY = "shagun-jain/breakout-radar"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"
MISSING_IDS = {"6600000042", "6700000017"}
COPY_IGNORE = shutil.ignore_patterns(
    ".git", "__pycache__", ".mypy_cache", ".ruff_cache", ".coverage", "build", "*.egg-info", "raw", "*.csv"
)
_EXPRESSION = re.compile(r"\$\{\{\s*(.+?)\s*\}\}")
_OUTCOME_CHECK = re.compile(r"steps\.(\w+)\.outcome == '(\w+)'")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_ISO_UTC = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


@dataclass(frozen=True)
class Step:
    name: str
    step_id: str
    run: str
    env: dict[str, str]
    condition: str | None
    continue_on_error: bool


@dataclass
class RunResult:
    conclusion: str
    outcomes: dict[str, str] = field(default_factory=dict)
    logs: dict[str, str] = field(default_factory=dict)
    summary: str = ""
    seconds: float = 0.0


@dataclass(frozen=True)
class Check:
    scenario: str
    expectation: str
    passed: bool


def load_steps(path: Path) -> tuple[dict[str, str], list[Step]]:
    """Read the log job's environment and its shell steps from the workflow file."""
    job = yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"]["log"]
    steps = [
        Step(
            name=raw["name"],
            step_id=raw.get("id", raw["name"]),
            run=raw["run"],
            env={key: str(value) for key, value in raw.get("env", {}).items()},
            condition=raw.get("if"),
            continue_on_error=bool(raw.get("continue-on-error", False)),
        )
        for raw in job["steps"]
        if "run" in raw
    ]
    return {key: str(value) for key, value in job.get("env", {}).items()}, steps


def render(text: str, context: dict[str, str]) -> str:
    """Substitute ${{ }} expressions, failing loudly on any the harness does not model."""

    def substitute(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in context:
            return context[key]
        if key.startswith("steps.") and ".outputs." in key:
            return ""  # GitHub renders a missing step output as an empty string.
        raise KeyError(f"the harness does not model the expression '{key}'")

    return _EXPRESSION.sub(substitute, text)


class WorkflowRunner:
    """Runs the workflow's shell steps the way a GitHub-hosted runner would."""

    def __init__(self, workdir: Path, scratch: Path, apple: FakeAppleServers) -> None:
        self.workdir = workdir
        self.scratch = scratch
        self.apple = apple
        self.job_env, self.steps = load_steps(WORKFLOW)
        self.bin_dir = scratch / "bin"
        self.bin_dir.mkdir()
        (self.bin_dir / "python").symlink_to(sys.executable)
        self.home = scratch / "home"
        self.home.mkdir()

    def run(self, event: str, force: bool = False) -> RunResult:
        started = time.monotonic()
        result = RunResult(conclusion="success")
        outputs: dict[str, dict[str, str]] = {}
        failed = False
        for index, step in enumerate(self.steps):
            context = {
                "github.server_url": SERVER_URL,
                "github.repository": REPOSITORY,
                "inputs.force": ("true" if force else "false") if event == "workflow_dispatch" else "",
            }
            for step_id, values in outputs.items():
                context.update({f"steps.{step_id}.outputs.{k}": v for k, v in values.items()})
            if not self._should_run(step, failed, result.outcomes):
                result.outcomes[step.step_id] = "skipped"
                continue
            output_file = self.scratch / f"output-{index}.txt"
            summary_file = self.scratch / f"summary-{index}.md"
            for path in (output_file, summary_file):
                path.write_text("", encoding="utf-8")
            env = {
                "PATH": f"{self.bin_dir}:/usr/local/bin:/usr/bin:/bin",
                "HOME": str(self.home),
                "LANG": "C.UTF-8",
                "GITHUB_ACTIONS": "true",
                "GITHUB_EVENT_NAME": event,
                "GITHUB_REF_NAME": "main",
                "GITHUB_SERVER_URL": SERVER_URL,
                "GITHUB_REPOSITORY": REPOSITORY,
                "GITHUB_OUTPUT": str(output_file),
                "GITHUB_STEP_SUMMARY": str(summary_file),
                **self.job_env,
                **self.apple.env(),
                **{key: render(value, context) for key, value in step.env.items()},
            }
            script = self.scratch / f"step-{index}.sh"
            script.write_text(render(step.run, context), encoding="utf-8")
            process = subprocess.run(
                ["bash", "-e", str(script)],
                cwd=self.workdir,
                env=env,
                capture_output=True,
                text=True,
                timeout=900,
                check=False,
            )
            outcome = "success" if process.returncode == 0 else "failure"
            result.outcomes[step.step_id] = outcome
            result.logs[step.step_id] = process.stdout + process.stderr
            result.summary += summary_file.read_text(encoding="utf-8")
            outputs[step.step_id] = _parse_outputs(output_file)
            if outcome == "failure" and not step.continue_on_error:
                failed = True
        result.conclusion = "failure" if failed else "success"
        result.seconds = time.monotonic() - started
        return result

    @staticmethod
    def _should_run(step: Step, failed: bool, outcomes: dict[str, str]) -> bool:
        if step.condition is None:
            return not failed
        match = _OUTCOME_CHECK.fullmatch(step.condition.strip())
        if not match:
            raise ValueError(f"the harness does not model the condition '{step.condition}'")
        return outcomes.get(match.group(1)) == match.group(2)


def _parse_outputs(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            values[key] = value
    return values


def git(cwd: Path, *args: str) -> str:
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(cwd), "LANG": "C.UTF-8"}
    process = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True)
    return process.stdout.strip()


def prepare_repository(scratch: Path) -> tuple[Path, Path]:
    """Copy the repository without data or caches into a clone that has a bare remote."""
    remote, work = scratch / "remote.git", scratch / "work"
    shutil.copytree(REPO, work, ignore=COPY_IGNORE)
    git(scratch, "init", "--quiet", "--bare", "--initial-branch=main", str(remote))
    git(work, "init", "--quiet", "--initial-branch=main")
    git(work, "config", "user.name", "Simulation")
    git(work, "config", "user.email", "simulation@localhost")
    git(work, "add", "--all")
    git(work, "commit", "--quiet", "--message", "Initial code")
    git(work, "remote", "add", "origin", str(remote))
    git(work, "push", "--quiet", "origin", "main")
    return remote, work


def shift_history_back_one_day(work: Path, today: str) -> str:
    """Move today's snapshot to yesterday, so the next run sees a one-day history."""
    yesterday = (datetime.fromisoformat(today) - timedelta(days=1)).date().isoformat()
    source, target = work / "data" / "raw" / today, work / "data" / "raw" / yesterday
    source.rename(target)
    for path in target.glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "date_ist" in data:
            data["date_ist"] = yesterday
            path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
    # Rebuild the tables so the moved history is as consistent as a real one would be.
    subprocess.run(
        [sys.executable, "-m", "breakout_radar", "rebuild"],
        cwd=work,
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": "src", "LANG": "C.UTF-8"},
        capture_output=True,
        check=True,
    )
    git(work, "add", "--all", "data", "reports")
    git(work, "commit", "--quiet", "--message", "Simulation: move the first snapshot back one day")
    git(work, "push", "--quiet", "origin", "main")
    return yesterday


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


class Simulation:
    def __init__(self, scratch: Path, apple: FakeAppleServers) -> None:
        self.apple = apple
        self.remote, self.work = prepare_repository(scratch)
        self.runner = WorkflowRunner(self.work, scratch, apple)
        self.today = ist_date(datetime.now(UTC))
        self.yesterday = ""
        self.checks: list[Check] = []
        self.timings: list[tuple[str, float]] = []

    def check(self, scenario: str, expectation: str, passed: bool) -> None:
        self.checks.append(Check(scenario, expectation, passed))

    def remote_head(self) -> str:
        return git(self.remote, "rev-parse", "main")

    def last_commit(self) -> tuple[str, str]:
        line = git(self.remote, "log", "-1", "--format=%s|%ae", "main")
        subject, _, email = line.partition("|")
        return subject, email

    def run(self, scenario: str, event: str = "schedule", force: bool = False) -> RunResult:
        self.apple.requests.clear()
        result = self.runner.run(event, force=force)
        self.timings.append((scenario, result.seconds))
        return result

    def first_run(self) -> None:
        name = "First scheduled run"
        self.apple.behaviour.missing_lookup_ids = set(MISSING_IDS)
        result = self.run(name)
        day = self.work / "data" / "raw" / self.today
        charts = read_rows(self.work / "data" / "charts.csv")
        metrics = read_rows(self.work / "data" / "app_metrics.csv")
        subject, email = self.last_commit()
        agents = {r.user_agent for r in self.apple.requests}
        self.check(name, "the run succeeds", result.conclusion == "success")
        self.check(
            name,
            "both charts and the Lookup facts are saved",
            all(
                (day / f"in-{kind}.json").exists() for kind in ("top-free", "top-paid", "lookup", "manifest")
            ),
        )
        self.check(name, f"charts.csv holds {2 * CHART_SIZE} rows", len(charts) == 2 * CHART_SIZE)
        self.check(
            name, "apps Apple cannot find are left out of app_metrics.csv", len(metrics) == 2 * CHART_SIZE - 2
        )
        self.check(
            name, "the summary reports join coverage", "Facts are saved for 198 of 200 apps" in result.summary
        )
        self.check(
            name,
            "Lookup needs just 2 calls of 100 apps",
            len(self.apple.requests_to("lookup", "/lookup?")) == 2,
        )
        self.check(name, "the run finishes in under 5 seconds", result.seconds < 5)
        reports = self.work / "reports"
        published = all((reports / file).exists() for file in (f"{self.today}.md", "README.md"))
        self.check(name, "the radar report and index are published", published)
        first_report = (reports / f"{self.today}.md").read_text(encoding="utf-8")
        self.check(
            name,
            "the report maps Indian private companies",
            "## Indian private companies on the charts" in first_report,
        )
        registry = read_rows(self.work / "data" / "apps.csv")
        self.check(name, "the app registry lists all 200 apps", len(registry) == 2 * CHART_SIZE)
        committed = git(self.remote, "show", "--stat", "--format=", "main")
        self.check(name, "the commit carries the reports too", f"reports/{self.today}.md" in committed)
        self.check(name, "the fallback host is never contacted", not self.apple.requests_to("feed-fallback"))
        self.check(
            name,
            "every request names the project",
            agents == {f"breakout-radar/{__version__} (+{SERVER_URL}/{REPOSITORY})"},
        )
        self.check(
            name,
            "the bot commits the snapshot",
            subject == f"data: snapshot for {self.today} IST" and email == BOT_EMAIL,
        )

    def catch_up_run(self) -> None:
        name = "Evening catch-up run"
        head = self.remote_head()
        result = self.run(name)
        self.check(name, "the run succeeds", result.conclusion == "success")
        self.check(name, "nothing is fetched again", not self.apple.requests)
        self.check(
            name,
            "nothing new is committed",
            "No new data to commit." in result.logs.get("Commit new data", ""),
        )
        self.check(name, "the remote is unchanged", self.remote_head() == head)

    def forced_run(self) -> None:
        name = "Manual run with force"
        head = self.remote_head()
        time.sleep(1.1)  # Apple stamps each response, so a later fetch differs byte for byte.
        result = self.run(name, event="workflow_dispatch", force=True)
        self.check(name, "the run succeeds", result.conclusion == "success")
        self.check(
            name,
            "the force input reaches the logger",
            len(self.apple.requests_to(fragment="/apps.json")) == 2,
        )
        self.check(name, "the refreshed snapshot is pushed", self.remote_head() != head)

    def primary_host_errors(self) -> None:
        name = "Primary feed host errors"
        self.apple.behaviour.feed_status = {"feed-primary": 404}
        result = self.run(name, event="workflow_dispatch", force=True)
        manifest = json.loads(
            (self.work / "data" / "raw" / self.today / "in-manifest.json").read_text(encoding="utf-8")
        )
        sources = {entry["source"] for entry in manifest["charts"].values()}
        self.apple.behaviour.feed_status = {}
        self.check(name, "the run succeeds", result.conclusion == "success")
        self.check(
            name,
            "both charts come from the fallback host",
            all(s.startswith(self.apple.origin("feed-fallback")) for s in sources),
        )

    def lookup_closed_by_robots(self) -> None:
        name = "Lookup closed by robots.txt"
        self.apple.behaviour.lookup_robots = b"User-agent: *\nDisallow: /lookup\n"
        result = self.run(name, event="workflow_dispatch", force=True)
        self.apple.behaviour.lookup_robots = ITUNES_ROBOTS
        self.check(name, "the run still succeeds", result.conclusion == "success")
        self.check(name, "no Lookup call is made", not self.apple.requests_to("lookup", "/lookup?"))
        self.check(name, "the summary explains the skip", "Enrichment status: skipped" in result.summary)

    def next_morning_outage(self) -> None:
        name = "Next morning, Apple outage"
        self.yesterday = shift_history_back_one_day(self.work, self.today)
        self.apple.behaviour.day = 2
        head = self.remote_head()
        self.apple.behaviour.feed_status = {"feed-primary": 404, "feed-fallback": 404}
        result = self.run(name)
        self.apple.behaviour.feed_status = {}
        kept = sorted(p.name for p in (self.work / "data" / "raw" / self.yesterday).iterdir())
        self.check(name, "the logger step fails", result.outcomes.get("log") == "failure")
        self.check(name, "the commit step still runs", result.outcomes.get("Commit new data") == "success")
        self.check(name, "the run fails, so GitHub sends an email", result.conclusion == "failure")
        self.check(name, "the failure is raised as an annotation", "::error::" in result.logs.get("log", ""))
        self.check(
            name,
            "nothing is committed and history is intact",
            self.remote_head() == head
            and kept == ["in-lookup.json", "in-manifest.json", "in-top-free.json", "in-top-paid.json"],
        )

    def next_evening_recovery(self) -> None:
        name = "Next evening, catch-up recovers"
        head = self.remote_head()
        result = self.run(name)
        charts = read_rows(self.work / "data" / "charts.csv")
        metrics = read_rows(self.work / "data" / "app_metrics.csv")
        dates = {row["date_ist"] for row in charts}
        counts = {row["date_ist"]: row["rating_count"] for row in metrics if row["app_id"] == "6600000005"}
        self.check(name, "the run succeeds", result.conclusion == "success")
        self.check(name, "the gap is filled and pushed", self.remote_head() != head)
        self.check(
            name,
            "the tables now span two days",
            dates == {self.yesterday, self.today} and len(charts) == 4 * CHART_SIZE,
        )
        self.check(
            name, "three new apps per chart are flagged", "first time in this history: 6" in result.summary
        )
        self.check(name, "rating counts form a daily series", len(set(counts.values())) == 2)
        report = (self.work / "reports" / f"{self.today}.md").read_text(encoding="utf-8")
        newcomers = report.split("## New to the charts", 1)[-1].split("## ", 1)[0]
        self.check(name, "the report names all six newcomers", newcomers.count("| [") == 6)
        self.check(
            name,
            "the report opens with the headline",
            "6 apps entered the charts for the first time" in report,
        )
        index = (self.work / "reports" / "README.md").read_text(encoding="utf-8")
        newest_first = index.index(f"{self.today}.md") < index.index(f"{self.yesterday}.md")
        self.check(name, "the index lists both days, newest first", newest_first)

    def data_quality(self) -> None:
        name = "Final data quality"
        charts = read_rows(self.work / "data" / "charts.csv")
        metrics = read_rows(self.work / "data" / "app_metrics.csv")
        groups: dict[tuple[str, str], list[int]] = {}
        for row in charts:
            groups.setdefault((row["date_ist"], row["chart"]), []).append(int(row["rank"]))
        chart_keys = [(r["date_ist"], r["country"], r["chart"], r["app_id"]) for r in charts]
        metric_keys = {(r["date_ist"], r["country"], r["app_id"]) for r in metrics}
        charted = {(r["date_ist"], r["country"], r["app_id"]) for r in charts}
        raw_texts = [
            p.read_text(encoding="utf-8") for p in (self.work / "data" / "raw").rglob("*-lookup.json")
        ]
        authors = git(self.remote, "log", "--format=%ae|%s", "main").splitlines()
        self.check(
            name,
            "ranks run 1 to 100 in every chart and day",
            all(sorted(ranks) == list(range(1, CHART_SIZE + 1)) for ranks in groups.values()),
        )
        self.check(name, "no app appears twice in a chart on a day", len(chart_keys) == len(set(chart_keys)))
        self.check(name, "every metrics row matches a charted app", metric_keys <= charted)
        self.check(
            name,
            "dates and timestamps share one format",
            all(
                _ISO_DATE.fullmatch(r["release_date"]) and _ISO_UTC.fullmatch(r["feed_timestamp_utc"])
                for r in charts
            )
            and all(_ISO_DATE.fullmatch(r["current_version_release_date"]) for r in metrics),
        )
        self.check(
            name, "App Store links carry no tracking parameters", all("?" not in r["url"] for r in metrics)
        )
        self.check(
            name,
            "no creative text is stored",
            not any("description" in t or "releaseNotes" in t for t in raw_texts),
        )
        self.check(
            name,
            "every data commit comes from the bot",
            all(line.startswith(BOT_EMAIL) for line in authors if "|data: snapshot" in line),
        )

    def raw_bytes_per_day(self) -> int:
        day = self.work / "data" / "raw" / self.today
        return sum(path.stat().st_size for path in day.iterdir())


def joined_sample(work: Path, date: str, size: int = 5) -> str:
    """Show the top of today's free chart joined to its Lookup facts on the shared key."""
    metrics = {
        (r["date_ist"], r["country"], r["app_id"]): r for r in read_rows(work / "data" / "app_metrics.csv")
    }
    columns = ("rank", "app_id", "name", "primary_genre", "rating_count", "languages")
    rows: list[list[str]] = []
    for chart_row in read_rows(work / "data" / "charts.csv"):
        if chart_row["date_ist"] == date and chart_row["chart"] == "top-free" and len(rows) < size:
            facts = metrics.get((chart_row["date_ist"], chart_row["country"], chart_row["app_id"]), {})
            rows.append(
                [
                    chart_row["rank"],
                    chart_row["app_id"],
                    chart_row["name"],
                    *(facts.get(c, "") for c in columns[3:]),
                ]
            )
    widths = [max(len(column), *(len(row[i]) for row in rows)) for i, column in enumerate(columns)]
    lines = ["  ".join(column.ljust(width) for column, width in zip(columns, widths, strict=True))]
    lines += ["  ".join(value.ljust(width) for value, width in zip(row, widths, strict=True)) for row in rows]
    return "\n".join(lines)


def worth_a_look(work: Path, date: str, rows: int = 5) -> str:
    """Return the shortlist table from a day's report, as its Markdown source."""
    lines = (work / "reports" / f"{date}.md").read_text(encoding="utf-8").splitlines()
    start = lines.index("## Worth a look") + 2
    return "\n".join(lines[start : start + 2 + rows])


def _table(checks: list[Check]) -> str:
    width = max(len(c.scenario) for c in checks)
    lines = [f"{'Scenario':<{width}}  {'Result':<6}  Check", f"{'-' * width}  {'-' * 6}  {'-' * 50}"]
    lines += [f"{c.scenario:<{width}}  {'PASS' if c.passed else 'FAIL':<6}  {c.expectation}" for c in checks]
    return "\n".join(lines)


def main() -> int:
    scenarios: list[Callable[[Simulation], None]] = [
        Simulation.first_run,
        Simulation.catch_up_run,
        Simulation.forced_run,
        Simulation.primary_host_errors,
        Simulation.lookup_closed_by_robots,
        Simulation.next_morning_outage,
        Simulation.next_evening_recovery,
        Simulation.data_quality,
    ]
    with (
        tempfile.TemporaryDirectory(prefix="breakout-radar-sim-") as tmp,
        FakeAppleServers(Behaviour()) as apple,
    ):
        simulation = Simulation(Path(tmp), apple)
        version = sys.version.split()[0]
        print(f"Replaying {WORKFLOW.relative_to(REPO)} with Python {version} for {simulation.today} (IST).\n")
        for scenario in scenarios:
            scenario(simulation)
        print(_table(simulation.checks))
        passed = sum(c.passed for c in simulation.checks)
        timings = ", ".join(f"{name} {seconds:.1f}s" for name, seconds in simulation.timings)
        raw_bytes = simulation.raw_bytes_per_day()
        total = len(simulation.checks)
        print(f"\n{passed} of {total} checks passed. Raw data for one day: {raw_bytes:,} bytes.")
        print(f"Run times: {timings}.")
        print("\nTop of today's free chart, joined to its facts on (date_ist, country, app_id):\n")
        print(joined_sample(simulation.work, simulation.today))
        print(f"\nThe 'Worth a look' section of reports/{simulation.today}.md:\n")
        print(worth_a_look(simulation.work, simulation.today))
        return 0 if passed == len(simulation.checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
