"""Register synthetic paired results against actual two-parent Git merges."""
from copy import deepcopy
import json
import unittest

import test_history
from tools import evidence, history, leaderboard, promotions, record_board


class FullPromotionTests(unittest.TestCase):
    def setUp(self):
        self.project = t = test_history.HistoryTests()
        self.addCleanup(t.doCleanups)
        t.setUp()

    def merge(self, pr=28, before=.25, after=.375, image="a"):
        t = self.project
        topic = f"topic-{pr}"
        t.git("checkout", "-qb", topic)
        t.source.write_text(f"X = {pr}\n")
        t.save("Change predictor")
        t.git("checkout", "-q", "main")
        t.git("merge", "-q", "--no-ff", "-m", f"Merge pull request #{pr} from owner/{topic}", topic)
        oid = t.git("rev-parse", "HEAD")
        data, _ = t.comparison(oid, after, size=1000, image=image)
        data.update(tier="full", promotion_passed=True, review_required=False)
        data["sources"]["candidate"]["commit"] = image * 40  # GitHub's temporary test merge
        source, _ = evidence.inspect(t.repo, data["candidate_parents"][0])
        data["sources"]["base"].update(source)
        data["scores"].update(regressions=[], base=dict(
            reward=before, successful_cases=1000, valid_rate=1,
            submission_sha256=source["submission_sha256"]))
        for row in data["scores"]["cases"]:
            row.update(base_status="ok", base_score=before, delta=after - before)
        return oid, data

    def record(self, oid, data, pr=28, *, out=None):
        t = self.project
        t.file.write_text(json.dumps(data))
        return promotions.record(t.repo, t.file, oid, pr, 1000 + pr, 2, out=out)

    def test_actions_receipts_include_tip_preserve_order_and_deduplicate(self):
        t = self.project
        root = t.root / "actions"
        first, a = self.merge()
        second, b = self.merge(35, .375, .5, "b")
        newer = self.record(second, b, 35, out=root)
        older = self.record(first, a, out=root)
        data = history.build(t.repo, extra_receipts=root)
        self.assertEqual(data["promotions"], [older, newer])
        self.assertEqual([r["commit"] for r in data["versions"]], [t.initial, first, second])
        self.assertEqual(leaderboard.build(data)["tip"], second)
        self.assertEqual(history.build(t.repo)["promotions"], [])
        self.assertFalse(t.git("status", "--porcelain"))
        with self.assertRaisesRegex(ValueError, "first-parent"):
            history.build(t.repo, first, extra_receipts=root)
        self.record(first, a)
        self.record(second, b, 35)
        t.save("Register both results as well")
        self.assertEqual(history.build(t.repo, extra_receipts=root), history.build(t.repo))
        note = root / "records/promotions" / f"{first}.json"
        note.write_bytes(note.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "conflicts"):
            history.build(t.repo, extra_receipts=root)

    def test_actions_receipts_require_complete_valid_pairs_only(self):
        t = self.project
        root = t.root / "actions"
        root.mkdir()
        self.assertEqual(history.build(t.repo, extra_receipts=root), history.build(t.repo))
        oid, data = self.merge()
        self.record(oid, data, out=root)
        note = root / "records/promotions" / f"{oid}.json"
        raw = note.read_bytes()
        note.write_text("{}")
        with self.assertRaisesRegex(ValueError, "provenance"):
            history.build(t.repo, extra_receipts=root)
        note.write_bytes(raw)
        for path in (root / "other", root / "records/evidence" / f"{oid}.100.json"):
            with self.subTest(path=path):
                path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    history.build(t.repo, extra_receipts=root)
                path.unlink()
        note.unlink()
        with self.assertRaisesRegex(ValueError, "paired"):
            history.build(t.repo, extra_receipts=root)
        t.file.write_bytes(raw)
        note.symlink_to(t.file)
        with self.assertRaisesRegex(ValueError, "symlink"):
            history.build(t.repo, extra_receipts=root)

    def test_leaderboard_preserves_archive_credit_separately_from_the_promotion_identity(self):
        t = self.project
        oid, data = self.merge(83)
        self.record(oid, data, 83)
        t.save("Register reviewed promotion")
        integrated = history.build(t.repo)
        version, = [v for v in integrated["versions"] if v["commit"] == oid]
        version["experiment_prs"] = [81]
        board = leaderboard.build(integrated)
        self.assertEqual(board["promotions"][0]["prs"], [83])
        self.assertEqual(board["promotions"][0]["experiment_prs"], [81])
        self.assertIn("#83 · experiment #81", leaderboard.markdown(board, str))
        self.assertNotIn("experiment_prs", integrated["promotions"][0])

    def test_backfill_two_panels_and_rebuild_from_committed_results(self):
        t = self.project
        first, a = self.merge()
        second, b = self.merge(35, .375, .5, "b")
        latest = self.record(second, b, 35)
        self.assertEqual(latest, self.record(second, b, 35))
        older = self.record(first, a)
        self.assertNotEqual(older["panel"], latest["panel"])
        self.assertEqual((latest["commit"], latest["prs"], latest["run"], latest["attempt"]),
                         (second, [35], 1035, 2))
        self.assertEqual((latest["score"], latest["base_score"], latest["delta"]), (.5, .375, .125))
        self.assertEqual(history.build(t.repo)["promotions"], [])
        t.save("Register two reviewed promotions")
        data = history.build(t.repo)
        self.assertEqual([p["commit"] for p in data["promotions"]], [first, second])
        self.assertEqual(leaderboard.build(data)["promotions"], data["promotions"])
        self.assertEqual(record_board.summary(t.repo, "HEAD")["latest_promotion"], latest)
        self.assertEqual(len(data["panels"]), 2)
        path = t.repo / "records/promotions" / f"{second}.json"
        note = json.loads(path.read_text())
        note["run"] += 1
        path.write_text(json.dumps(note))
        t.save("Rewrite the source of an existing promotion")
        with self.assertRaises(ValueError):
            history.build(t.repo)

    def test_reject_ineligible_or_unrelated_reports(self):
        oid, data = self.merge()
        with self.assertRaises(ValueError):
            self.record(oid, data, 99)
        for path, value in [
            (("tier",), "quick"), (("promotion_passed",), False), (("review_required",), True),
            (("candidate_parents", 1), "c" * 40), (("scores", "regressions"), ["one"]),
            (("sources", "base", "archive_sha256"), "0" * 64),
            (("sources", "candidate", "submission_sha256"), "0" * 64),
            (("scores", "cases", 1, "base_score"), .5),
            (("scores", "cases", 1, "candidate_status"), "timeout"),
        ]:
            with self.subTest(path=path):
                bad = deepcopy(data)
                target = bad
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                with self.assertRaises(ValueError):
                    self.record(oid, bad)
        self.assertFalse(list((self.project.repo / "records").rglob("*.json")))

    def test_reject_mixed_reports_even_with_valid_receipt_digests(self):
        t = self.project
        oid, data = self.merge()
        self.record(oid, data)
        path = t.repo / "records/promotions" / f"{oid}.json"
        note = json.loads(path.read_text())
        base = note["base"]
        base["comparison_sha256"] = "f" * 64
        del base["receipt_sha256"]
        base["receipt_sha256"] = evidence.fingerprint(base)
        path.write_text(json.dumps(note))
        t.save("Mix two reports")
        with self.assertRaises(ValueError):
            history.build(t.repo)
