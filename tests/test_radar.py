"""Tests for the radar analysis, the landscape, the watchlist and the registry."""

import json
import shutil
import unittest

from breakout_radar.publish import read_table
from breakout_radar.radar import REGISTRY_COLUMNS, History, Move, analyse, chart_label, registry
from breakout_radar.tables import CHART_COLUMNS, METRIC_COLUMNS, rebuild_tables
from tests.support import RECORDED, DataDirTestCase

DAY0, DAY1, DAY2, DAY3 = "2026-12-20", "2026-12-21", "2026-12-22", "2026-12-23"
INDIAN, GLOBAL = "Dev Labs Private Limited", "Dev Global Inc."


def chart_row(date: str, chart: str, rank: int, app_id: str, **extra: str) -> dict[str, str]:
    row = dict.fromkeys(CHART_COLUMNS, "")
    row.update(
        date_ist=date,
        country="in",
        chart=chart,
        rank=str(rank),
        app_id=app_id,
        name=f"App {app_id}",
        developer=GLOBAL,
        release_date="2020-01-01",
        url=f"https://apps.apple.com/in/app/id{app_id}",
    )
    row.update(extra)
    return row


def metric_row(date: str, app_id: str, **extra: str) -> dict[str, str]:
    row = dict.fromkeys(METRIC_COLUMNS, "")
    row.update(
        date_ist=date, country="in", app_id=app_id, seller=GLOBAL, rating_count="200000", version="1.0"
    )
    row.update(extra)
    return row


def three_day_history(watchlist: dict[str, str] | None = None) -> History:
    charts = [
        chart_row(DAY0, "top-free", 30, "returner"),
        chart_row(DAY0, "top-free", 1, "steady"),
        chart_row(DAY1, "top-free", 1, "steady"),
        chart_row(DAY1, "top-free", 3, "faller"),
        chart_row(DAY1, "top-free", 4, "leaver"),
        chart_row(DAY1, "top-free", 20, "climber", developer=INDIAN),
        chart_row(DAY1, "top-paid", 1, "paid"),
        chart_row(DAY2, "top-free", 1, "steady"),
        chart_row(DAY2, "top-free", 3, "newcomer", developer=INDIAN, release_date="2026-12-01"),
        chart_row(DAY2, "top-free", 8, "climber", developer=INDIAN),
        chart_row(DAY2, "top-free", 15, "faller"),
        chart_row(DAY2, "top-free", 25, "returner"),
        chart_row(DAY2, "top-free", 40, "global-new", release_date="2026-12-10"),
        chart_row(DAY2, "top-paid", 1, "paid"),
    ]
    metrics = [
        metric_row(DAY1, "steady", rating_count="1000"),
        metric_row(DAY2, "steady", rating_count="1100", version="1.1"),
        metric_row(
            DAY2,
            "newcomer",
            seller=INDIAN,
            rating_count="5000",
            ai_terms="AI|generative",
            languages="EN|HI|TA",
        ),
        metric_row(DAY1, "climber", seller=INDIAN, rating_count="40"),
        metric_row(DAY2, "climber", seller=INDIAN, rating_count="400"),
    ]
    return History(charts, metrics, "in", watchlist)


class AnalyseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.day = analyse(three_day_history(), DAY2)

    def test_compares_with_the_previous_capture(self) -> None:
        self.assertEqual((self.day.previous_date, self.day.charted_apps), (DAY1, 7))

    def test_finds_new_entrants_returners_and_dropouts(self) -> None:
        self.assertEqual([m.app_id for m in self.day.new_entrants], ["newcomer", "global-new"])
        self.assertEqual([m.app_id for m in self.day.returning], ["returner"])
        self.assertEqual([(m.app_id, m.previous_rank) for m in self.day.dropped], [("leaver", 4)])

    def test_measures_climbs_and_falls_against_thresholds(self) -> None:
        self.assertEqual([(m.app_id, m.change) for m in self.day.climbers], [("climber", 12)])
        self.assertEqual([(m.app_id, m.change) for m in self.day.fallers], [("faller", -12)])

    def test_rating_growth_needs_a_meaningful_base(self) -> None:
        self.assertEqual([(g.app_id, g.change) for g in self.day.rating_growth], [("steady", 100)])

    def test_picks_are_indian_private_companies_with_momentum(self) -> None:
        picks = {p.app_id: p for p in self.day.picks}
        self.assertEqual([p.app_id for p in self.day.picks], ["newcomer", "climber"])
        self.assertEqual(
            picks["newcomer"].reasons,
            (
                "New to the charts",
                "Emerging, 21 days old with 5,000 ratings",
                "Mentions AI",
                "Available in 2 Indian languages",
            ),
        )
        self.assertEqual(picks["climber"].reasons, ("Up 12 places in Top Free",))

    def test_global_launches_and_growth_alone_are_not_picks(self) -> None:
        pick_ids = [p.app_id for p in self.day.picks]
        self.assertNotIn("global-new", pick_ids)
        self.assertNotIn("steady", pick_ids)

    def test_landscape_lists_indian_private_companies_by_chart_then_rank(self) -> None:
        self.assertEqual([p.move.app_id for p in self.day.indian_companies], ["newcomer", "climber"])
        self.assertEqual(self.day.indian_company_count, 2)
        self.assertEqual(
            self.day.indian_companies[0].signals(), ("New", "Emerging", "Mentions AI", "2 Indian languages")
        )

    def test_headline_counts_the_signals(self) -> None:
        expected = (
            "2 apps entered the charts for the first time, 1 at least halved its rank, "
            "and 2 Indian private companies are worth a look."
        )
        self.assertEqual(self.day.headline, expected)

    def test_rating_growth_counts_as_momentum_for_an_indian_company(self) -> None:
        history = three_day_history()
        history.facts["steady"][-1] = (DAY2, metric_row(DAY2, "steady", rating_count="1100", seller=INDIAN))
        reasons = next(p.reasons for p in analyse(history, DAY2).picks if p.app_id == "steady")
        self.assertEqual(reasons, ("Ratings up 10% since the last capture",))


class ThresholdTests(unittest.TestCase):
    def test_a_climb_must_halve_the_rank_and_gain_five_places(self) -> None:
        cases = {
            (10, 5): True,
            (10, 6): False,
            (8, 4): False,
            (100, 51): False,
            (100, 50): True,
            (3, 1): False,
        }
        for (before, after), expected in cases.items():
            with self.subTest(before=before, after=after):
                self.assertIs(Move("a", "A", "", "top-free", after, before).climbed, expected)

    def test_a_fall_must_double_the_rank_and_lose_ten_places(self) -> None:
        cases = {
            (10, 20): True,
            (10, 19): False,
            (4, 9): False,
            (20, 40): True,
            (45, 90): True,
            (50, 59): False,
        }
        for (before, after), expected in cases.items():
            with self.subTest(before=before, after=after):
                self.assertIs(Move("a", "A", "", "top-free", after, before).fell, expected)

    def test_moves_need_both_ranks(self) -> None:
        for before, after in ((None, 5), (5, None)):
            move = Move("a", "A", "", "top-free", after, before)
            self.assertEqual((move.climbed, move.fell), (False, False))

    def test_small_moves_are_not_reported(self) -> None:
        charts = [
            chart_row(DAY0, "top-free", 10, "nudger"),
            chart_row(DAY0, "top-free", 30, "slipper"),
            chart_row(DAY0, "top-free", 50, "jumper"),
            chart_row(DAY0, "top-free", 60, "rocket"),
            chart_row(DAY0, "top-free", 20, "sinker"),
            chart_row(DAY1, "top-free", 7, "nudger"),
            chart_row(DAY1, "top-free", 39, "slipper"),
            chart_row(DAY1, "top-free", 45, "jumper"),
            chart_row(DAY1, "top-free", 30, "rocket"),
            chart_row(DAY1, "top-free", 40, "sinker"),
        ]
        day = analyse(History(charts, [], "in"), DAY1)
        self.assertEqual([m.app_id for m in day.climbers], ["rocket"])
        self.assertEqual([m.app_id for m in day.fallers], ["sinker"])

    def test_a_small_climb_is_not_momentum_for_a_pick(self) -> None:
        charts = [
            chart_row(DAY0, "top-free", 50, "drifter", developer=INDIAN),
            chart_row(DAY1, "top-free", 45, "drifter", developer=INDIAN),
        ]
        self.assertEqual(analyse(History(charts, [], "in"), DAY1).picks, ())

    def test_only_exits_from_the_top_75_count_as_dropouts(self) -> None:
        charts = [
            chart_row(DAY0, "top-free", 75, "edge"),
            chart_row(DAY0, "top-free", 76, "churn"),
            chart_row(DAY0, "top-free", 1, "steady"),
            chart_row(DAY1, "top-free", 1, "steady"),
        ]
        self.assertEqual([m.app_id for m in analyse(History(charts, [], "in"), DAY1).dropped], ["edge"])

    def test_a_small_rating_base_is_ignored(self) -> None:
        charts = [chart_row(DAY0, "top-free", 1, "tiny"), chart_row(DAY1, "top-free", 1, "tiny")]
        metrics = [metric_row(DAY0, "tiny", rating_count="10"), metric_row(DAY1, "tiny", rating_count="40")]
        self.assertEqual(analyse(History(charts, metrics, "in"), DAY1).rating_growth, ())


class FirstCaptureTests(unittest.TestCase):
    def test_first_capture_picks_emerging_indian_private_companies_only(self) -> None:
        charts = [
            chart_row(DAY0, "top-free", 1, "emerging", developer=INDIAN, release_date="2025-12-01"),
            chart_row(DAY0, "top-free", 2, "incumbent", developer=INDIAN, release_date="2025-12-01"),
            chart_row(DAY0, "top-free", 3, "global", release_date="2026-12-01"),
        ]
        metrics = [
            metric_row(DAY0, "emerging", rating_count="20000"),
            metric_row(DAY0, "incumbent", rating_count="300000"),
            metric_row(DAY0, "global", rating_count="20000"),
        ]
        day = analyse(History(charts, metrics, "in"), DAY0)
        self.assertIsNone(day.previous_date)
        self.assertEqual((day.new_entrants, day.climbers, day.dropped), ((), (), ()))
        self.assertEqual([p.app_id for p in day.picks], ["emerging"])
        self.assertEqual(
            day.headline,
            "First capture of 3 charted apps, including 2 from Indian private companies. Movement signals "
            "start with the next capture, and 1 young app is worth a look.",
        )

    def test_first_capture_adds_very_early_top_free_apps_after_emerging_ones(self) -> None:
        charts = [
            chart_row(DAY0, "top-free", 76, "early", developer=INDIAN, release_date="2026-06-25"),
            chart_row(DAY0, "top-free", 80, "emerging", developer=INDIAN, release_date="2025-12-01"),
            chart_row(DAY0, "top-free", 90, "lone", developer=INDIAN, release_date="2026-06-25"),
            chart_row(DAY0, "top-paid", 27, "paid-early", developer=INDIAN, release_date="2026-03-14"),
        ]
        metrics = [
            metric_row(DAY0, "early", rating_count="2"),
            metric_row(DAY0, "emerging", rating_count="20000"),
            metric_row(DAY0, "lone", rating_count="1"),
            metric_row(DAY0, "paid-early", rating_count="8"),
        ]
        day = analyse(History(charts, metrics, "in"), DAY0)
        reasons = {p.app_id: p.reasons for p in day.picks}
        self.assertEqual([p.app_id for p in day.picks], ["emerging", "early", "lone"])
        self.assertEqual(reasons["early"], ("Very early, 6 months old with only 2 ratings",))
        self.assertEqual(reasons["lone"], ("Very early, 6 months old with only 1 rating",))
        signals = {p.move.app_id: p.signals() for p in day.indian_companies}
        self.assertEqual((signals["early"], signals["paid-early"]), (("Very early",), ()))

    def test_other_countries_and_bad_ranks_are_ignored(self) -> None:
        broken = chart_row(DAY0, "top-free", 2, "broken")
        broken["rank"] = "?"
        charts = [
            chart_row(DAY0, "top-free", 1, "in-app"),
            chart_row(DAY0, "top-free", 1, "us", country="us"),
            broken,
        ]
        self.assertEqual(analyse(History(charts, [], "in"), DAY0).charted_apps, 1)


class WatchlistTests(unittest.TestCase):
    def test_tracks_watched_apps_on_and_off_the_charts(self) -> None:
        day = analyse(three_day_history({"climber": "portfolio", "leaver": "competitor", "never": "x"}), DAY2)
        items = [(i.app_id, i.label, i.rank, i.change, i.last_seen) for i in day.watchlist]
        self.assertEqual(
            items, [("climber", "portfolio", 8, 12, DAY2), ("leaver", "competitor", None, None, DAY1)]
        )


class BothChartsTests(unittest.TestCase):
    def test_an_app_on_both_charts_is_counted_once_at_its_best_rank(self) -> None:
        charts = [chart_row(DAY0, "top-free", 7, "both"), chart_row(DAY0, "top-paid", 3, "both")]
        charts += [chart_row(DAY1, "top-free", 2, "both"), chart_row(DAY1, "top-paid", 9, "both")]
        self.assertEqual(analyse(History(charts, [], "in"), DAY1).charted_apps, 1)
        rows = dict(zip(REGISTRY_COLUMNS, registry(History(charts, [], "in"), DAY1)[0], strict=True))
        self.assertEqual(
            (rows["latest_rank"], rows["latest_chart"], rows["best_rank"]), ("2", "top-free", "2")
        )


class RegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        rows = registry(three_day_history({"climber": "portfolio"}), DAY2)
        self.rows = [dict(zip(REGISTRY_COLUMNS, row, strict=True)) for row in rows]
        self.by_id = {row["app_id"]: row for row in self.rows}

    def test_lists_every_app_once_with_latest_chart_apps_first(self) -> None:
        self.assertEqual(len(self.rows), 8)
        self.assertEqual([r["app_id"] for r in self.rows[:2]], ["paid", "steady"])
        self.assertEqual(self.rows[-1]["app_id"], "leaver")

    def test_summarises_each_apps_history_and_signals(self) -> None:
        steady = self.by_id["steady"]
        self.assertEqual(
            (steady["first_seen"], steady["last_seen"], steady["days_on_chart"]), (DAY0, DAY2, "3")
        )
        self.assertEqual(
            (steady["best_rank"], steady["rating_count"], steady["version_updates"]), ("1", "1100", "1")
        )
        newcomer = self.by_id["newcomer"]
        self.assertEqual(
            (
                newcomer["indian_private_company"],
                newcomer["emerging"],
                newcomer["indian_languages"],
                newcomer["ai_terms"],
            ),
            ("yes", "yes", "HI|TA", "AI|generative"),
        )
        self.assertEqual(
            (self.by_id["leaver"]["on_latest_chart"], self.by_id["climber"]["watchlist_label"]),
            ("no", "portfolio"),
        )

    def test_marks_very_early_apps_on_top_free_only(self) -> None:
        charts = [
            chart_row(DAY2, "top-free", 76, "early", developer=INDIAN, release_date="2026-06-25"),
            chart_row(DAY2, "top-paid", 27, "paid-early", developer=INDIAN, release_date="2026-03-14"),
        ]
        metrics = [
            metric_row(DAY2, "early", rating_count="2"),
            metric_row(DAY2, "paid-early", rating_count="8"),
        ]
        rows = registry(History(charts, metrics, "in"), DAY2)
        by_id = {row[0]: dict(zip(REGISTRY_COLUMNS, row, strict=True)) for row in rows}
        self.assertEqual((by_id["early"]["very_early"], by_id["paid-early"]["very_early"]), ("yes", "no"))


class LiveCaptureTests(DataDirTestCase):
    """A golden test on the first live India capture of 22 December 2026."""

    def setUp(self) -> None:
        super().setUp()
        shutil.copytree(RECORDED / "live_in_2026-12-22", self.layout.day_dir(DAY2))
        rebuild_tables(self.layout)
        history = History(read_table(self.layout.charts_table), read_table(self.layout.metrics_table), "in")
        self.day = analyse(history, DAY2)
        self.history = history

    def test_the_live_charts_are_read_in_full(self) -> None:
        self.assertEqual(self.day.charted_apps, 198)
        self.assertEqual(len(self.history.ranks[(DAY2, "top-free")]), 100)
        self.assertEqual(len(self.history.ranks[(DAY2, "top-paid")]), 98)

    def test_apple_leaves_genres_empty_for_the_top_ten(self) -> None:
        feed = json.loads((self.layout.day_dir(DAY2) / "in-top-free.json").read_text(encoding="utf-8"))
        empty = [rank for rank, item in enumerate(feed["feed"]["results"], 1) if not item["genres"]]
        self.assertEqual(empty, list(range(1, 11)))

    def test_the_first_live_shortlist_is_stable(self) -> None:
        names = [p.name for p in self.day.picks]
        self.assertEqual(
            names, ["Supernova AI Spoken English", "Story TV - Watch Drama Shows", "Ownly: Food Delivery App"]
        )
        self.assertIn("Mentions AI", self.day.picks[0].reasons)

    def test_the_landscape_counts_indian_private_companies(self) -> None:
        self.assertEqual(self.day.indian_company_count, 38)
        self.assertEqual(self.day.indian_companies[0].move.name, "Rapido: Bike-Taxi, Auto & Cabs")

    def test_the_landscape_lists_top_free_before_top_paid(self) -> None:
        charts = [profile.move.chart for profile in self.day.indian_companies]
        self.assertEqual(charts, sorted(charts))
        self.assertEqual(charts.count("top-paid"), 4)


class PublishedCaptureTests(DataDirTestCase):
    """A golden test on the published capture, re-fetched at 16:37 UTC on 22 December 2026."""

    def setUp(self) -> None:
        super().setUp()
        shutil.copytree(RECORDED / "live_in_2026-12-22_1637", self.layout.day_dir(DAY2))
        rebuild_tables(self.layout)
        history = History(read_table(self.layout.charts_table), read_table(self.layout.metrics_table), "in")
        self.day = analyse(history, DAY2)

    def test_the_published_shortlist_adds_one_very_early_app(self) -> None:
        self.assertEqual(
            [p.name for p in self.day.picks],
            [
                "Supernova AI Spoken English",
                "Story TV - Watch Drama Shows",
                "Ownly: Food Delivery App",
                "Glatro: Fashion & More",
            ],
        )
        self.assertEqual(self.day.picks[-1].reasons[0], "Very early, 6 months old with only 2 ratings")

    def test_top_paid_cannot_make_an_app_very_early(self) -> None:
        signals = {p.move.name: p.signals() for p in self.day.indian_companies}
        self.assertNotIn("Very early", signals["Internet Speed Limiter"])


class IntradayNoiseTests(DataDirTestCase):
    """Two live captures 31 minutes apart, so every change between them is intraday noise."""

    def setUp(self) -> None:
        super().setUp()
        shutil.copytree(RECORDED / "live_in_2026-12-22", self.layout.day_dir(DAY2))
        shutil.copytree(RECORDED / "live_in_2026-12-22_1637", self.layout.day_dir(DAY3))
        rebuild_tables(self.layout)
        self.history = History(
            read_table(self.layout.charts_table), read_table(self.layout.metrics_table), "in"
        )
        self.day = analyse(self.history, DAY3)

    def moves(self, chart: str) -> list[Move]:
        before, after = self.history.ranks[(DAY2, chart)], self.history.ranks[(DAY3, chart)]
        return [
            Move(app_id, "", "", chart, rank, before[app_id])
            for app_id, rank in after.items()
            if app_id in before
        ]

    def test_plain_cut_offs_would_report_noise_as_movement(self) -> None:
        free = self.moves("top-free")
        climbs, falls = sum((m.change or 0) >= 5 for m in free), sum((m.change or 0) <= -10 for m in free)
        self.assertEqual((len(free), climbs, falls), (98, 13, 20))

    def test_the_radar_reports_little_noise_as_movement(self) -> None:
        counts = {}
        for chart in ("top-free", "top-paid"):
            moves = self.moves(chart)
            counts[chart] = (sum(m.climbed for m in moves), sum(m.fell for m in moves))
        self.assertEqual(counts, {"top-free": (5, 0), "top-paid": (4, 0)})

    def test_bottom_of_chart_churn_is_not_reported_as_dropouts(self) -> None:
        self.assertEqual(self.day.dropped, ())


class LabelTests(unittest.TestCase):
    def test_chart_labels(self) -> None:
        self.assertEqual((chart_label("top-free"), chart_label("new-apps")), ("Top Free", "New Apps"))


if __name__ == "__main__":
    unittest.main()
