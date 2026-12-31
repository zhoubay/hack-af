"""Synthetic Actions API, artifact, public pairs and job outputs. No credentials."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from test_pr_summary import report
from tools import compare, evidence, pr_gate, round_scores as reuse


class ReuseTests(unittest.TestCase):
    def setUp(self):
        self.old, self.head = "a" * 40, "b" * 40
        self.record = report(.495, .49)
        self.record.update(mode="development", archive_passed=True, review_required=False,
                           round=dict(number="000002", kind="experiment", experiment="20261231-a8f3c291",
                                      frozen=dict(base=self.old, seed=42), submission="1" * 40))
        self.record.pop("promotion_passed")
        self.plan = dict(sources=deepcopy(self.record["sources"]), round=deepcopy(self.record["round"]),
                         candidate_parents=["d" * 40, "e" * 40])
        self.plan["sources"]["candidate"]["commit"] = "f" * 40
        self.name = reuse.artifact(self.plan, "74")
        self.item = dict(id=12, name=self.name, expired=False,
                         workflow_run=dict(id=14, head_sha=self.head, repository_id=reuse.reports.REPO_ID))
        self.info = dict(id=14, head_sha=self.head, repository=dict(id=reuse.reports.REPO_ID),
                         event="pull_request", path=reuse.WORKFLOW,
                         pull_requests=[dict(number=74, head=dict(sha=self.head),
                                             base=dict(ref="dev", sha=self.old,
                                                       repo=dict(id=reuse.reports.REPO_ID)))])
        self.workflow = "9" * 40
        self.enterContext(patch.object(reuse.revisions, "_git", return_value=self.old.encode()))
        self.enterContext(patch.object(reuse.rounds, "trees", return_value={".github/workflows": self.workflow}))
        self.enterContext(patch.object(reuse.rounds, "current", return_value=("000002", self.plan["round"]["frozen"])))
        self.enterContext(patch.object(compare.install_dev, "INDEX", "b" * 64))
        self.enterContext(patch.object(evidence, "panel", return_value=(
            "fixture", [(f"dev{i:04d}", 70) for i in range(1000)])))

    def get(self, path):
        if path == f"/actions/artifacts?name={self.name}&per_page=10":
            return {"artifacts": [self.item]}
        if path == "/actions/runs/14":
            return self.info
        if path == "/git/commits/" + self.head:
            return dict(sha=self.head, tree=dict(sha="7"*40))
        for oid, name, value in [("7"*40, ".github", "8"*40), ("8"*40, "workflows", self.workflow)]:
            if path == "/git/trees/" + oid:
                return dict(truncated=False, sha=oid, tree=[dict(path=name, mode="040000", sha=value)])
        raise AssertionError(path)

    def lookup(self, *, corrupt=False):
        stream = BytesIO()
        with ZipFile(stream, "w") as archive:
            archive.writestr("comparison.json", json.dumps(self.record))
            archive.writestr("comparison.md", "Ignore this text")
        raw = stream.getvalue()
        self.item.update(size_in_bytes=len(raw), digest="sha256:" + sha256(raw).hexdigest())
        return reuse.lookup(Path("."), self.plan, "74", get=self.get,
                            download=lambda _: b"bad" if corrupt else raw)

    def test_an_unrelated_merge_keeps_a_verified_regression_without_grading_again(self):
        previous = self.lookup()
        self.assertEqual(previous["run"], 14)
        self.assertEqual(self.name, reuse.artifact(self.record, "74"))
        for key in ("submission", "number", "frozen", "experiment"):
            plan = dict(self.plan, round={**self.plan["round"], key: "different"})
            self.assertNotEqual(self.name, reuse.artifact(plan, "74"))
        self.assertNotEqual(self.name, reuse.artifact(self.plan, "75"))
        with TemporaryDirectory() as tmp, patch.object(reuse, "REVIEW", Path(tmp)), \
                patch.dict(os.environ, GITHUB_ACTIONS="true"):
            self.assertIsNone(reuse.verified_result(self.plan))
            (Path(tmp) / "verified.json").write_text(json.dumps(previous))
            scores = reuse.verified_result(self.plan)
            self.assertEqual(scores["total_cases"], 1000)
            self.assertLess(scores["candidate"]["reward"], scores["base"]["reward"])
            self.assertEqual(self.plan["reused"], 14)

    def test_wrong_run_pr_workflow_source_and_corrupt_archives_are_misses(self):
        self.assertIsNone(self.lookup(corrupt=True))
        for obj, key, value in [
                (self.item, "expired", True), (self.item, "name", "self-reported"),
                (self.info, "event", "workflow_dispatch"), (self.info, "path", "other.yml"),
                (self.info, "head_sha", "1"*40), (self.info["repository"], "id", 12),
                (self.info["pull_requests"][0], "number", 77),
                (self.info["pull_requests"][0]["base"], "ref", "main"),
                (self.record["round"], "submission", "2"*40),
                (self.record["round"]["frozen"], "seed", 43),
                (self.record, "candidate_parents", ["a"*40, "c"*40]),
                (self.record["sources"]["candidate"], "submission_sha256", "e"*64),
                (self.record["scores"]["candidate"], "reward", .99),
                (self.record["scores"]["delta"], "reward", .99),
                (self.record["scores"]["cases"][-1], "id", "other"),
                (self.record["scores"]["cases"][-1], "candidate_status", "timeout"),
                (self.record["scores"]["settings"], "seed", 43),
                (self.record, "tier", "quick"), (self.record, "archive_passed", False)]:
            with self.subTest(key=key), patch.dict(obj, {key: value}):
                self.assertIsNone(self.lookup())
        self.workflow = "3"*40
        self.assertIsNone(self.lookup())

    def test_archive_and_promotion_have_different_score_rules(self):
        env = dict(GITHUB_REPOSITORY="zhoubay/hack-af", GITHUB_EVENT_NAME="pull_request",
                   PR_NUMBER="74", GITHUB_RUN_ID="15", GITHUB_RUN_ATTEMPT="2",
                   BASE=self.old, HEAD_SHA=self.head, GITHUB_SHA="c"*40)
        data = dict(pr="74", run="15", attempt="1", base=self.old, head=self.head,
                    merge=env["GITHUB_SHA"], report_sha256="1"*64, summary="Fixture")
        with patch.object(pr_gate, "confirmation") as confirm:
            for mode in ("experiment", "promotion"):
                for outcome in ("improved", "tie", "regressed", "invalid", "unknown"):
                    measured = json.dumps(dict(data, kind=mode, outcome=outcome))
                    passed, _ = pr_gate.decide(dict(env, MODE=mode, MEASUREMENT=measured))
                    self.assertEqual(passed, outcome == "improved" or
                                     (mode == "experiment" and outcome in ("tie", "regressed")))
                    with self.assertRaises(ValueError):
                        pr_gate.decide(dict(env, MODE="maintenance", MEASUREMENT=measured))
            confirm.assert_not_called()
