"""Maintainer decisions are distinct from a contributor's own reported status."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import attempt_evidence, attempts, credit_review as review, static_review
from test_attempt_evidence import receipts


def experiment(n, *parents, task="T001", change=-0.125):
    plan, _, r = receipts(task=task, change=change)
    e = {key: r[key] for key in attempt_evidence.METRICS}
    e.update(evaluation_tier=r["tier"], result=r["status"], task_digest="1" * 64,
             trial_id=f"cccccccc-0000-4000-b000-{n:012d}")
    return dict(attempt_id=f"A{n:020x}", format=1, task=task, parent_attempts=list(parents),
                author_id=n, contributor=f"user-{n}", comment=n, issue=15, created_at="2026-12-12T12:00:01Z",
                base_commit=plan["base_commit"], status=attempt_evidence.default_status(e),
                evidence=e, hypothesis="A change may improve this panel.", experiments=["Single control."],
                findings=["Reviewed comparison."], limitations=["One panel."], next_steps=["Repeat."])


def role(name, **extra):
    return dict(role=name, reason="Verified in the fixed panel comparison.", **extra)


def cite(target, kind="replicates"):
    return dict(attempt_id=target, kind=kind, reason="Reused the panel and original controls.")


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.archive = Path(tmp.name).resolve()
        self.pins = {}
        self.enterContext(patch.object(review, "ARCHIVE", self.archive))
        self.enterContext(patch.object(review, "REVIEWED", self.pins))
        self.first = experiment(1)
        self.key = self.first["attempt_id"]
        self.second = experiment(2, self.key)
        self.replication = role("independent_replication", target=self.key, outcome="not_confirmed")
        self.proposal = role("rule_proposal", proposal="Q001")
        self.negative = role("valuable_negative")
        self.finding = role("audit_finding", finding="F001")

    def decision(self, row, *roles, refs=(), pin=True, **extra):
        data = dict(review._template(row), roles=list(roles), references=list(refs))
        data.update(extra)
        key = row["attempt_id"]
        raw = attempts.encode(data)
        (self.archive / (key + ".json")).write_bytes(raw)
        if pin:
            self.pins[key] = sha256(raw).hexdigest()
        return dict(roles=list(roles), references=list(refs))

    def test_preview_omits_unpinned_credit_and_detects_changes(self):
        rows = attempts.ordered([self.first])
        expected = self.decision(self.first, self.negative, pin=False)
        self.assertEqual(review.reviewed(rows), {})
        with self.assertRaisesRegex(ValueError, "pins"):
            review.check(rows)
        with patch.object(attempts, "reviewed", return_value=rows):
            proposed = review.preview(self.key)
        self.assertEqual(proposed["review"], expected)
        self.assertNotIn("trial_id", str(proposed))
        self.pins.update(proposed["pin"])
        self.assertEqual(review.check(rows)["reviews"], 1)
        self.assertEqual(review.reviewed(rows), {self.key: expected})
        with self.assertRaisesRegex(ValueError, "digest"):
            review.reviewed([dict(self.first, author_id=55)])
        self.decision(self.first, self.proposal, pin=False)
        with self.assertRaisesRegex(ValueError, "Unreviewed"):
            review.reviewed(rows)

    def test_reject_links_or_bad_json(self):
        self.decision(self.first, self.negative)
        path = self.archive / (self.key + ".json")
        other = self.archive / "other.json"
        path.rename(other)
        try:
            path.symlink_to(other)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
            # A non-admin Windows account can still test the no-links rule.
            path.hardlink_to(other)
        with self.assertRaises(ValueError):
            review.reviewed([self.first])
        path.unlink()
        raw = b'{"roles":[],"roles":[]}'
        path.write_bytes(raw)
        self.pins[self.key] = sha256(raw).hexdigest()
        with self.assertRaises(ValueError):
            review.reviewed([self.first])

    def test_role_and_outcome_are_separate(self):
        rows = attempts.ordered([self.first, self.second])
        a = self.decision(self.first, self.negative, self.proposal)
        b = self.decision(self.second, self.replication, refs=[cite(self.key)])
        self.assertEqual(review.reviewed(rows), {self.key: a, self.second["attempt_id"]: b})
        self.assertEqual(self.second["status"], "negative_result")

    def test_reviewed_use_can_cover_a_subset_of_parents(self):
        third = experiment(3, self.key, self.second["attempt_id"])
        rows = attempts.ordered([self.first, self.second, third])
        decision = self.decision(third, refs=[cite(self.key, "explains")])
        self.assertEqual(review.reviewed(rows), {third["attempt_id"]: decision})
        for refs in ([], [cite(self.key)] * 2, [cite(third["attempt_id"])], [cite(self.key, "other")],
                     [dict(cite(self.key), reason="Email me at test@example.invalid")]):
            self.decision(third, refs=refs)
            with self.subTest(refs=refs), self.assertRaises(ValueError):
                review.reviewed(rows)

    def test_independent_replication_checks_authors_trial_and_inputs(self):
        for key, value in (("author_id", 1), ("trial_id", self.first["evidence"]["trial_id"]),
                           ("patch_sha256", "e" * 64), ("evaluation_tier", "full"),
                           ("result", "invalid")):
            b = deepcopy(self.second)
            (b if key == "author_id" else b["evidence"])[key] = value
            self.decision(b, self.replication, refs=[cite(self.key)])
            with self.subTest(key=key), self.assertRaises(ValueError):
                review.reviewed([self.first, b])
        for credit, refs in ((self.replication, []), (self.replication, [cite(self.key, "uses")]),
                             (dict(self.replication, outcome="unknown"), [cite(self.key)])):
            self.decision(self.second, credit, refs=refs)
            with self.assertRaises(ValueError):
                review.reviewed([self.first, self.second])

    def test_changed_baseline_requires_identical_experiment_inputs(self):
        self.second["base_commit"] = "c" * 40
        rows = attempts.ordered([self.first, self.second])
        self.decision(self.second, self.replication, refs=[cite(self.key)])
        with patch.object(review.revisions, "_git", return_value=b"same\0" * len(review.INPUTS)) as git:
            self.assertEqual(len(review.reviewed(rows)), 1)
            self.assertTrue(all(call.args[0] == review.ROOT for call in git.call_args_list))
        versions = [tree * len(review.INPUTS) for tree in (b"old\0", b"new\0")]
        with patch.object(review.revisions, "_git", side_effect=versions):
            with self.assertRaisesRegex(ValueError, "inputs"):
                review.reviewed(rows)

    def test_only_catalog_is_optional_in_replication_source(self):
        paths = ["submission", *review.EVALUATOR_INPUTS]
        def tree(files):
            return b"".join(b"object\t" + name.encode() + b"\0" for name in files)
        with patch.object(review.revisions, "_git", return_value=tree(paths)):
            self.assertEqual(review._source("a"*40), tree(paths))
        with patch.object(review.revisions, "_git", return_value=tree([*paths[:-1], "rules/catalog.json"])):
            with self.assertRaisesRegex(ValueError, "Incomplete replication"):
                review._source("a"*40)

    def test_decline_needs_valid_change_and_proposal_needs_distinct_work(self):
        cases = [(experiment(1, change=0), self.negative), (experiment(1, change=0.125), self.negative),
                 (experiment(1, task="T003", change=0), self.proposal), (self.first, self.finding),
                 (self.first, dict(self.negative, reason="token: secret")), (self.first, role("score")),
                 (self.first, dict(self.proposal, author_id=22))]
        for row, claim in cases:
            self.decision(row, claim)
            with self.subTest(claim=claim), self.assertRaises(ValueError):
                review.reviewed([row])
        self.pins.clear()
        self.decision(self.second, self.proposal)
        with self.assertRaisesRegex(ValueError, "parent"):
            review.reviewed([self.first, self.second])

    def test_duplicate_proposal_number_or_patch(self):
        self.decision(self.first, self.proposal)
        another = dict(experiment(2), author_id=1)
        for proposal, patch_sha in (("Q002", "d" * 64), ("Q001", "e" * 64)):
            another["evidence"]["patch_sha256"] = patch_sha
            self.decision(another, dict(self.proposal, proposal=proposal))
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                review.reviewed(attempts.ordered([self.first, another]))

    def test_repeated_negative_or_replication_by_one_person(self):
        again = dict(experiment(3, self.key), author_id=2)
        rows = attempts.ordered([self.first, self.second, again])
        for role_claim in (self.replication, self.negative):
            for row in (self.second, again):
                self.decision(row, role_claim, refs=[cite(self.key)])
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                review.reviewed(rows)

    def test_only_confirmed_observation_or_completed_audit(self):
        row = dict(self.first, kind="static_review", format=2, attempt_id=static_review.identifier(1),
                   status="observation", evidence=dict(references=[
                       dict(path="records/experiments/pr-8.json", start=5, end=10)]))
        del row["experiments"]
        audit = experiment(2, task="T003", change=0)
        self.decision(row, self.finding)
        self.decision(audit, role("audit_finding", finding="F002"))
        self.assertEqual(len(review.reviewed(attempts.ordered([row, audit]))), 2)
        duplicate = dict(audit, author_id=1)
        self.decision(duplicate, self.finding)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            review.reviewed(attempts.ordered([row, duplicate]))
        self.decision(audit, self.finding)
        self.assertEqual(len(review.reviewed(attempts.ordered([row, audit]))), 2)
        row["status"] = "open_question"
        self.decision(row, self.finding)
        with self.assertRaisesRegex(ValueError, "observation"):
            review.reviewed(attempts.ordered([row, audit]))
