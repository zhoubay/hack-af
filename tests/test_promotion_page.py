"""The public promotion history is chronological. Ranks stay within panels."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from tools import leaderboard_page, leaderboard_profiles


def _row(pr, score):
    return {"commit": f"{pr:02d}" * 20, "prs": [pr], "score": score, "rank": 1,
            "valid_cases": 1000, "contributors": ["private Git author"]}


class PromotionPageTests(unittest.TestCase):
    def setUp(self):
        reference, previous, latest = _row(27, .21), _row(28, .25), _row(35, .23)
        panels = [{"panel": name, "rows": [row]} for name, row in
                  (("original", reference), ("previous", previous), ("latest", latest))]
        self.board = {
            "tip": "a" * 40,
            "record_board": {"best": reference, "panel": "original", "total_cases": 1000},
            "tiers": [{"tier": "full", "panels": panels, "total_cases": 1000}],
            "promotions": [
                dict(previous, panel="previous", base_score=.21, delta=.04, run=123, attempt=1),
                dict(latest, panel="latest", base_score=.22, delta=.01, run=456, attempt=2),
            ],
        }

    def test_latest_paired_result_is_separate_from_panel_ranks(self):
        original = deepcopy(self.board)
        page = leaderboard_page.render(self.board)
        self.assertEqual(self.board, original)
        header, tables = page.split("<fieldset>")
        card, promotions = header.split('<h2 id="promotions-title">')
        self.assertIn("Latest registered Full promotion", card)
        self.assertIn('href="https://github.com/zhoubay/hack-af/pull/35"', card)
        self.assertIn("<strong>0.2300000</strong>", card)
        self.assertIn("Δ +0.0100000", card)
        self.assertIn("<code>353535353535</code>", card)
        self.assertIn("<code>aaaaaaaaaaaa</code>", card)
        self.assertNotIn("Best mean", card)
        self.assertNotIn("/pull/27", header)
        self.assertLess(promotions.index("/pull/35"), promotions.index("/pull/28"))
        self.assertIn('data-label="Base">0.2200000', promotions)
        self.assertIn('data-label="Candidate">0.2300000', promotions)
        self.assertIn('data-label="Δ vs base">+0.0100000', promotions)
        self.assertIn('data-label="Δ vs base">+0.0400000', promotions)
        self.assertNotIn("Rank</th>", promotions)
        self.assertLess(tables.index("Latest promotion"), tables.index("Initial reference"))
        self.assertEqual(tables.count('<th scope="row">#1</th>'), 3)
        self.assertIn("/pull/27", tables)

    def test_credits_use_only_public_profiles_and_valid_links(self):
        row = self.board["promotions"][-1]
        row.update(prs=[35, True, -1, '0"><script>'], panel="<script>")
        profiles = {row["commit"]: [{"login": "dev", "name": "dev@example.com"},
                                    {"login": "safe", "name": "A & B"}]}
        with patch.object(leaderboard_profiles, "load", return_value=profiles):
            page = leaderboard_page.render(self.board)
        self.assertEqual(page.count('href="https://github.com/dev"'), 3)
        self.assertEqual(page.count("A &amp; B"), 3)
        for value in ("private Git author", "dev@example.com", "/pull/True", "/pull/-1", "<script>"):
            self.assertNotIn(value, page)

    def test_missing_or_empty_promotions_keep_original_card(self):
        self.board.pop("promotions")
        page = leaderboard_page.render(self.board)
        self.assertEqual(page, leaderboard_page.render(dict(self.board, promotions=[])))
        self.assertIn("Best mean TM-score", page)
        self.assertIn("<strong>0.2100000</strong>", page)
        self.assertIn("/pull/27", page.split("<fieldset>")[0])
        self.assertNotIn("Latest registered Full promotion", page)
        self.assertIn("Featured configuration", page)
