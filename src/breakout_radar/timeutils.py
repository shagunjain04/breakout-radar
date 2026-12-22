"""Time helpers. Snapshots are dated by the India calendar day."""

from datetime import UTC, datetime, timedelta, timezone

# India does not observe daylight saving time, so a fixed offset is exact.
IST = timezone(timedelta(hours=5, minutes=30), name="IST")


def utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC datetime."""
    return datetime.now(UTC)


def _require_aware(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        raise ValueError("expected a timezone-aware datetime")
    return moment


def ist_date(moment: datetime) -> str:
    """Return the India calendar date of ``moment`` as YYYY-MM-DD."""
    return _require_aware(moment).astimezone(IST).date().isoformat()


def utc_stamp(moment: datetime) -> str:
    """Return ``moment`` as an ISO 8601 UTC timestamp with second precision."""
    return _require_aware(moment).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
