#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unit tests for duplicate detection in generate_post.py (entity extraction)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import generate_post as gp


class PrincipalEntityTest(unittest.TestCase):
    def test_bank_of_japan_and_england_are_distinct(self):
        boj = gp.principal_entity("Bank of Japan (8301) Rate Hike To 1.5% Rattles Global Liquidity")
        boe = gp.principal_entity("Bank of England Holds Rates at 4% as Global Monetary Divergence Grows")
        self.assertEqual(boj, "bank of japan")
        self.assertEqual(boe, "bank of england")
        self.assertNotEqual(boj, boe)

    def test_central_bank_acronyms_share_canonical_entity(self):
        self.assertEqual(gp.principal_entity("BOJ Rate Hike 1.5% Shakes Global Carry Trades"), "bank of japan")
        self.assertEqual(gp.principal_entity("BOE Holds Rates at 4%"), "bank of england")
        self.assertEqual(gp.principal_entity("PBOC Cuts Reserve Requirement Ratio"), "people's bank of china")
        self.assertEqual(gp.principal_entity("RBI Holds Repo Rate"), "reserve bank of india")

    def test_multiword_institution_variants(self):
        self.assertEqual(gp.principal_entity("Reserve Bank of India Raises Rates"), "reserve bank of india")
        self.assertEqual(gp.principal_entity("People's Bank of China Cuts RRR"), "people's bank of china")
        self.assertEqual(gp.principal_entity("Central Bank of Brazil Holds Rates"), "central bank of brazil")
        self.assertEqual(gp.principal_entity("Bank of New Zealand Holds Rates"), "bank of new zealand")
        self.assertEqual(gp.principal_entity("Bank of America Raises Dividend"), "bank of america")

    def test_regular_companies_unchanged(self):
        self.assertEqual(gp.principal_entity("Micron (MU) Q2 Guidance Tops Ests"), "micron")
        self.assertEqual(gp.principal_entity("Micron (MU) Q2 Guidance Tops Ests"), "micron")
        self.assertEqual(gp.principal_entity("Nvidia (NVDA) AI Chip Probe Halves Stock"), "nvidia")
        self.assertEqual(gp.principal_entity("Google (GOOGL): Gemini Helium Cuts Coding Costs"), "google")

    def test_entity_mention_aliases(self):
        self.assertTrue(gp.entity_mentioned("bank of japan", "Bank of Japan Holds Rates"))
        self.assertTrue(gp.entity_mentioned("bank of japan", "BOJ Holds Rates"))
        self.assertTrue(gp.entity_mentioned("bank of england", "BOE Holds Rates"))
        self.assertFalse(gp.entity_mentioned("bank of japan", "Bank of England Holds Rates"))
        self.assertFalse(gp.entity_mentioned("bank of england", "Boeing Wins Order"))


class FindRecentDuplicateTest(unittest.TestCase):
    def _recent(self):
        return [
            {
                "stem": "2026-12-17-bank-of-england-holds-rates-4-percent",
                "date": "2026-12-17",
                "title": "Bank of England Holds Rates at 4% as Global Monetary Divergence Grows",
                "tags": "Bank of England, Federal Reserve, Interest Rates, Global Macro",
                "summary": "",
            },
            {
                "stem": "2026-12-17-apple-micron-memory-deal-onshoring",
                "date": "2026-12-17",
                "title": "Apple (AAPL) And Micron (MU): $8.5 Billion Deal Drives Onshoring",
                "tags": "Apple, Micron, Memory, HBM, Onshoring",
                "summary": "",
            },
            {
                "stem": "2026-12-19-google-gemini-helium-coding-costs",
                "date": "2026-12-19",
                "title": "Google (GOOGL): Gemini Helium AI Model Cuts Coding Costs by 30%",
                "tags": "Google, GOOGL, Artificial Intelligence, Software, Cloud Computing",
                "summary": "",
            },
        ]

    def test_bank_of_japan_not_duplicate_of_bank_of_england(self):
        data = {
            "title": "Bank of Japan (8301) Rate Hike To 1.5% Rattles Global Liquidity",
            "tags": ["Bank of Japan", "BOJ", "Interest Rates", "Global Macro"],
        }
        self.assertIsNone(gp.find_recent_duplicate(data, self._recent()))

    def test_boj_acronym_not_duplicate_of_bank_of_england(self):
        data = {
            "title": "BOJ Rate Hike 1.5% Shakes Global Carry Trades",
            "tags": ["Bank of Japan", "BOJ", "Yen", "Carry Trades"],
        }
        self.assertIsNone(gp.find_recent_duplicate(data, self._recent()))

    def test_same_company_still_blocked(self):
        data = {
            "title": "Micron (MU) Q2 Guidance Tops Ests as HBM Demand Surges",
            "tags": ["Micron", "MU", "HBM", "Memory"],
        }
        dup = gp.find_recent_duplicate(data, self._recent())
        self.assertIsNotNone(dup)
        self.assertEqual(dup["stem"], "2026-12-17-apple-micron-memory-deal-onshoring")

    def test_same_bank_acronym_still_blocked(self):
        recent = [
            {
                "stem": "2026-12-10-boj-hikes-rates",
                "date": "2026-12-10",
                "title": "Bank of Japan Hikes Rates to 1.5% as Yen Slides",
                "tags": "Bank of Japan, BOJ, Yen, Interest Rates",
                "summary": "",
            }
        ]
        data = {
            "title": "BOJ Hikes Rates to 1.5% as Yen Slides Further",
            "tags": ["Bank of Japan", "BOJ", "Yen", "Interest Rates"],
        }
        dup = gp.find_recent_duplicate(data, recent)
        self.assertIsNotNone(dup)


if __name__ == "__main__":
    unittest.main()
