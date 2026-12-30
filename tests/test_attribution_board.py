"""Reviewed Quick adoptions annotate existing Full scores only."""
from copy import deepcopy
import unittest
from unittest.mock import patch

import test_leaderboard
from tools import history, leaderboard, leaderboard_page, leaderboard_profiles, open_credit


class AttributionBoardTests(unittest.TestCase):
    def setUp(self):
        fixture = test_leaderboard.LeaderboardTests()
        fixture.setUp()
        row = fixture.revision("qingsong1023")
        row["contributors"].append("private Git name")
        row["parents"] = ["a" * 40, "b" * 40]
        fixture.measure(row, .25)
        fixture.measure(row, .25, tier="full")
        fixture.measure(fixture.revision(), .25, tier="full")  # equal, unrelated score
        self.history = fixture.history
        self.oid = row["commit"]
        self.history["promotions"] = [dict(commit=self.oid, prs=[42], panel=row["evaluations"][1]["panel"],
                                            base_commit=row["parents"][0], run=1, score=.25,
                                            base_score=.125, delta=.125)]
        self.credit = dict(methods=[dict(quick="Q8184537485", contributor="BNSWT",
                                         reason="Removed the helix cap")],
                           implementation=dict(contributor="qingsong1023", reason="Linear decoder and tests"))

    def build(self):
        with patch.object(open_credit, "attributions", return_value={self.oid: self.credit}):
            return leaderboard.build(self.history)

    def test_only_registered_full_row_changes_and_scores_stay_intact(self):
        original = deepcopy(self.history)
        board = self.build()
        self.assertEqual(self.history, original)
        self.assertEqual(board["record_board"]["latest_promotion"], board["promotions"][0])
        promotion, = board["promotions"]
        self.assertEqual(promotion.pop("attribution"), self.credit)
        self.assertEqual(promotion, original["promotions"][0])
        full, other = board["tiers"][2]["panels"][0]["rows"]
        self.assertEqual(full["attribution"], self.credit)
        self.assertEqual((full["rank"], other["rank"]), (1, 1))
        self.assertNotIn("attribution", other)
        self.assertNotIn("attribution", board["tiers"][0]["panels"][0]["rows"][0])
        self.history["promotions"] = []
        self.assertNotIn("BNSWT", leaderboard_page.render(self.build()))

    def test_public_and_offline_views_preserve_profiles_and_escape_credit(self):
        self.credit["methods"][0]["reason"] += ' | <img> [link](a)'
        board = self.build()
        profiles = {self.oid: [dict(login="Qingsong1023", name="Public name"), dict(login="coauthor")]}
        url = "https://github.com/zhoubay/hack-af/issues/32#issuecomment-8184537485"
        with patch.object(leaderboard_profiles, "load", return_value=profiles):
            page = leaderboard_page.render(board)
        card, promotions = page.split('<h2 id="promotions-title">Full promotions</h2>')
        for area in (card, promotions):
            for text in ("Method source", ">@BNSWT</a>", url, "Removed the helix cap | &lt;img&gt;",
                         "Implementation", "Linear decoder and tests"):
                self.assertEqual(area.count(text), 1)
            for text in ("public name", 'href="https://github.com/qingsong1023"', ">@coauthor</a>"):
                self.assertEqual(area.lower().count(text), 1)
        self.assertNotIn("private Git name", page)
        self.assertNotIn("<img>", page)
        md = leaderboard.markdown(board, history._escape)
        self.assertEqual(md.count(f"[Q8184537485]({url})"), 2)
        self.assertIn("Removed the helix cap &#124; &#60;img&#62;", md)
        self.assertNotIn("[link](a)", md)
        self.assertIn("**Implementation** qingsong1023 · Linear decoder and tests", md)

    def test_public_page_never_uses_arbitrary_links(self):
        self.credit["methods"][0]["quick"] = 'Q42" onclick="bad'
        self.credit["implementation"]["contributor"] = 'dev" onclick="bad'
        self.assertNotIn("onclick", leaderboard_page.render(self.build()))
