"""Tests for RFC 9309 robots rules and the per-host policy."""

import unittest
import urllib.robotparser

from breakout_radar.config import PRODUCT_TOKEN
from breakout_radar.errors import FetchError
from breakout_radar.http_client import Response
from breakout_radar.robots import MAX_ROBOTS_BYTES, RobotsPolicy, RobotsRules, RobotsVerdict
from breakout_radar.sources.apple_lookup import lookup_url
from tests.support import OPEN_ROBOTS, FakeClient, QuietTestCase, ok, recorded_bytes, status


def rules(text: str) -> RobotsRules:
    return RobotsRules.parse(text, PRODUCT_TOKEN)


def _stdlib_honours_patterns() -> bool:
    """Feature-detect wildcard support in urllib.robotparser instead of checking versions."""
    parser = urllib.robotparser.RobotFileParser()
    parser.parse(["User-agent: *", "Disallow: /*/x"])
    return not parser.can_fetch("probe", "https://x.test/a/x")


STDLIB_HONOURS_PATTERNS = _stdlib_honours_patterns()

# Cases where every RFC 9309 reading agrees, used to cross-check the standard library.
SHARED_CASES = (
    ("User-agent: *\nDisallow: /*/rss/\n", ("/in/rss/top", "/rss/top", "/in/feed")),
    ("User-agent: *\nDisallow: /search$\n", ("/search", "/search?q=1", "/searching")),
    ("User-agent: *\nDisallow: /folder\nAllow: /folder/page\n", ("/folder/page", "/folder/other")),
    ("User-agent: *\nAllow: /p\nDisallow: /p\n", ("/p", "/page")),
    ("User-agent: *\nDisallow: /lookup\n", ("/lookup?id=1", "/lookups", "/look")),
)


class RobotsRulesTests(unittest.TestCase):
    def test_wildcard_and_end_anchor_follow_rfc_9309(self) -> None:
        parsed = rules("User-agent: *\nDisallow: /*/rss/\nDisallow: /search$\n")
        self.assertFalse(parsed.allows("https://itunes.apple.com/in/rss/topfreeapplications/json"))
        self.assertFalse(parsed.allows("https://itunes.apple.com/search"))
        self.assertTrue(parsed.allows("https://itunes.apple.com/search?term=x"))
        self.assertTrue(parsed.allows("https://itunes.apple.com/lookup?id=1&country=in"))

    def test_wildcard_rules_rank_by_rule_length(self) -> None:
        # The disallow rule is longer, so it wins. Recent CPython parsers rank this case
        # by matched URL length instead and would allow it.
        parsed = rules("User-agent: *\nDisallow: /*.json$\nAllow: /api/*\n")
        self.assertFalse(parsed.allows("https://x.test/api/x.json"))
        self.assertTrue(parsed.allows("https://x.test/api/x.jsonp"))

    def test_most_specific_rule_wins_and_allow_wins_a_tie(self) -> None:
        parsed = rules("User-agent: *\nDisallow: /folder\nAllow: /folder/page\nAllow: /p\nDisallow: /p\n")
        self.assertTrue(parsed.allows("https://x.test/folder/page"))
        self.assertFalse(parsed.allows("https://x.test/folder/other"))
        self.assertTrue(parsed.allows("https://x.test/p"))

    def test_named_group_overrides_the_star_group(self) -> None:
        text = "User-agent: *\nAllow: /\n\nUser-agent: other\nUser-agent: Breakout-Radar\nDisallow: /lookup\n"
        parsed = rules(text)
        self.assertFalse(parsed.allows("https://x.test/lookup?id=1"))
        self.assertTrue(parsed.allows("https://x.test/api/v2/in/apps/top-free/100/apps.json"))

    def test_empty_disallow_comments_and_byte_order_mark(self) -> None:
        self.assertTrue(rules("User-agent: *\nDisallow:\n").allows("https://x.test/anything"))
        parsed = rules("\ufeffUser-agent: * # everyone\nDisallow: /lookup # keep out\n")
        self.assertFalse(parsed.allows("https://x.test/lookup?id=1"))

    def test_rules_before_any_user_agent_are_ignored(self) -> None:
        self.assertTrue(rules("Disallow: /\nUser-agent: *\nAllow: /\n").allows("https://x.test/a"))

    def test_other_keys_do_not_break_groups(self) -> None:
        text = (
            "User-agent: a\nSitemap: https://x.test/s.xml\n"
            "User-agent: breakout-radar\nCrawl-delay: 5\nDisallow: /x\n"
        )
        self.assertFalse(rules(text).allows("https://x.test/x"))

    def test_no_matching_group_allows_everything(self) -> None:
        self.assertTrue(rules("User-agent: somebot\nDisallow: /\n").allows("https://x.test/a"))


class RecordedItunesRobotsTests(unittest.TestCase):
    """Contract tests against the robots file served by itunes.apple.com on 22 December 2026."""

    def setUp(self) -> None:
        self.rules = rules(recorded_bytes("itunes_robots_2026-12-22.txt").decode("utf-8"))

    def test_allows_the_lookup_call_the_logger_makes(self) -> None:
        self.assertTrue(
            self.rules.allows(lookup_url("https://itunes.apple.com", ["6760173601", "1591214233"], "in"))
        )

    def test_blocks_the_paths_apple_closed(self) -> None:
        closed = (
            "https://itunes.apple.com/in/lookup?id=1",
            "https://itunes.apple.com/in/rss/topfreeapplications/limit=100/json",
            "https://itunes.apple.com/search?term=games",
            "https://itunes.apple.com/WebObjects/MZStore.woa/wa/viewTop?genreId=36",
        )
        for url in closed:
            with self.subTest(url=url):
                self.assertFalse(self.rules.allows(url))

    def test_longer_allow_rule_beats_the_broad_disallow(self) -> None:
        self.assertTrue(
            self.rules.allows("https://itunes.apple.com/WebObjects/MZStore.woa/wa/viewMultiRoom?id=1")
        )


class StandardLibraryComparisonTests(unittest.TestCase):
    @unittest.skipUnless(STDLIB_HONOURS_PATTERNS, "this Python's robotparser ignores wildcard patterns")
    def test_agrees_with_the_standard_library_on_shared_cases(self) -> None:
        for text, paths in SHARED_CASES:
            stdlib = urllib.robotparser.RobotFileParser()
            stdlib.parse(text.splitlines())
            for path in paths:
                url = f"https://x.test{path}"
                with self.subTest(rules=text, path=path):
                    self.assertEqual(rules(text).allows(url), stdlib.can_fetch(PRODUCT_TOKEN, url))

    @unittest.skipIf(STDLIB_HONOURS_PATTERNS, "this Python's robotparser supports wildcard patterns")
    def test_older_standard_library_ignores_wildcards(self) -> None:
        # Documents why the project carries its own matcher on Python 3.11 and 3.12.
        stdlib = urllib.robotparser.RobotFileParser()
        stdlib.parse(["User-agent: *", "Disallow: /*/rss/"])
        url = "https://x.test/in/rss/top"
        self.assertTrue(stdlib.can_fetch(PRODUCT_TOKEN, url))
        self.assertFalse(rules("User-agent: *\nDisallow: /*/rss/\n").allows(url))


class RobotsPolicyTests(QuietTestCase):
    def test_maps_statuses_and_failures_to_verdicts(self) -> None:
        def handler(url: str) -> Response:
            if "missing.test" in url:
                return status(404)
            if "forbidden.test" in url:
                return status(403)
            if "broken.test" in url:
                return status(302)
            raise FetchError("network down")

        policy = RobotsPolicy(FakeClient(handler), PRODUCT_TOKEN)
        self.assertIs(policy.check("https://missing.test/a"), RobotsVerdict.ALLOWED)
        self.assertIs(policy.check("https://forbidden.test/a"), RobotsVerdict.ALLOWED)
        self.assertIs(policy.check("https://broken.test/a"), RobotsVerdict.UNKNOWN)
        self.assertIs(policy.check("https://down.test/a"), RobotsVerdict.UNKNOWN)

    def test_reads_robots_once_per_host(self) -> None:
        client = FakeClient(lambda url: ok(OPEN_ROBOTS))
        policy = RobotsPolicy(client, PRODUCT_TOKEN)
        policy.check("https://x.test/a")
        policy.check("https://x.test/b")
        policy.check("https://y.test/a")
        self.assertEqual(client.calls, ["https://x.test/robots.txt", "https://y.test/robots.txt"])

    def test_ignores_content_past_the_size_limit(self) -> None:
        body = b"User-agent: *\n" + b"#" * MAX_ROBOTS_BYTES + b"\nDisallow: /\n"
        policy = RobotsPolicy(FakeClient(lambda url: ok(body)), PRODUCT_TOKEN)
        self.assertIs(policy.check("https://x.test/a"), RobotsVerdict.ALLOWED)

    def test_policy_explains_why_a_host_is_off_limits(self) -> None:
        def handler(url: str) -> Response:
            raise FetchError("Python could not verify the TLS certificate for down.test")

        explanation = RobotsPolicy(FakeClient(handler), PRODUCT_TOKEN).explain("https://down.test/feed")
        self.assertIn("could not be read", explanation)
        self.assertIn("TLS certificate", explanation)
        allowed = RobotsPolicy(FakeClient(lambda url: ok(OPEN_ROBOTS)), PRODUCT_TOKEN).explain(
            "https://x.test/a"
        )
        self.assertEqual(allowed, "robots.txt allows https://x.test/a")

    def test_explanations_name_the_url(self) -> None:
        url = "https://x.test/a"
        self.assertIn("disallows", RobotsVerdict.DISALLOWED.explain(url))
        self.assertIn("could not be read", RobotsVerdict.UNKNOWN.explain(url))
        self.assertIn(url, RobotsVerdict.ALLOWED.explain(url))


if __name__ == "__main__":
    unittest.main()
