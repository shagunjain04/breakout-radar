"""Typed results that flow between the pipeline stages."""

from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any


class ChartStatus(StrEnum):
    FETCHED = "fetched"
    ALREADY_SAVED = "already saved"
    FAILED = "failed"


class EnrichmentStatus(StrEnum):
    OK = "ok"
    PARTIAL = "partial"
    ALREADY_SAVED = "already saved"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass(frozen=True)
class ChartOutcome:
    """What happened to one chart in one run."""

    chart: str
    status: ChartStatus
    apps: int | None = None
    source: str | None = None


@dataclass(frozen=True)
class EnrichmentOutcome:
    """What happened in the Lookup API step of one run."""

    status: EnrichmentStatus
    detail: str = ""
    requested: int = 0
    saved: int = 0
    not_found: int = 0
    failed_batches: int = 0
    records_total: int = 0

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-ready dictionary for the day's manifest."""
        return {**asdict(self), "status": self.status.value}


@dataclass(frozen=True)
class TableStats:
    """Row counts from one rebuild of the CSV tables, with join coverage for the latest day."""

    chart_rows: int
    metric_rows: int
    new_apps: int
    charted_apps: int = 0
    apps_with_facts: int = 0


@dataclass(frozen=True)
class Pick:
    """An app worth a look, with every signal that fired for it."""

    app_id: str
    name: str
    url: str
    chart: str
    rank: int
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class RadarSummary:
    """What the run report needs to know about the radar for the latest day."""

    headline: str
    report: Path
    picks: tuple[Pick, ...]


@dataclass(frozen=True)
class RunReport:
    """The result of one snapshot run, used for the exit code and for reporting."""

    date_ist: str
    country: str
    charts: tuple[ChartOutcome, ...]
    enrichment: EnrichmentOutcome | None
    tables: TableStats | None
    radar: RadarSummary | None = None

    @property
    def missing_charts(self) -> tuple[str, ...]:
        return tuple(outcome.chart for outcome in self.charts if outcome.status is ChartStatus.FAILED)

    @property
    def exit_code(self) -> int:
        """Return 0 only when every chart is saved and the tables and radar were rebuilt."""
        healthy = not self.missing_charts and self.tables is not None and self.radar is not None
        return 0 if healthy else 1
