"""Offline, synthetic receipts for completed and interrupted research sessions."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools import attempt_evidence as evidence


def receipts(task="T001", *, auto=False, change=-0.125):
    base, candidate, tier = "a" * 40, "b" * 40, "extended" if auto else "quick"
    n = 100 if auto else 12
    row = dict(base_commit=base, task=task, tier=tier, auto_pr=auto, budget_sec=900, run="abcd12345678")
    origin = dict(source="local", task="zhoubay/hack-af-improve", task_revision=None,
                  base_commit=base, task_digest="9" * 64, trial_id="cccccccc-0000-4000-b000-000000000001",
                  job_id="11111111-0000-4000-8000-000000000001")
    result = dict(base_commit=base, candidate_commit=candidate, research_task=task,
                  patch_sha256=evidence.EMPTY_PATCH if task == "T003" else "d" * 64,
                  status="improved" if change > 0 else "no_improvement", delta=change,
                  eligible=auto and change > 0, harbor=origin)
    review = dict(result, tier=tier, base_score=0.25, candidate_score=0.25 + change,
                  base_valid_rate=1.0, candidate_valid_rate=1.0, total_cases=n,
                  wins=n if change > 0 else 0, ties=n if change == 0 else 0,
                  losses=n if change < 0 else 0, reward=max(change, 0.0))
    if auto:
        result["publication"] = "unconfirmed" if result["eligible"] else "not_eligible"
    run = dict(start=base, tier=tier, budget_sec=900, agent="session", official=False, rounds=[result])
    return row, run, review


class AttemptEvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name).resolve() / "abcd12345678"
        self.trial = self.directory / "trial"
        (self.trial / "review").mkdir(parents=True, mode=0o700)

    def extract(self, row, run, review, state="finished"):
        (self.trial / "run.json").write_text(json.dumps(run))
        (self.trial / "review/review.json").write_text(json.dumps(review))
        return evidence.extract(self.directory, row, state)

    def test_only_final_sessions_and_no_invented_measurement(self):
        row, run, review = receipts()
        for state in ("not_started", "ready", "reviewing", "starting", "finished"):
            with self.subTest(state), self.assertRaises(ValueError):
                evidence.extract(self.directory, row, state)
        empty = evidence.extract(self.directory, row, "failed")
        self.assertEqual(empty, {"result": "not_measured", "evaluation_tier": "quick"})
        self.assertEqual(evidence.default_status(empty), "technical_failure")
        (self.trial / "run.json").write_text(json.dumps(run))
        with self.assertRaises(ValueError):
            evidence.extract(self.directory, row, "failed")

    def test_result_and_only_whitelisted_fields_survive_projection(self):
        row, run, review = receipts()
        (self.trial / "review/experiments.json").write_text('{"note":"secret"}')
        run["rounds"][0]["private"] = "secret"
        review["private"] = "secret"
        record = self.extract(row, run, review)
        self.assertEqual(evidence.default_status(record), "negative_result")
        self.assertEqual(record["trial_id"], review["harbor"]["trial_id"])
        for value in ("secret", "eligible", "reward", "job_id", row["run"], row["base_commit"]):
            self.assertNotIn(value, json.dumps(record))
        self.assertEqual(evidence.default_status(self.extract(*receipts(change=0.125))), "positive_result")
        review["candidate_valid_rate"] = 0.5
        run["rounds"][0]["status"] = review["status"] = "invalid"
        self.assertEqual(evidence.default_status(self.extract(row, run, review)), "technical_failure")

    def test_read_only_task_allows_ties_and_requires_empty_patch(self):
        row, run, review = receipts(task="T003", change=0.0)
        self.assertEqual(evidence.default_status(self.extract(row, run, review)), "inconclusive")
        review["patch_sha256"] = run["rounds"][0]["patch_sha256"] = "e" * 64
        with self.assertRaises(ValueError):
            self.extract(row, run, review)

    def test_failed_publication_preserves_evidence_without_assuming_pr(self):
        row, run, review = receipts(auto=True, change=0.125)
        record = self.extract(row, run, review, "failed")
        self.assertNotIn("pr", record)
        self.assertEqual(evidence.default_status(record), "positive_result")
        candidate = review["candidate_commit"]
        pr = dict(created=True, number=22, base_branch="dev", base=row["base_commit"], candidate=candidate,
                  branch="harbor/" + candidate, url="https://github.com/zhoubay/hack-af/pull/22")
        result = run["rounds"][0]
        result["pull_request"] = pr
        with self.assertRaises(ValueError):
            self.extract(row, run, review)
        result["publication"] = "created"
        self.assertEqual(self.extract(row, run, review), dict(record, pr=22))
        pr["created"] = False
        result["publication"] = "reused"
        self.assertEqual(self.extract(row, run, review), dict(record, pr=22))
        for key, value in (("base", "d" * 40), ("base_branch", "main"), ("candidate", "c" * 40),
                           ("branch", "arbitrary"), ("url", "other"), ("number", True)):
            with self.subTest(key), self.assertRaises(ValueError):
                result["pull_request"] = dict(pr, **{key: value})
                self.extract(row, run, review)

    def test_mismatched_receipts_are_never_downgraded_to_technical_failure(self):
        for key, value in (("base_commit", "f" * 40), ("candidate_commit", "8" * 40), ("delta", False),
                           ("status", "improved"), ("research_task", "T003"), ("harbor", {}),
                           ("eligible", True), ("patch_sha256", "a" * 64), ("tier", "full"), ("reward", 1),
                           ("sources", {"base": {"commit": "1" * 40}, "candidate": {"commit": "2" * 40}})):
            row, run, review = receipts()
            review[key] = value
            with self.subTest(key), self.assertRaises(ValueError):
                self.extract(row, run, review, "failed")
        for key, value in (("agent", "oracle"), ("rounds", []), ("start", "bad"), ("budget_sec", 1),
                           ("tier", "extended"), ("official", True)):
            row, run, review = receipts()
            run[key] = value
            with self.subTest(key), self.assertRaises(ValueError):
                self.extract(row, run, review)

    def test_reject_edited_or_unsafe_summary_data(self):
        data = self.extract(*receipts())
        for invalid in (None, [], {"evaluation_tier": []}, {"result": "invalid"},
                        dict(data, delta=float("nan")), dict(data, pr=1), dict(data, candidate_score=0.8),
                        dict(data, result="improved"), dict(data, base_valid_rate=0.7), dict(data, ties=False),
                        dict(data, total_cases=12.0), dict(data, evaluation_tier="full"), dict(data, delta=-1),
                        dict(data, extra="payload"), dict(data, task_digest="secret"),
                        dict(data, trial_id="../private"), dict(data, patch_sha256=evidence.EMPTY_PATCH),
                        dict(data, wins=12, losses=0), dict(data, losses=0),
                        {"result": "not_measured", "evaluation_tier": "quick", "delta": 0}):
            with self.subTest(invalid), self.assertRaises(ValueError):
                evidence.validate(invalid)
        with self.assertRaises(ValueError):
            evidence.validate(data, base_commit=data["candidate_commit"])

    def test_unlinked_and_bounded_receipts_only(self):
        row, run, review = receipts()
        self.extract(row, run, review)
        path = self.trial / "run.json"
        content = path.read_text()
        backup = self.directory / "copy.json"
        backup.write_text(content)
        for data in (content[:-1] + ', "tier":"quick"}', " " * (1 << 20) + content):
            path.write_text(data)
            with self.assertRaises(ValueError):
                evidence.extract(self.directory, row, "failed")
        path.unlink()
        for create in (lambda: path.symlink_to(backup), lambda: os.link(backup, path), lambda: os.mkfifo(path)):
            create()
            with self.assertRaises(ValueError):
                evidence.extract(self.directory, row, "failed")
            path.unlink()
