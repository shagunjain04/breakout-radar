"""Settings, defaults and input validation.

Every value a run needs lives in one frozen ``Settings`` object. Tests build
settings directly instead of patching module globals.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from breakout_radar import __version__

PRODUCT_TOKEN = "breakout-radar"

DEFAULT_FEED_HOSTS = (
    "https://rss.marketingtools.apple.com",
    "https://rss.applemarketingtools.com",
)
DEFAULT_LOOKUP_BASE = "https://itunes.apple.com"
DEFAULT_CHARTS = ("top-free", "top-paid")
FEED_LIMITS = (10, 25, 50, 100)

# The storage layout reserves these names for its own files.
RESERVED_KINDS = frozenset({"lookup", "manifest"})

_COUNTRY_CODE = re.compile(r"[a-z]{2}")
_CHART_NAME = re.compile(r"[a-z][a-z-]*")


def validate_country(value: str) -> str:
    """Return ``value`` if it is a two-letter lowercase App Store country code."""
    if not _COUNTRY_CODE.fullmatch(value):
        raise ValueError(f"'{value}' is not a two-letter App Store country code, such as 'in'")
    return value


def validate_chart(value: str) -> str:
    """Return ``value`` if it is a safe chart name, such as 'top-free'."""
    if not _CHART_NAME.fullmatch(value) or value in RESERVED_KINDS:
        raise ValueError(f"'{value}' is not a valid chart name, such as 'top-free'")
    return value


def validate_origin(value: str) -> str:
    """Return ``value`` if it is a bare http or https origin, such as https://example.com."""
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError(f"'{value}' must start with http:// or https://")
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ValueError(f"'{value}' must be a bare origin, such as https://example.com")
    return value


@dataclass(frozen=True)
class Settings:
    """Everything one run needs. Invalid values raise ValueError on construction."""

    data_dir: Path = Path("data")
    reports_dir: Path | None = None
    country: str = "in"
    charts: tuple[str, ...] = DEFAULT_CHARTS
    limit: int = 100
    force: bool = False
    enrich: bool = True
    feed_hosts: tuple[str, ...] = DEFAULT_FEED_HOSTS
    lookup_base: str = DEFAULT_LOOKUP_BASE
    contact: str | None = None
    # Apple documents roughly 20 Search API calls per minute. Batches of 100 IDs mean a
    # normal day needs two calls, which the burst allowance sends without waiting.
    lookup_batch_size: int = 100
    lookup_calls_per_minute: float = 20.0
    lookup_burst: int = 5
    rate_limit_wait_seconds: float = 60.0

    def __post_init__(self) -> None:
        validate_country(self.country)
        if not self.charts:
            raise ValueError("at least one chart is required")
        if len(set(self.charts)) != len(self.charts):
            raise ValueError("each chart may only be listed once")
        for chart in self.charts:
            validate_chart(chart)
        if self.limit not in FEED_LIMITS:
            raise ValueError(f"limit must be one of {FEED_LIMITS}")
        if not self.feed_hosts:
            raise ValueError("at least one feed host is required")
        for host in self.feed_hosts:
            validate_origin(host)
        validate_origin(self.lookup_base)
        if self.lookup_batch_size < 1 or self.lookup_burst < 1:
            raise ValueError("lookup_batch_size and lookup_burst must be at least 1")
        if self.lookup_calls_per_minute <= 0 or self.rate_limit_wait_seconds < 0:
            raise ValueError("the Lookup rate must be positive and waits cannot be negative")

    @property
    def reports_path(self) -> Path:
        """Reports live next to the data folder unless a folder is set explicitly."""
        return self.reports_dir if self.reports_dir is not None else self.data_dir.parent / "reports"

    @property
    def watchlist_path(self) -> Path:
        """The optional watchlist lives next to the data folder, as watchlist.csv."""
        return self.data_dir.parent / "watchlist.csv"

    @property
    def user_agent(self) -> str:
        """Identify the project to every server it calls, with a contact URL when one is set."""
        base = f"{PRODUCT_TOKEN}/{__version__}"
        return f"{base} (+{self.contact})" if self.contact else base
