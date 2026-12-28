"""Ranking and export tests using synthetic, already classified history rows."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools import evidence, history, leaderboard, tiers, timeline


class LeaderboardTests(unittest.TestCase):
    def setUp(self):
        self.history = {"versions": [], "panels": {}, "format": 1}

    def revision(self, name="Author"):
        versions = self.history["versions"]
        row = {"commit": f"{len(versions) + 1:040x}", "contributors": [name], "prs": [42],
               "submission_sha256": "c" * 64, "date": "2026-01-01", "subject": "Fixture",
               "parents": [], "rules": {"added": [], "modified": [], "removed": []},
               "kind": "unscored", "number": None, "evaluations": []}
        versions.append(row)
        return row

    def measure(self, revision, score, *, tier="quick", failures=0, image="a"):
        size = tiers.SIZES[tier]
        settings = {"timeout_sec": 120, "seed": 42, "runner_image": "sha256:" + image * 64}
        key = f"dev{size}-" + evidence.fingerprint(settings)[:12]
        self.history["panels"].setdefault(key, {"settings": settings})
        result = {"panel": key, "tier": tier, "total_cases": size, "score": score,
                  "valid_rate": (size - failures) / size, "kind": "evaluated", "number": None,
                  "delta": None, "measured_commit": "b" * 40, "receipt_sha256": "f" * 64}
        if not revision["evaluations"]:
            revision.update(result)
        revision["evaluations"].append(result)

    def test_ranks_cover_ties_backslides_and_ineligible_scores(self):
        self.measure(self.revision(), .25)
        self.measure(self.revision(), .5)
        self.measure(self.revision(), .75, failures=1)
        self.measure(self.revision(), .5)
        self.measure(self.revision(), 0)
        original = deepcopy(self.history)
        panel, = leaderboard.build(self.history)["tiers"][0]["panels"]
        self.assertEqual(self.history, original)
        self.assertEqual(panel["best_score"], .5)
        self.assertEqual(panel["ranked_count"], 4)
        self.assertEqual([r["version_index"] for r in panel["rows"]], [1, 3, 0, 4, 2])
        self.assertEqual([r["rank"] for r in panel["rows"]], [1, 1, 3, 4, None])
        self.assertEqual(panel["rows"][-1]["valid_cases"], 11)

    def test_near_ties_do_not_chain(self):
        for score in [0, .75e-12, 1.5e-12]:
            self.measure(self.revision(), score)
        panel, = leaderboard.build(self.history)["tiers"][0]["panels"]
        self.assertEqual([row["rank"] for row in panel["rows"]], [1, 1, 3])

    def test_offline_board_links_to_credits_and_escapes_authors(self):
        self.measure(self.revision("</script><img>"), .5)
        self.measure(self.revision(), .75, failures=1)
        self.measure(self.revision(), .5)
        page = timeline.render(self.history, leaderboard.build(self.history))
        self.assertEqual(page.count('<th scope="row">#1</th>'), 2)
        self.assertIn('<th scope="row">Unranked</th>', page)
        self.assertEqual(page.count("No committed results yet."), 2)
        self.assertEqual(page.count("</script>"), 1)
        self.assertNotIn("<img>", page)
        self.assertIn("&lt;/script&gt;&lt;img&gt;", page)
        for i in range(3):
            for anchor in (f"v{i}", f"tier-{i}"):
                self.assertIn(f'href="#{anchor}"', page)
                self.assertEqual(page.count(f'id="{anchor}"'), 1)
        self.assertLess(page.index('href="#v2"'), page.index('href="#v1"'))

    def test_one_revision_on_three_tiers_and_independent_runner_settings(self):
        initial = self.revision()
        for name in tiers.SIZES:
            self.measure(initial, .25, tier=name)
        self.measure(self.revision(), .5, image="b")
        tip = self.revision()
        board = leaderboard.build(self.history)
        self.assertEqual(board["tip"], tip["commit"])
        self.assertEqual((board["measured_count"], board["revision_count"]), (2, 3))
        self.assertEqual([t["tier"] for t in board["tiers"]], list(tiers.SIZES))
        self.assertEqual([t["total_cases"] for t in board["tiers"]], [12, 100, 1000])
        self.assertEqual([len(t["panels"]) for t in board["tiers"]], [2, 1, 1])
        for tier in board["tiers"]:
            for panel in tier["panels"]:
                row, = panel["rows"]
                self.assertEqual(row["rank"], 1)
                self.assertEqual(row["valid_cases"], tier["total_cases"])
                self.assertEqual(row["receipt_sha256"], "f" * 64)
                self.assertEqual(row["measured_commit"], "b" * 40)
                self.assertNotEqual(row["commit"], tip["commit"])
                self.assertEqual(row["prs"], [42])

    def test_empty_tiers_and_no_eligible_score(self):
        empty = leaderboard.build(self.history)
        self.assertIsNone(empty["tip"])
        self.assertTrue(all(tier["panels"] == [] for tier in empty["tiers"]))
        self.measure(self.revision(), .5, failures=1)
        board = leaderboard.build(self.history)
        panel, = board["tiers"][0]["panels"]
        self.assertIsNone(panel["best_score"])
        self.assertEqual(panel["ranked_count"], 0)
        md = leaderboard.markdown(board, history._escape)
        self.assertEqual(md.count("No committed measurements"), 2)
        self.assertIn("Unranked", md)
        self.assertIn("11/12", md)
        self.assertIn("No eligible score", md)

    def test_export_is_repeatable_and_protects_the_markdown_table(self):
        self.measure(self.revision("| @user <img> [link](a)"), .5)
        with TemporaryDirectory() as folder:
            out = Path(folder)
            history.export(self.history, out)
            report = out / "leaderboard.json"
            saved = report.read_bytes()
            self.assertEqual(json.loads(saved), leaderboard.build(self.history))
            history.export(self.history, out)
            self.assertEqual(report.read_bytes(), saved)
            md = (out / "leaderboard.md").read_text()
            self.assertIn("history.html#v0", md)
            self.assertIn('id="v0"', (out / "history.html").read_text())
            self.assertIn("&#124;", md)
            self.assertNotIn("@user", md)
            self.assertNotIn("<img>", md)
            self.assertNotIn("[link](a)", md)
            self.assertIn("120 s limit per prediction", md)
            self.assertIn("0.500000", md)
