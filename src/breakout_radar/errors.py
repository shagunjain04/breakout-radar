"""Exception hierarchy for breakout-radar."""


class RadarError(Exception):
    """Base class for every error that breakout-radar raises on purpose."""


class FetchError(RadarError):
    """A source could not be reached, or it answered with an unusable status."""


class InvalidResponseError(FetchError):
    """A source answered, but the payload did not have the expected shape."""
