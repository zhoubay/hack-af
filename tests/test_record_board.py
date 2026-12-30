"""The selected development record is always drawn from one complete, pinned panel."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import evidence, history, leaderboard, leaderboard_page, record_board, timeline


class RecordBoardTests(unittest.TestCase):
    def setUp(self):
        self.data = {"panels": {}, "versions": []}
        self.pin = record_board.settings()

    def commit(self, *, same=False):
        rows = self.data["versions"]
        sha = f"{len(rows)+1:040x}"
        row = dict(commit=sha, parents=[rows[-1]["commit"]] if rows else [],
                   submission_sha256=rows[-1]["submission_sha256"] if same else f"{len(rows)+1:064x}",
                   evaluations=[], date="2026-12-29", prs=[14], contributors=["A | @user <img>"],
                   subject="Example", rules={"added": [], "modified": [], "removed": []},
                   kind="unscored", number=None)
        rows.append(row)
        return row

    def measure(self, row, score, *, size=1000, config=None, valid=1.0, report="a"):
        # Exercise the actual classification and tie tolerance with synthetic metrics.
        parents = row["parents"]
        receipt = dict(cases=[None]*size, settings=config or self.pin, measured_commit=row["commit"],
                       receipt_sha256="b"*64, comparison_sha256=report*64,
                       side="candidate" if parents else "base", base_commit=(parents or [row["commit"]])[0])
        with patch.object(evidence, "validate", return_value={"score": score, "valid_rate": valid}):
            result = history._classify(dict(row, archive_sha256="a"*64, catalog_sha256=None),
                                       receipt, size, self.data["panels"])
        if not row["evaluations"]:
            row.update(result)
        row["evaluations"].append(result)

    def test_empty_wrong_panel_and_quick_compatibility_field(self):
        self.assertIsNone(record_board.build(self.data)["current"])
        first = self.commit()
        self.measure(first, .8, size=12)
        self.measure(first, .6, size=100)
        self.assertIsNone(record_board.build(self.data)["baseline"])
        self.measure(first, .25)
        self.assertEqual(first["score"], .8)
        other = self.commit()
        self.measure(other, .875, config=dict(self.pin, scorer_image="sha256:" + "1"*64))
        board = record_board.build(self.data)
        self.assertEqual(board["best"]["score"], .25)
        self.assertEqual(board["record_count"], 0)
        self.assertEqual(board["current"]["status"], "pending")
        self.assertIsNone(board["current"]["score"])
        self.assertIsNone(board["current"]["same_source_commit"])
        # A matching display ID alone cannot certify a different configuration.
        self.data["panels"][board["panel"]]["settings"] = dict(self.pin, timeout_sec=1)
        with self.assertRaisesRegex(ValueError, "configuration mismatch"):
            record_board.build(self.data)

    def test_invalid_equal_scores_parent_and_prior_best(self):
        first = self.commit()
        self.measure(first, .25)
        self.measure(self.commit(), .50)
        self.measure(self.commit(), .5 + .5e-12)
        self.measure(self.commit(), .99, valid=.999)
        board = record_board.build(self.data)
        self.assertEqual(board["current"]["status"], "invalid")
        self.assertIsNone(board["current"]["score"])
        self.assertEqual(board["best"]["score"], .50)
        self.measure(self.commit(), .375)
        self.measure(self.commit(), .625, report="d")
        board = record_board.build(self.data)
        self.assertEqual([r["score"] for r in board["records"]], [.25, .50, .625])
        self.assertTrue(board["records"][1]["paired_parent"])
        self.assertFalse(board["best"]["paired_parent"])
        self.assertEqual(board["best"]["delta_vs_parent"], .25)
        self.assertEqual(board["best"]["delta_vs_prior_best"], .125)
        self.assertEqual(board["current"]["score"], .625)
        self.assertEqual(board["record_count"], 2)

    def test_maintenance_tip_prints_source_without_inheriting_score(self):
        base = self.commit()
        self.measure(base, .180917, size=12)
        self.measure(base, .1908349)
        self.commit(same=True)
        original = deepcopy(self.data)
        board = leaderboard.build(self.data)
        selected = board["record_board"]
        self.assertEqual(selected["current"]["same_source_commit"], base["commit"])
        self.assertIsNone(selected["current"]["score"])
        self.assertEqual(self.data, original)
        md = leaderboard.markdown(board, history._escape)
        html = timeline.render(self.data, board)
        for text in (md, html):
            self.assertIn("0.1908349", text)
            self.assertIn("Receipt pending", text)
            self.assertIn("Same predictor", text)
            self.assertNotIn("<img>", text)
        self.assertIn("&#124;", md)
        self.assertIn("&lt;img&gt;", html)
        page = leaderboard_page.render(board)
        self.assertIn('<strong>0.1908349</strong>', page)
        self.assertIn("No Full promotions", page)
        self.assertNotIn("<table", page)
        self.assertNotIn("0.180917", page)
        self.assertIn(selected["panel"], page)
        self.assertNotIn("@user", page)
        self.assertNotIn("<img>", page)

    def test_pin_requires_an_explicit_maintenance_change(self):
        with TemporaryDirectory() as path:
            pin = Path(path).resolve() / "new.json"
            pin.write_text(json.dumps(dict(self.pin, seed=999)))
            with patch.object(record_board, "PIN", pin), self.assertRaisesRegex(ValueError, "Unreviewed"):
                record_board.settings()

    def test_public_credit_links_follow_the_record_and_not_the_tip(self):
        base = self.commit()
        base.update(commit="d85b1065d9dfb53b1c4c43c8c7380ede51db0224", prs=[27])
        self.measure(base, .1908349)
        self.commit(same=True)
        with patch("tools.leaderboard_profiles.improve_publish.GitHub") as github:
            page = leaderboard_page.render(leaderboard.build(self.data), github=True)
        github.assert_not_called()
        card, empty = page.split('<h2 id="promotions-title">Full promotions</h2>')
        self.assertIn('href="https://github.com/zhoubay" title="@zhoubay">Bayes Zhou</a>', card)
        self.assertIn('href="https://github.com/zhoubay/hack-af/pull/27">#27</a>', card)
        self.assertNotIn("/pull/14", page)
        self.assertNotIn("/pull/27", empty)
        self.assertIn("No Full promotions", empty)

    def test_candidate_snapshot_needs_known_base_and_never_ranks(self):
        self.commit()
        future = f"{2:040x}"
        note = dict(pr=3, head="c"*40, base=future, author="author", decision="rank",
                    hypothesis="Old <script> evidence", mean=.25, delta=.125,
                    source="actions", run=42, cases=1000, tested="b"*40)
        with patch("tools.experiment_board.notes", return_value={3: note, 4: dict(
                note, pr=4, source="author", run=None, hypothesis="Alternative")}):
            self.assertNotIn("Candidate snapshots", timeline.render(self.data, leaderboard.build(self.data)))
            self.commit()
            page = timeline.render(self.data, leaderboard.build(self.data))
            self.assertIn("Candidate snapshots · unranked", page)
            self.assertIn("Snapshot base", page)
            self.assertIn("/actions/runs/42", page)
            self.assertIn("Author report", page)
            self.assertIn("Old &lt;script&gt; evidence", page)
            self.assertEqual(page.count("<script>"), 1)
            self.commit()
            board = leaderboard.build(self.data)
            self.assertEqual(board["measured_count"], 0)
            self.assertIsNone(board["record_board"]["best"])
            self.assertIn("Earlier base", timeline.render(self.data, board))

    def test_shallow_reader_cannot_guess_a_record(self):
        with patch.object(record_board.lineage, "first_parent", side_effect=ValueError("full Git clone")):
            with self.assertRaisesRegex(ValueError, "full Git clone"):
                record_board.summary(Path("."), "HEAD")
