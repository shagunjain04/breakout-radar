"""Transparent heuristics that flag apps worth a closer look.

Each heuristic is simple enough to explain in one sentence, and the radar shows
which ones fired for every app. They were tuned on the first live India capture of
22 December 2026, and they point at apps worth a look, not at verdicts.
"""

import re
from collections.abc import Iterable
from datetime import date

# "Private Limited", "Pvt Ltd" and "LLP" mark privately held Indian companies, the
# universe an early-stage investor cares about. Listed Indian companies use a bare
# "Limited", as do UK firms, so that suffix is deliberately not matched.
_INDIAN_PRIVATE = re.compile(r"\b(?:private\s+limited|pvt\.?\s*ltd\.?|llp)(?:\W|$)", re.IGNORECASE)

# ISO 639-1 codes for languages of India, as Apple lists them in languageCodesISO2A.
INDIAN_LANGUAGE_CODES = frozenset(
    {"AS", "BN", "GU", "HI", "KN", "KS", "ML", "MR", "NE", "OR", "PA", "SA", "SD", "TA", "TE", "UR"}
)

# Each label maps to the pattern that finds it. "AI" must be upper case and stand
# alone, so Hinglish words and names such as "Kai" do not match.
_AI_PATTERNS = {
    "AI": re.compile(r"(?<![A-Za-z])A\.?I(?![A-Za-z])"),
    "GPT": re.compile(r"GPT"),
    "LLM": re.compile(r"(?<![A-Za-z])LLMs?(?![A-Za-z])"),
    "artificial intelligence": re.compile(r"\bartificial intelligence\b", re.IGNORECASE),
    "chatbot": re.compile(r"\bchat\s?bots?\b", re.IGNORECASE),
    "generative": re.compile(r"\bgenerative\b", re.IGNORECASE),
    "machine learning": re.compile(r"\bmachine learning\b", re.IGNORECASE),
}

# An emerging app is young and has real traction without incumbent scale. On the first
# live capture, this separated apps such as Supernova AI Spoken English from new apps
# launched by incumbents, which pass 100,000 ratings within months.
EMERGING_MAX_AGE_DAYS = 730
EMERGING_MIN_RATINGS = 1_000
EMERGING_MAX_RATINGS = 100_000


def indian_private_company(*names: str | None) -> bool:
    """Return whether any of the given seller or developer names is an Indian private company."""
    return any(name and _INDIAN_PRIVATE.search(name) for name in names)


def indian_languages(codes: Iterable[str]) -> tuple[str, ...]:
    """Return the languages of India among Apple's language codes, sorted."""
    return tuple(sorted({code.upper() for code in codes} & INDIAN_LANGUAGE_CODES))


def ai_terms(*texts: str | None) -> tuple[str, ...]:
    """Return the AI-related labels found in the given texts, in a stable order."""
    found = {
        label for label, pattern in _AI_PATTERNS.items() for text in texts if text and pattern.search(text)
    }
    return tuple(label for label in _AI_PATTERNS if label in found)


def days_since(release_date: str, today: str) -> int | None:
    """Return the whole days between two YYYY-MM-DD dates, or None if either is unusable."""
    try:
        return (date.fromisoformat(today) - date.fromisoformat(release_date[:10])).days
    except ValueError:
        return None


def is_emerging(age_days: int | None, ratings: int | None) -> bool:
    """Return whether an app is young and has traction below incumbent scale."""
    if age_days is None or ratings is None:
        return False
    return 0 <= age_days <= EMERGING_MAX_AGE_DAYS and EMERGING_MIN_RATINGS <= ratings < EMERGING_MAX_RATINGS


def is_very_early(age_days: int | None, ratings: int | None) -> bool:
    """Return whether an app is young and charting with fewer ratings than an emerging app.

    On the published capture of 22 December 2026, this caught Glatro, a six-month-old fashion
    app at 76 in Top Free with 2 ratings. An install burst from a launch campaign looks the
    same, so the radar presents it as a prompt to check rather than as traction.
    """
    if age_days is None or ratings is None:
        return False
    return 0 <= age_days <= EMERGING_MAX_AGE_DAYS and 0 <= ratings < EMERGING_MIN_RATINGS


def describe_age(age_days: int) -> str:
    """Return an app's age in words, such as '69 days' or '15 months'."""
    if age_days < 90:
        return f"{age_days} days"
    months = round(age_days / 30.44)
    return f"{months} months" if months < 24 else f"{months // 12} years"
