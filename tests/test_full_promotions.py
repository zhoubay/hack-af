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

    def record(self, oid, data, pr=28):
        t = self.project
        t.file.write_text(json.dumps(data))
        return promotions.record(t.repo, t.file, oid, pr, 1000 + pr, 2)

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
