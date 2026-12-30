"""Only registered Full promotions appear in the public table, newest first."""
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

    def test_latest_paired_result_and_one_chronological_table(self):
        original = deepcopy(self.board)
        page = leaderboard_page.render(self.board)
        self.assertEqual(self.board, original)
        card, promotions = page.split('<h2 id="promotions-title">Full promotions</h2>')
        self.assertIn("Latest registered Full promotion", card)
        self.assertIn('href="https://github.com/zhoubay/hack-af/pull/35"', card)
        self.assertIn("<strong>0.2300000</strong>", card)
        self.assertIn("Δ +0.0100000", card)
        self.assertIn("<code>353535353535</code>", card)
        self.assertIn("<code>aaaaaaaaaaaa</code>", card)
        self.assertNotIn("Best mean", card)
        self.assertNotIn("/pull/27", page)
        self.assertEqual(page.count("<table"), 1)
        self.assertEqual(promotions.count('<th scope="row">'), 2)
        self.assertLess(promotions.index("/pull/35"), promotions.index("/pull/28"))
        self.assertIn('data-label="Base">0.2200000', promotions)
        self.assertIn('data-label="Candidate">0.2300000', promotions)
        self.assertIn('data-label="Δ vs base">+0.0100000', promotions)
        self.assertIn('data-label="Δ vs base">+0.0400000', promotions)
        self.assertEqual(promotions.count("1,000 / 1,000"), 2)
        for removed in ("Rank</th>", "<fieldset", "<select", "Rankings by configuration",
                        "View ranking", 'id="rankings"', 'name="tier"', "showRankings("):
            self.assertNotIn(removed, page)

    def test_credits_use_only_public_profiles_and_valid_links(self):
        row = self.board["promotions"][-1]
        row.update(prs=[35, True, -1, '0"><script>'], panel="<script>")
        profiles = {row["commit"]: [{"login": "dev", "name": "dev@example.com"},
                                    {"login": "safe", "name": "A & B"}]}
        with patch.object(leaderboard_profiles, "load", return_value=profiles):
            page = leaderboard_page.render(self.board)
        self.assertEqual(page.count('href="https://github.com/dev"'), 2)
        self.assertEqual(page.count("A &amp; B"), 2)
        for value in ("private Git author", "dev@example.com", "/pull/True", "/pull/-1", "<script>"):
            self.assertNotIn(value, page)

    def test_missing_or_empty_promotions_keep_original_card(self):
        self.board.pop("promotions")
        page = leaderboard_page.render(self.board)
        self.assertEqual(page, leaderboard_page.render(dict(self.board, promotions=[])))
        self.assertIn("Best mean TM-score", page)
        self.assertIn("<strong>0.2100000</strong>", page)
        self.assertEqual(page.count("/pull/27"), 1)
        self.assertNotIn("Latest registered Full promotion", page)
        self.assertIn('<h2 id="promotions-title">Full promotions</h2>', page)
        self.assertIn("No Full promotions", page)
        self.assertNotIn("<table", page)
        self.assertNotIn("/pull/28", page)
        self.assertNotIn("/pull/35", page)

    def test_ties_and_incomplete_measurements_do_not_create_promotions(self):
        before = leaderboard_page.render(self.board)
        panels = self.board["tiers"][0]["panels"]
        panels[-1]["rows"] += [
            dict(_row(36, .23), rank=1),
            dict(_row(37, .99), rank=None, valid_cases=999),
        ]
        panels.append({"panel": "incomplete", "rows": [dict(_row(38, .85), rank=None, valid_cases=997)]})
        self.assertEqual(leaderboard_page.render(self.board), before)

    def test_public_controls_use_only_escaped_display_fields(self):
        name = 'panel"><img src=x>'
        self.board["promotions"][-1]["panel"] = name
        self.board["tiers"][0]["panels"][-1]["panel"] = name
        page = leaderboard_page.render(self.board)
        self.assertEqual(page.count('<code>panel&quot;&gt;&lt;img src=x&gt;</code>'), 2)
        self.assertNotIn("<img", page)
        self.assertNotIn("private Git author", page)
        self.assertNotIn(self.board["promotions"][-1]["commit"], page)
        self.assertNotIn('src="http', page)
        self.assertNotIn("innerHTML", page)
        self.assertEqual(page.count('aria-controls="details-'), 2)
        self.assertIn('id="details-0"', page)
        self.assertIn('id="details-1"', page)
