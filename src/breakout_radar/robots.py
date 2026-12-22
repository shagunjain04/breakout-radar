"""Robots exclusion rules, following RFC 9309.

Python's built-in ``urllib.robotparser`` ignores the ``*`` and ``$`` patterns on
Python 3.11 and 3.12, and newer releases rank competing wildcard rules by how much
of the URL matched. This module gives every supported Python version the same
behaviour and ranks rules by their length, as Google's reference parser does.
"""

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Self
from urllib.parse import urlsplit

from breakout_radar.errors import FetchError
from breakout_radar.http_client import HttpClient

LOG = logging.getLogger(__name__)

# RFC 9309 asks parsers to handle at least 500 KiB, and content past that may be ignored.
MAX_ROBOTS_BYTES = 500 * 1024


class RobotsVerdict(Enum):
    ALLOWED = "allowed"
    DISALLOWED = "disallowed"
    # The robots file was unreachable. RFC 9309 treats that as a full disallow.
    UNKNOWN = "unknown"

    def explain(self, url: str) -> str:
        """Return a readable reason for this verdict on ``url``."""
        if self is RobotsVerdict.DISALLOWED:
            return f"robots.txt disallows {url}"
        if self is RobotsVerdict.UNKNOWN:
            return f"robots.txt could not be read for {url}, so it counts as disallowed"
        return f"robots.txt allows {url}"


@dataclass(frozen=True)
class _Rule:
    allow: bool
    path: str
    pattern: re.Pattern[str]

    @classmethod
    def build(cls, allow: bool, path: str) -> Self:
        anchored = path.endswith("$")
        core = path[:-1] if anchored else path
        regex = ".*".join(re.escape(piece) for piece in core.split("*"))
        return cls(allow, path, re.compile(regex + ("$" if anchored else "")))

    @property
    def specificity(self) -> int:
        return len(self.path.encode("utf-8"))


class RobotsRules:
    """The rules that apply to one product token on one host."""

    def __init__(self, rules: Iterable[tuple[bool, str]] = (), *, allow_all: bool = False) -> None:
        self._rules = [_Rule.build(allow, path) for allow, path in rules if path]
        self._allow_all = allow_all

    @classmethod
    def parse(cls, text: str, product_token: str) -> Self:
        """Parse a robots.txt body and keep the group that applies to ``product_token``.

        A group naming the token wins. Otherwise the ``*`` group applies, and with
        neither present every path is allowed.
        """
        groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
        last_line_was_agent = False
        for raw_line in text.lstrip("\ufeff").splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, _, value = (part.strip() for part in line.partition(":"))
            key = key.lower()
            if key == "user-agent":
                if not groups or not last_line_was_agent:
                    groups.append(([], []))
                groups[-1][0].append(value.lower())
                last_line_was_agent = True
            elif key in ("allow", "disallow"):
                if groups:
                    groups[-1][1].append((key == "allow", value))
                last_line_was_agent = False
        token = product_token.lower()
        chosen = [rules for agents, rules in groups if token in agents]
        if not chosen:
            chosen = [rules for agents, rules in groups if "*" in agents]
        return cls(rule for rules in chosen for rule in rules)

    def allows(self, url: str) -> bool:
        """Return whether ``url`` may be fetched.

        The most specific matching rule wins, and an allow rule wins a tie. The cost
        is O(R x L) for R rules and a target of length L, which is trivial here.
        """
        if self._allow_all:
            return True
        parts = urlsplit(url)
        target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        best: _Rule | None = None
        for rule in self._rules:
            if not rule.pattern.match(target):
                continue
            if (
                best is None
                or rule.specificity > best.specificity
                or (rule.specificity == best.specificity and rule.allow)
            ):
                best = rule
        return True if best is None else best.allow


class RobotsPolicy:
    """Reads robots.txt once per host and answers with a verdict for each URL."""

    def __init__(self, client: HttpClient, product_token: str) -> None:
        self._client = client
        self._product_token = product_token
        self._cache: dict[str, RobotsRules | None] = {}
        self._failures: dict[str, str] = {}

    def check(self, url: str) -> RobotsVerdict:
        origin = _origin(url)
        if origin not in self._cache:
            self._cache[origin] = self._load(origin)
        rules = self._cache[origin]
        if rules is None:
            return RobotsVerdict.UNKNOWN
        return RobotsVerdict.ALLOWED if rules.allows(url) else RobotsVerdict.DISALLOWED

    def explain(self, url: str) -> str:
        """Return the reason for this URL's verdict, including why a robots file was unreadable."""
        verdict = self.check(url)
        failure = self._failures.get(_origin(url))
        return f"{verdict.explain(url)}: {failure}" if failure else verdict.explain(url)

    def _load(self, origin: str) -> RobotsRules | None:
        url = f"{origin}/robots.txt"
        try:
            response = self._client.get(url)
        except FetchError as err:
            self._failures[origin] = str(err)
            LOG.warning("Could not read %s, so that host is off limits for this run: %s", url, err)
            return None
        if response.status == 200:
            text = response.body[:MAX_ROBOTS_BYTES].decode("utf-8", errors="replace")
            return RobotsRules.parse(text, self._product_token)
        if 400 <= response.status < 500:
            # RFC 9309 treats a missing or unavailable robots.txt as allowing access.
            return RobotsRules(allow_all=True)
        self._failures[origin] = f"robots.txt answered with HTTP {response.status}"
        LOG.warning(
            "Unexpected HTTP %s for %s, so that host is off limits for this run", response.status, url
        )
        return None


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"
