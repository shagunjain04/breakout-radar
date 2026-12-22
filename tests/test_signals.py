"""Tests for the radar's transparent heuristics."""

import unittest

from breakout_radar.signals import (
    ai_terms,
    days_since,
    describe_age,
    indian_languages,
    indian_private_company,
    is_emerging,
    is_very_early,
)


class IndianPrivateCompanyTests(unittest.TestCase):
    def test_recognises_indian_private_company_suffixes(self) -> None:
        names = (
            "BLINK COMMERCE PRIVATE LIMITED",
            "Kahani Studios LLP",
            "Zomato Media Pvt. Ltd.",
            "Dhun Pvt Ltd",
        )
        for name in names:
            with self.subTest(name=name):
                self.assertTrue(indian_private_company(name))

    def test_ignores_listed_foreign_and_public_entities(self) -> None:
        names = ("PHONEPE LIMITED", "Meesho Inc.", "STORYMATRIX PTE. LTD", "UIDAI", "Llpine Ltd", None)
        for name in names:
            with self.subTest(name=name):
                self.assertFalse(indian_private_company(name))

    def test_any_name_can_match(self) -> None:
        self.assertTrue(indian_private_company(None, "Global Inc.", "Sitara Labs Private Limited"))


class IndianLanguagesTests(unittest.TestCase):
    def test_keeps_only_languages_of_india_sorted(self) -> None:
        self.assertEqual(indian_languages(["EN", "ta", "HI", "FR", "BN"]), ("BN", "HI", "TA"))
        self.assertEqual(indian_languages([]), ())


class AiTermsTests(unittest.TestCase):
    def test_finds_ai_terms_in_a_stable_order(self) -> None:
        text = "An AI-powered chatbot built with generative models and machine learning."
        self.assertEqual(ai_terms(text), ("AI", "chatbot", "generative", "machine learning"))

    def test_finds_ai_in_real_app_names(self) -> None:
        self.assertEqual(ai_terms("Supernova AI Spoken English"), ("AI",))
        self.assertEqual(ai_terms("InShot - AI Video Editor"), ("AI",))

    def test_ignores_lookalikes(self) -> None:
        for text in ("Kai and Mai say hello", "Fresh AIR quality", "Said bhai", "PAID plans", "the trail"):
            with self.subTest(text=text):
                self.assertEqual(ai_terms(text), ())

    def test_handles_several_texts_and_gaps(self) -> None:
        self.assertEqual(ai_terms("ChatGPT inside", None, "LLMs and A.I."), ("AI", "GPT", "LLM"))


class AgeAndStageTests(unittest.TestCase):
    def test_counts_days_from_dates_or_timestamps(self) -> None:
        self.assertEqual(days_since("2026-12-01", "2026-12-22"), 21)
        self.assertEqual(days_since("2026-12-01T07:00:00Z", "2026-12-22"), 21)
        self.assertIsNone(days_since("", "2026-12-22"))
        self.assertIsNone(days_since("soon", "2026-12-22"))

    def test_emerging_means_young_with_traction_below_incumbent_scale(self) -> None:
        # Values from the first live India capture.
        self.assertTrue(is_emerging(467, 64_202))  # Supernova AI Spoken English
        self.assertFalse(is_emerging(468, 156_360))  # toing, an incumbent's new app
        self.assertFalse(is_emerging(69, 9))  # a paid indie app with nine ratings
        self.assertFalse(is_emerging(4_000, 50_000))
        self.assertFalse(is_emerging(None, 50_000))
        self.assertFalse(is_emerging(100, None))
        self.assertFalse(is_emerging(-1, 5_000))

    def test_very_early_means_young_with_fewer_ratings_than_an_emerging_app(self) -> None:
        # Values from the published capture of 22 December 2026.
        self.assertTrue(is_very_early(180, 2))  # Glatro: Fashion & More
        self.assertTrue(is_very_early(0, 0))
        self.assertTrue(is_very_early(730, 999))
        self.assertFalse(is_very_early(731, 2))
        self.assertFalse(is_very_early(180, 1_000))  # emerging instead
        self.assertFalse(is_very_early(-1, 2))
        self.assertFalse(is_very_early(None, 2))
        self.assertFalse(is_very_early(180, None))

    def test_describes_age_in_words(self) -> None:
        self.assertEqual(
            (describe_age(69), describe_age(467), describe_age(1_015)), ("69 days", "15 months", "2 years")
        )


if __name__ == "__main__":
    unittest.main()
