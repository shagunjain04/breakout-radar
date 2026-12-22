"""On-disk layout and safe file writes.

Every path the project reads or writes is defined here, so the layout has a
single source of truth.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

_DATE_DIR = re.compile(r"\d{4}-\d{2}-\d{2}")
_DATA_FILE = re.compile(r"(?P<country>[a-z]{2})-(?P<kind>[a-z][a-z-]*)\.json")


@dataclass(frozen=True)
class DataFile:
    """A raw file inside a day directory, named ``<country>-<kind>.json``."""

    path: Path
    country: str
    kind: str


@dataclass(frozen=True)
class DataLayout:
    """Paths under the data directory."""

    root: Path

    @property
    def raw_root(self) -> Path:
        return self.root / "raw"

    @property
    def charts_table(self) -> Path:
        return self.root / "charts.csv"

    @property
    def metrics_table(self) -> Path:
        return self.root / "app_metrics.csv"

    def day_dir(self, date: str) -> Path:
        return self.raw_root / date

    def chart_file(self, date: str, country: str, chart: str) -> Path:
        return self.day_dir(date) / f"{country}-{chart}.json"

    def lookup_file(self, date: str, country: str) -> Path:
        return self.day_dir(date) / f"{country}-lookup.json"

    def manifest_file(self, date: str, country: str) -> Path:
        return self.day_dir(date) / f"{country}-manifest.json"

    def day_dirs(self) -> list[Path]:
        """Return every day directory, oldest first."""
        if not self.raw_root.is_dir():
            return []
        return sorted(p for p in self.raw_root.iterdir() if p.is_dir() and _DATE_DIR.fullmatch(p.name))

    @staticmethod
    def data_files(day_dir: Path) -> list[DataFile]:
        """Return the raw files in ``day_dir``, sorted by name."""
        files = []
        for path in sorted(day_dir.iterdir()):
            match = _DATA_FILE.fullmatch(path.name)
            if match:
                files.append(DataFile(path, match["country"], match["kind"]))
        return files


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write via a temporary file so an interrupted run never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def atomic_write_json(path: Path, obj: Any) -> None:
    """Write ``obj`` as stable, human-readable JSON."""
    text = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    atomic_write_bytes(path, text.encode("utf-8"))


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_json_object(path: Path) -> dict[str, Any]:
    """Return the JSON object in ``path``, or an empty dict if it is missing or unusable."""
    try:
        data = read_json(path)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


class Manifest:
    """Provenance for one country on one IST date, saved as ``<country>-manifest.json``."""

    def __init__(self, path: Path, data: dict[str, Any]) -> None:
        self._path = path
        self._data = data
        if not isinstance(self._data.get("charts"), dict):
            self._data["charts"] = {}

    @classmethod
    def load(cls, layout: DataLayout, date: str, country: str) -> Self:
        path = layout.manifest_file(date, country)
        return cls(path, read_json_object(path) or {"date_ist": date, "country": country})

    def chart_entry(self, chart: str) -> dict[str, Any]:
        entry = self._data["charts"].get(chart)
        return entry if isinstance(entry, dict) else {}

    def record_chart(self, chart: str, *, source: str, captured_at: str, apps: int) -> None:
        self._data["charts"][chart] = {"source": source, "captured_at_utc": captured_at, "apps": apps}
        self._save()

    @property
    def has_enrichment(self) -> bool:
        return "lookup" in self._data

    def record_enrichment(self, summary: Mapping[str, Any]) -> None:
        self._data["lookup"] = dict(summary)
        self._save()

    def _save(self) -> None:
        atomic_write_json(self._path, self._data)
