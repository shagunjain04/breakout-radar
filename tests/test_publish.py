"""Tests for publishing the radar as Markdown reports and a registry."""

import unittest
from pathlib import Path

from breakout_radar.models import Pick
from breakout_radar.publish import (
    country_name,
    link,
    long_date,
    md,
    publish,
    read_watchlist,
    render_day,
    render_index,
)
from breakout_radar.radar import Move, Profile, RadarDay, RatingGrowth, WatchItem
from breakout_radar.storage import atomic_write_bytes
from breakout_radar.tables import rebuild_tables
from tests.support import DataDirTestCase, feed_bytes

DATA, REPORTS = Path("/repo/data"), Path("/repo/reports")


def day(date: str = "2026-12-22", previous: str | None = "2026-12-21", **sections: object) -> RadarDay:
    values: dict[str, object] = {
        "date": date,
        "previous_date": previous,
        "country": "in",
        "charted_apps": 200,
        "picks": (),
        "indian_companies": (),
        "indian_company_count": 0,
        "watchlist": (),
        "new_entrants": (),
        "climbers": (),
        "fallers": (),
        "returning": (),
        "dropped": (),
        "rating_growth": (),
    }
    values.update(sections)
    return RadarDay(**values)  # type: ignore[arg-type]


class EscapingTests(unittest.TestCase):
    def test_markdown_characters_are_escaped(self) -> None:
        self.assertEqual(md("A|B [x] *y* _z_ <b>"), "A\\|B \\[x\\] \\*y\\* \\_z\\_ \\<b\\>")

    def test_links_only_for_web_urls(self) -> None:
        self.assertEqual(link("App", "https://apps.apple.com/x"), "[App](https://apps.apple.com/x)")
        self.assertEqual(link("App", "javascript:alert(1)"), "App")

    def test_long_dates(self) -> None:
        self.assertEqual(long_date("2026-12-02"), "2 December 2026")
        self.assertEqual(long_date("2026-12-02T07:00:00Z"), "2 December 2026")
        self.assertEqual(long_date("soon"), "soon")

    def test_country_names(self) -> None:
        self.assertEqual((country_name("in"), country_name("br")), ("India", "BR"))


class RenderDayTests(unittest.TestCase):
    def test_full_report_lists_every_section(self) -> None:
        move = Move(
            "1",
            "Sitara | Daily",
            "https://apps.apple.com/in/app/id1",
            "top-free",
            3,
            15,
            "Dev LLP",
            "2026-12-01",
        )
        report = render_day(
            day(
                new_entrants=(Move("2", "New", "https://a/2", "top-paid", 4, None, "Dev", "2026-12-10"),),
                climbers=(move,),
                fallers=(Move("3", "Faller", "https://a/3", "top-free", 40, 20),),
                returning=(Move("4", "Back", "https://a/4", "top-free", 50, None),),
                dropped=(Move("5", "Gone", "https://a/5", "top-free", None, 9),),
                rating_growth=(RatingGrowth("6", "Grower", "https://a/6", 1200, 1000),),
                picks=(Pick("1", "Sitara | Daily", move.url, "top-free", 3, ("Up 12 places in Top Free",)),),
            ),
            DATA,
            REPORTS,
        )
        self.assertTrue(report.startswith("# Breakout radar, 22 December 2026\n"))
        self.assertIn("[app registry](../data/apps.csv)", report)
        self.assertIn(
            "Movement compares the India charts of 22 December 2026 with those of 21 December 2026.", report
        )
        self.assertIn("| Dev | Top Paid | 4 | 10 December 2026 |", report)
        self.assertIn(
            "| [Sitara \\| Daily](https://apps.apple.com/in/app/id1) | Top Free | 3 | up 12 |", report
        )
        self.assertIn("| [Faller](https://a/3) | Top Free | 40 | down 20 |", report)
        self.assertIn("| [Gone](https://a/5) | Top Free | 9 |", report)
        self.assertIn("| [Grower](https://a/6) | 1,200 | plus 200 (20%) |", report)
        self.assertIn("not at verdicts.", report)
        self.assertIn("## Climbed fast\n\nApps whose rank at least halved and gained 5 places", report)
        self.assertIn("## Fell fast\n\nApps whose rank at least doubled and lost 10 places", report)
        self.assertIn("Apps that left from the top 75, because exits from lower ranks", report)

    def test_empty_sections_say_so(self) -> None:
        report = render_day(day(), DATA, REPORTS)
        self.assertIn("No app met the bar today.", report)
        self.assertIn("with emerging apps first and very early apps next.", report)
        self.assertIn("No app dropped off today.", report)

    def test_first_capture_shows_picks_only(self) -> None:
        report = render_day(day(previous=None), DATA, REPORTS)
        self.assertIn("## Worth a look", report)
        self.assertNotIn("## New to the charts", report)


class LandscapeAndWatchlistTests(unittest.TestCase):
    def profile(self, **overrides: object) -> Profile:
        values: dict[str, object] = {
            "move": Move("9", "Supernova | AI", "https://apps.apple.com/in/app/id9", "top-free", 63, 70),
            "is_new": False,
            "genre": "Education",
            "age_days": 467,
            "ratings": 64_202,
            "indian": True,
            "ai": ("AI",),
            "languages": ("HI",),
        }
        values.update(overrides)
        return Profile(**values)  # type: ignore[arg-type]

    def test_landscape_rows_show_stage_and_signals(self) -> None:
        report = render_day(day(indian_companies=(self.profile(),), indian_company_count=1), DATA, REPORTS)
        self.assertIn("1 app today. Each app appears once, at its best rank.", report)
        self.assertIn(
            "| [Supernova \\| AI](https://apps.apple.com/in/app/id9) | Top Free | 63 | up 7 | Education | "
            "15 months ago | 64,202 | Emerging, Mentions AI, 1 Indian language |",
            report,
        )

    def test_landscape_notes_when_rows_are_capped(self) -> None:
        report = render_day(day(indian_companies=(self.profile(),), indian_company_count=45), DATA, REPORTS)
        self.assertIn("45 apps today, the top 1 shown here and the rest in the registry.", report)

    def test_new_and_unchanged_apps_are_labelled(self) -> None:
        unchanged = self.profile(
            move=Move("8", "Same", "https://a/8", "top-free", 5, 5), age_days=None, ratings=None
        )
        newcomer = self.profile(move=Move("7", "Fresh", "https://a/7", "top-free", 9, None), is_new=True)
        report = render_day(
            day(indian_companies=(unchanged, newcomer), indian_company_count=2), DATA, REPORTS
        )
        self.assertIn("| [Same](https://a/8) | Top Free | 5 | same | Education |  |  |", report)
        self.assertIn("| [Fresh](https://a/7) | Top Free | 9 | new |", report)

    def test_watchlist_section_appears_only_when_configured(self) -> None:
        self.assertNotIn("## Watchlist", render_day(day(), DATA, REPORTS))
        items = (
            WatchItem("1", "portfolio", "Ours", "https://a/1", "top-free", 8, 12, "2026-12-22"),
            WatchItem("2", "competitor", "Theirs", "https://a/2", "top-paid", None, None, "2026-12-21"),
        )
        report = render_day(day(watchlist=items), DATA, REPORTS)
        self.assertIn("| [Ours](https://a/1) | portfolio | Top Free | 8 | up 12 |", report)
        self.assertIn(
            "| [Theirs](https://a/2) | competitor | Top Paid | off the charts since 21 December 2026 |  |",
            report,
        )

    def test_first_capture_explains_the_emerging_and_very_early_rules(self) -> None:
        self.assertIn(
            "under two years old with 1,000 to 100,000 ratings, come first, followed by very early apps",
            render_day(day(previous=None), DATA, REPORTS),
        )


class ReadWatchlistTests(DataDirTestCase):
    def test_reads_ids_and_labels_and_skips_bad_rows(self) -> None:
        path = self.tmp / "watchlist.csv"
        path.write_text("app_id,label\n6447939054,portfolio\n6746484263,\nnot-an-id,x\n", encoding="utf-8")
        self.assertEqual(read_watchlist(path), {"6447939054": "portfolio", "6746484263": "watching"})
        self.assertEqual(read_watchlist(self.tmp / "missing.csv"), {})
        self.assertEqual(read_watchlist(None), {})


class RenderIndexTests(unittest.TestCase):
    def test_lists_reports_newest_first(self) -> None:
        index = render_index([day("2026-12-21", None), day("2026-12-22")], DATA, REPORTS)
        self.assertLess(index.index("2026-12-22.md"), index.index("2026-12-21.md"))

    def test_empty_history(self) -> None:
        self.assertIn("No reports yet.", render_index([], DATA, REPORTS))


class PublishTests(DataDirTestCase):
    def test_writes_reports_index_and_registry_and_clears_stale_reports(self) -> None:
        for date, ids in (("2026-12-21", ("1", "2")), ("2026-12-22", ("2", "3"))):
            atomic_write_bytes(self.layout.chart_file(date, "in", "top-free"), feed_bytes(ids))
        rebuild_tables(self.layout)
        reports = self.tmp / "reports"
        reports.mkdir()
        (reports / "2020-01-01.md").write_text("old", encoding="utf-8")
        (reports / "notes.md").write_text("mine", encoding="utf-8")
        summary = publish(self.layout, reports, "in")
        self.assertEqual(
            sorted(p.name for p in reports.iterdir()),
            ["2026-12-21.md", "2026-12-22.md", "README.md", "notes.md"],
        )
        self.assertEqual(summary.report, reports / "2026-12-22.md")
        self.assertTrue(summary.headline.startswith("1 app entered the charts"))
        self.assertEqual(len(self.table_lines(self.layout.root / "apps.csv")), 1 + 3)

    def test_publishing_twice_changes_nothing(self) -> None:
        atomic_write_bytes(self.layout.chart_file("2026-12-22", "in", "top-free"), feed_bytes(("1",)))
        rebuild_tables(self.layout)
        publish(self.layout, self.tmp / "reports", "in")
        before = {p.name: p.read_bytes() for p in (self.tmp / "reports").iterdir()}
        publish(self.layout, self.tmp / "reports", "in")
        self.assertEqual(before, {p.name: p.read_bytes() for p in (self.tmp / "reports").iterdir()})

    def test_a_day_without_data_leaves_the_registry_unchanged(self) -> None:
        atomic_write_bytes(self.layout.chart_file("2026-12-22", "in", "top-free"), feed_bytes(("1",)))
        rebuild_tables(self.layout)
        publish(self.layout, self.tmp / "reports", "in", latest="2026-12-22")
        before = (self.layout.root / "apps.csv").read_bytes()
        summary = publish(self.layout, self.tmp / "reports", "in", latest="2026-12-23")
        self.assertEqual((self.layout.root / "apps.csv").read_bytes(), before)
        self.assertEqual(summary.headline, "No charts are saved for today yet.")

    def test_empty_history_still_writes_an_index(self) -> None:
        summary = publish(self.layout, self.tmp / "reports", "in")
        self.assertEqual(summary.headline, "No charts are saved for today yet.")
        self.assertTrue((self.tmp / "reports" / "README.md").exists())


if __name__ == "__main__":
    unittest.main()
