"""Turns the tables into radar signals: picks, the Indian company landscape, movers and a registry.

Everything here is a pure function of the CSV tables, so every report and the
registry can be rebuilt for the whole history at any time, like the tables.
"""

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from breakout_radar.models import Pick
from breakout_radar.signals import (
    ai_terms,
    days_since,
    describe_age,
    indian_languages,
    indian_private_company,
    is_emerging,
    is_very_early,
)

# Ranks move a lot within hours. Between two live captures 31 minutes apart on 22 December
# 2026, half of the Top Free chart moved 5 or more places. A move therefore counts only when
# it at least halves or doubles the rank, which flagged 5 percent of Top Free apps as climbers
# and none as fallers on that pair, against 13 and 20 percent under cut-offs of 5 and 10 places.
# The report text says halved and doubled, so RANK_FACTOR stays at 2.
MIN_CLIMB = 5
MIN_FALL = 10
RANK_FACTOR = 2
# Every app that left a chart between those two captures was ranked 82 or lower, so exits
# from the bottom quarter are routine churn rather than news.
DROP_MAX_RANK = 75
# So few people buy apps that a handful of purchases can chart one in Top Paid, as an
# 8-rating utility at 27 showed, so only Top Free can flag an app as very early.
VERY_EARLY_CHART = "top-free"
MIN_RATING_BASE = 50
NOTABLE_RATING_GROWTH = 0.05
SECTION_SIZE = 10
LANDSCAPE_SIZE = 40

CHART_LABELS = {"top-free": "Top Free", "top-paid": "Top Paid"}

Row = Mapping[str, str]


def chart_label(chart: str) -> str:
    return CHART_LABELS.get(chart, chart.replace("-", " ").title())


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value else None
    except ValueError:
        return None


def _split(value: str | None) -> tuple[str, ...]:
    return tuple(part for part in (value or "").split("|") if part)


@dataclass(frozen=True)
class Move:
    """One app's place in one chart, compared with the previous capture."""

    app_id: str
    name: str
    url: str
    chart: str
    rank: int | None
    previous_rank: int | None
    developer: str = ""
    release_date: str = ""

    @property
    def change(self) -> int | None:
        """Places gained since the previous capture, negative for a fall."""
        if self.rank is None or self.previous_rank is None:
            return None
        return self.previous_rank - self.rank

    @property
    def climbed(self) -> bool:
        """Whether the rank at least halved and gained MIN_CLIMB places since the previous capture."""
        if self.rank is None or self.previous_rank is None:
            return False
        return self.previous_rank - self.rank >= MIN_CLIMB and self.previous_rank >= RANK_FACTOR * self.rank

    @property
    def fell(self) -> bool:
        """Whether the rank at least doubled and lost MIN_FALL places since the previous capture."""
        if self.rank is None or self.previous_rank is None:
            return False
        return self.rank - self.previous_rank >= MIN_FALL and self.rank >= RANK_FACTOR * self.previous_rank


@dataclass(frozen=True)
class RatingGrowth:
    app_id: str
    name: str
    url: str
    ratings: int
    previous: int

    @property
    def change(self) -> int:
        return self.ratings - self.previous

    @property
    def share(self) -> float:
        return self.change / self.previous


@dataclass(frozen=True)
class Profile:
    """Everything the radar knows about one app on one day, gathered in one place."""

    move: Move
    is_new: bool
    genre: str
    age_days: int | None
    ratings: int | None
    indian: bool
    ai: tuple[str, ...]
    languages: tuple[str, ...]
    label: str = ""

    @property
    def emerging(self) -> bool:
        return is_emerging(self.age_days, self.ratings)

    @property
    def very_early(self) -> bool:
        return self.move.chart == VERY_EARLY_CHART and is_very_early(self.age_days, self.ratings)

    def signals(self) -> tuple[str, ...]:
        """Short labels for the landscape table."""
        found = []
        if self.is_new:
            found.append("New")
        if self.emerging:
            found.append("Emerging")
        if self.very_early:
            found.append("Very early")
        if self.ai:
            found.append("Mentions AI")
        if self.languages:
            found.append(
                f"{len(self.languages)} Indian languages" if len(self.languages) > 1 else "1 Indian language"
            )
        return tuple(found)


@dataclass(frozen=True)
class WatchItem:
    app_id: str
    label: str
    name: str
    url: str
    chart: str
    rank: int | None
    change: int | None
    last_seen: str


@dataclass(frozen=True)
class RadarDay:
    date: str
    previous_date: str | None
    country: str
    charted_apps: int
    picks: tuple[Pick, ...]
    indian_companies: tuple[Profile, ...]
    indian_company_count: int
    watchlist: tuple[WatchItem, ...]
    new_entrants: tuple[Move, ...]
    climbers: tuple[Move, ...]
    fallers: tuple[Move, ...]
    returning: tuple[Move, ...]
    dropped: tuple[Move, ...]
    rating_growth: tuple[RatingGrowth, ...]

    @property
    def headline(self) -> str:
        picks = len(self.picks)
        verb = "is" if picks == 1 else "are"
        if self.previous_date is None:
            return (
                f"First capture of {_count(self.charted_apps, 'charted app')}, including "
                f"{self.indian_company_count} from Indian private companies. Movement signals start with "
                f"the next capture, and {_count(picks, 'young app')} {verb} worth a look."
            )
        climbers = len(self.climbers)
        return (
            f"{_count(len(self.new_entrants), 'app')} entered the charts for the first time, "
            f"{climbers} at least halved {'its' if climbers == 1 else 'their'} rank, and "
            f"{picks} Indian private {'company' if picks == 1 else 'companies'} {verb} worth a look."
        )


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


class History:
    """Indexes the tables once, so analysing every day stays fast."""

    def __init__(
        self,
        charts: Sequence[Row],
        metrics: Sequence[Row],
        country: str,
        watchlist: Mapping[str, str] | None = None,
    ) -> None:
        self.country = country
        self.watchlist = dict(watchlist or {})
        self.ranks: dict[tuple[str, str], dict[str, int]] = {}
        self.rows: dict[tuple[str, str, str], Row] = {}
        self.first_seen: dict[str, str] = {}
        self.facts: dict[str, list[tuple[str, Row]]] = {}
        for row in sorted((r for r in charts if r["country"] == country), key=lambda r: r["date_ist"]):
            rank = _int(row["rank"])
            if rank is None:
                continue
            date, chart, app_id = row["date_ist"], row["chart"], row["app_id"]
            self.ranks.setdefault((date, chart), {})[app_id] = rank
            self.rows[(date, chart, app_id)] = row
            self.first_seen.setdefault(app_id, date)
        for row in sorted((r for r in metrics if r["country"] == country), key=lambda r: r["date_ist"]):
            self.facts.setdefault(row["app_id"], []).append((row["date_ist"], row))
        self.dates = sorted({date for date, _ in self.ranks})
        self.charts = sorted({chart for _, chart in self.ranks})

    def previous_date(self, date: str) -> str | None:
        return max((d for d in self.dates if d < date), default=None)

    def facts_until(self, app_id: str, date: str, *, inclusive: bool = True) -> Row | None:
        """Return the latest facts dated on or before ``date``, or strictly before it."""
        found = None
        for fact_date, row in self.facts.get(app_id, []):
            if fact_date < date or (inclusive and fact_date == date):
                found = row
        return found

    def profile(self, move: Move, date: str, previous: str | None) -> Profile:
        facts = self.facts_until(move.app_id, date) or {}
        return Profile(
            move=move,
            is_new=previous is not None and self.first_seen[move.app_id] == date,
            genre=facts.get("primary_genre", ""),
            age_days=days_since(move.release_date or facts.get("release_date", ""), date),
            ratings=_int(facts.get("rating_count")),
            indian=indian_private_company(facts.get("seller"), facts.get("developer"), move.developer),
            ai=tuple(dict.fromkeys((*_split(facts.get("ai_terms")), *ai_terms(move.name)))),
            languages=indian_languages(_split(facts.get("languages"))),
            label=self.watchlist.get(move.app_id, ""),
        )


def analyse(history: History, date: str) -> RadarDay:
    """Return the radar signals for one day of the history."""
    previous = history.previous_date(date)
    moves: list[Move] = []
    dropped: list[Move] = []
    for chart in history.charts:
        today = history.ranks.get((date, chart), {})
        for app_id, rank in today.items():
            before = history.ranks.get((previous, chart), {}).get(app_id) if previous else None
            moves.append(_move(history.rows[(date, chart, app_id)], chart, rank, before))
        if previous is not None:
            for app_id, last_rank in history.ranks.get((previous, chart), {}).items():
                if app_id not in today and last_rank <= DROP_MAX_RANK:
                    dropped.append(_move(history.rows[(previous, chart, app_id)], chart, None, last_rank))
    best = _best_move_per_app(moves)
    profiles = {app_id: history.profile(move, date, previous) for app_id, move in best.items()}
    new: list[Move] = []
    returning: list[Move] = []
    if previous is not None:
        new = sorted((p.move for p in profiles.values() if p.is_new), key=_by_rank)
        returning = [m for m in moves if m.previous_rank is None and history.first_seen[m.app_id] < date]
    climbers = [m for m in moves if m.climbed]
    fallers = [m for m in moves if m.fell]
    growth = _rating_growth(history, best, date)
    indian = sorted(
        (p for p in profiles.values() if p.indian), key=lambda p: (p.move.chart, _by_rank(p.move))
    )
    return RadarDay(
        date=date,
        previous_date=previous,
        country=history.country,
        charted_apps=len(best),
        picks=tuple(_picks(profiles, moves, growth, previous)[:SECTION_SIZE]),
        indian_companies=tuple(indian[:LANDSCAPE_SIZE]),
        indian_company_count=len(indian),
        watchlist=tuple(_watchlist(history, best, date)),
        new_entrants=tuple(new[:SECTION_SIZE]),
        climbers=tuple(sorted(climbers, key=lambda m: (-(m.change or 0), _by_rank(m)))[:SECTION_SIZE]),
        fallers=tuple(sorted(fallers, key=lambda m: ((m.change or 0), _by_rank(m)))[:SECTION_SIZE]),
        returning=tuple(sorted(returning, key=_by_rank)[:SECTION_SIZE]),
        dropped=tuple(sorted(dropped, key=lambda m: m.previous_rank or 0)[:SECTION_SIZE]),
        rating_growth=tuple(growth[:SECTION_SIZE]),
    )


def _move(row: Row, chart: str, rank: int | None, previous_rank: int | None) -> Move:
    return Move(
        app_id=row["app_id"],
        name=row["name"],
        url=row["url"],
        chart=chart,
        rank=rank,
        previous_rank=previous_rank,
        developer=row["developer"],
        release_date=row["release_date"],
    )


def _by_rank(move: Move) -> int:
    return move.rank if move.rank is not None else 10_000


def _best_move_per_app(moves: Sequence[Move]) -> dict[str, Move]:
    best: dict[str, Move] = {}
    for move in moves:
        if move.app_id not in best or _by_rank(move) < _by_rank(best[move.app_id]):
            best[move.app_id] = move
    return best


def _rating_growth(history: History, best: Mapping[str, Move], date: str) -> list[RatingGrowth]:
    growth = []
    for app_id, move in best.items():
        today = history.facts_until(app_id, date)
        before = history.facts_until(app_id, date, inclusive=False)
        if not today or not before or today["date_ist"] != date:
            continue
        ratings, previous = _int(today["rating_count"]), _int(before["rating_count"])
        if (
            ratings is not None
            and previous is not None
            and previous >= MIN_RATING_BASE
            and ratings > previous
        ):
            growth.append(RatingGrowth(app_id, move.name, move.url, ratings, previous))
    return sorted(growth, key=lambda g: (-g.change, g.app_id))


def _picks(
    profiles: Mapping[str, Profile],
    moves: Sequence[Move],
    growth: Sequence[RatingGrowth],
    previous: str | None,
) -> list[Pick]:
    """Pick Indian private companies with momentum, or young ones on a first capture."""
    biggest_climb: dict[str, Move] = {}
    for move in moves:
        current = biggest_climb.get(move.app_id)
        if move.climbed and (current is None or (move.change or 0) > (current.change or 0)):
            biggest_climb[move.app_id] = move
    growth_by_app = {g.app_id: g for g in growth}
    scored = []
    for app_id, profile in profiles.items():
        climb = biggest_climb.get(app_id)
        rise = growth_by_app.get(app_id)
        rising = rise is not None and rise.share >= NOTABLE_RATING_GROWTH
        momentum = profile.is_new or climb is not None or rising
        # Movement cannot be measured on a first capture, so only young apps qualify then.
        young = profile.emerging or profile.very_early
        if not profile.indian or not (young if previous is None else momentum):
            continue
        reasons: list[str] = []
        if profile.is_new:
            reasons.append("New to the charts")
        if climb is not None:
            reasons.append(f"Up {climb.change} places in {chart_label(climb.chart)}")
        if rise is not None and rising:
            reasons.append(f"Ratings up {rise.share:.0%} since the last capture")
        if profile.emerging and profile.age_days is not None and profile.ratings is not None:
            reasons.append(f"Emerging, {describe_age(profile.age_days)} old with {profile.ratings:,} ratings")
        if profile.very_early and profile.age_days is not None and profile.ratings is not None:
            age, ratings = describe_age(profile.age_days), _count(profile.ratings, "rating")
            reasons.append(f"Very early, {age} old with only {ratings}")
        if profile.ai:
            reasons.append("Mentions AI")
        if profile.languages:
            reasons.append(f"Available in {_count(len(profile.languages), 'Indian language')}")
        key = (
            0 if profile.emerging else 1 if profile.very_early else 2,
            not profile.is_new,
            not profile.ai,
            -len(profile.languages),
            -(climb.change or 0) if climb else 0,
            _by_rank(profile.move),
        )
        move = profile.move
        scored.append((key, Pick(app_id, move.name, move.url, move.chart, move.rank or 0, tuple(reasons))))
    return [pick for _, pick in sorted(scored, key=lambda item: item[0])]


def _watchlist(history: History, best: Mapping[str, Move], date: str) -> list[WatchItem]:
    items = []
    for app_id, label in history.watchlist.items():
        seen = [(d, c) for (d, c, a) in history.rows if a == app_id and d <= date]
        if not seen:
            continue
        last_date, last_chart = max(seen)
        move = best.get(app_id)
        row = history.rows[(last_date, last_chart, app_id)]
        items.append(
            WatchItem(
                app_id=app_id,
                label=label,
                name=row["name"],
                url=row["url"],
                chart=move.chart if move else last_chart,
                rank=move.rank if move else None,
                change=move.change if move else None,
                last_seen=last_date,
            )
        )
    return sorted(items, key=lambda item: (item.rank is None, item.rank or 0, item.name))


REGISTRY_COLUMNS = (
    "app_id",
    "country",
    "name",
    "developer",
    "seller",
    "primary_genre",
    "indian_private_company",
    "indian_languages",
    "ai_terms",
    "emerging",
    "very_early",
    "release_date",
    "first_seen",
    "last_seen",
    "days_on_chart",
    "on_latest_chart",
    "latest_rank",
    "latest_chart",
    "best_rank",
    "best_chart",
    "rating_count",
    "version",
    "version_updates",
    "watchlist_label",
    "url",
)


def registry(history: History, latest: str) -> list[list[str]]:
    """Return one row per app ever charted, with apps on the ``latest`` capture first."""
    appearances: dict[str, list[tuple[str, str, int]]] = {}
    for (date, chart), ranks in history.ranks.items():
        for app_id, rank in ranks.items():
            appearances.setdefault(app_id, []).append((date, chart, rank))
    rows = []
    for app_id, seen in appearances.items():
        dates = sorted({date for date, _, _ in seen})
        _, best_chart, best_rank = min(seen, key=lambda s: (s[2], s[0]))
        today = min(((rank, chart) for date, chart, rank in seen if date == latest), default=None)
        last_date, last_chart, _ = max(seen, key=lambda s: (s[0], -s[2]))
        latest_row = history.rows[(last_date, last_chart, app_id)]
        reference = latest if latest >= last_date else last_date
        profile = history.profile(_move(latest_row, last_chart, None, None), reference, None)
        facts = history.facts_until(app_id, latest) or {}
        versions = {row["version"] for _, row in history.facts.get(app_id, []) if row["version"]}
        values = {
            "app_id": app_id,
            "country": history.country,
            "name": latest_row["name"],
            "developer": latest_row["developer"],
            "seller": facts.get("seller", ""),
            "primary_genre": facts.get("primary_genre", ""),
            "indian_private_company": "yes" if profile.indian else "no",
            "indian_languages": "|".join(profile.languages),
            "ai_terms": "|".join(profile.ai),
            "emerging": "yes" if profile.emerging else "no",
            "very_early": "yes" if profile.very_early else "no",
            "release_date": latest_row["release_date"],
            "first_seen": dates[0],
            "last_seen": dates[-1],
            "days_on_chart": str(len(dates)),
            "on_latest_chart": "yes" if today else "no",
            "latest_rank": str(today[0]) if today else "",
            "latest_chart": today[1] if today else "",
            "best_rank": str(best_rank),
            "best_chart": best_chart,
            "rating_count": facts.get("rating_count", ""),
            "version": facts.get("version", ""),
            "version_updates": str(max(len(versions) - 1, 0)),
            "watchlist_label": history.watchlist.get(app_id, ""),
            "url": latest_row["url"],
        }
        newest_first = -dt.date.fromisoformat(dates[-1]).toordinal()
        sort_key = (0 if today else 1, today[0] if today else 0, newest_first, best_rank, app_id)
        rows.append((sort_key, [values[column] for column in REGISTRY_COLUMNS]))
    return [row for _, row in sorted(rows, key=lambda item: item[0])]
