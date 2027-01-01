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
from tools import compare, evidence, pr_gate, round_runtime, round_scores as reuse


def runtime(runner, scorer):
    return dict(runner=dict(image=runner, runtime_sha256="3"*64), scorer=dict(image=scorer, runtime_sha256="4"*64))


class ReuseTests(unittest.TestCase):
    def setUp(self):
        self.old, self.head = "a" * 40, "b" * 40
        self.record = report(.495, .49)
        self.record.update(mode="development", archive_passed=True, review_required=False,
                           round=dict(number="000002", kind="experiment", experiment="20261231-a8f3c291",
                                      frozen=dict(base=self.old, seed=42), submission="1" * 40))
        self.record.pop("promotion_passed")
        self.record["origin"] = reuse._origin(self.record, "74", 14, 1)
        self.record["runtime"] = runtime("sha256:" + "1"*64, "sha256:" + "2"*64)
        self.plan = dict(sources=deepcopy(self.record["sources"]), round=deepcopy(self.record["round"]),
                         candidate_parents=["d" * 40, "e" * 40])
        self.plan["sources"]["candidate"]["commit"] = "f" * 40
        self.plan["origin"] = reuse._origin(self.plan, "74", 15, 1)
        self.plan["runtime"] = deepcopy(self.record["runtime"])
        self.name = reuse.artifact(self.plan, "74")
        self.item = dict(id=12, name=self.name, expired=False,
                         workflow_run=dict(id=14, head_sha=self.head, repository_id=reuse.reports.REPO_ID))
        self.info = dict(id=14, run_attempt=1, head_sha=self.head, repository=dict(id=reuse.reports.REPO_ID),
                         event="pull_request", path=reuse.WORKFLOW,
                         pull_requests=[dict(number=74, head=dict(sha=self.head),
                                             base=dict(ref="dev", sha=self.old,
                                                       repo=dict(id=reuse.reports.REPO_ID)))])
        self.workflow = "9" * 40
        self.merge = dict(sha="c"*40, tree=dict(sha="7"*40), parents=[dict(sha=self.old), dict(sha=self.head)])
        self.program = "1"*40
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
        if path == "/actions/runs/14/attempts/1":
            return dict(self.info, run_attempt=1)
        if path == "/git/commits/" + self.head:
            return dict(sha=self.head, tree=dict(sha="7"*40))
        if path == "/git/commits/" + "c"*40:
            return self.merge
        folders = {"7": {".github": "8"*40, "records": "6"*40}, "8": {"workflows": self.workflow},
                   "6": {"experiments": "5"*40}, "5": {"20261231-a8f3c291": "4"*40},
                   "4": {"submission": self.program}}
        for oid, entries in folders.items():
            if path == "/git/trees/" + oid*40:
                return dict(truncated=False, sha=oid*40, tree=[
                    dict(path=name, mode="040000", sha=value) for name, value in entries.items()])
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

    def test_updated_branch_and_fork_associations_do_not_rewrite_the_event(self):
        linked = self.info["pull_requests"][0]
        linked["head"]["sha"] = "e"*40
        linked["base"]["sha"] = "d"*40
        # The old dev can already contain another experiment relative to the frozen baseline.
        self.record["candidate_parents"][0] = self.merge["parents"][0]["sha"] = "0"*40
        self.record["origin"]["base"] = "0"*40
        with patch.object(reuse.revisions, "_git", return_value=("0"*40 + "\n" + self.old).encode()):
            self.assertEqual(self.lookup()["run"], 14)
            self.info.update(pull_requests=[], run_attempt=2)
            self.assertEqual(self.lookup()["run"], 14)
            self.record["origin"]["pr"] = "75"
            self.assertIsNone(self.lookup())
            self.record["origin"]["pr"] = "74"
        self.assertIsNone(self.lookup())  # The measured base must be in the dev history.

    def test_event_identity_is_pinned_before_upload(self):
        env = dict(GITHUB_REPOSITORY="zhoubay/hack-af", GITHUB_REPOSITORY_ID=str(reuse.reports.REPO_ID),
                   GITHUB_EVENT_NAME="pull_request", GITHUB_REF="refs/pull/74/merge", GITHUB_BASE_REF="dev",
                   PR_NUMBER="74", GITHUB_RUN_ID="14", GITHUB_RUN_ATTEMPT="1",
                   BASE=self.old, HEAD_SHA=self.head, GITHUB_SHA="c"*40)
        self.assertEqual(reuse.origin(self.record, env), self.record["origin"])
        for field in env:
            with self.subTest(field=field), self.assertRaises(ValueError):
                reuse.origin(self.record, dict(env, **{field: "other"}))

    def test_a_reuse_report_is_only_a_hint_to_the_original_unexpired_artifact(self):
        def archived(item, record):
            stream = BytesIO()
            with ZipFile(stream, "w") as archive:
                archive.writestr("comparison.json", json.dumps(record))
                archive.writestr("comparison.md", "irrelevant")
            data = stream.getvalue()
            item.update(size_in_bytes=len(data), digest="sha256:" + sha256(data).hexdigest())
            return data

        hint = dict(self.item, id=16, workflow_run=dict(self.item["workflow_run"], id=15))
        content = {12: archived(self.item, self.record), 16: archived(hint, {"reused": 14})}

        def get(path):
            if path.startswith("/actions/artifacts?"):
                return {"artifacts": [hint]}
            if path == "/actions/runs/15":
                return dict(self.info, id=15)
            if path == "/actions/runs/14/artifacts?per_page=100":
                return {"artifacts": [self.item]}
            return self.get(path)

        def lookup():
            return reuse.lookup(Path("."), self.plan, "74", get=get, download=lambda i: content[i["id"]])
        self.assertEqual(lookup()["run"], 14)
        with patch.dict(self.item, expired=True):
            self.assertIsNone(lookup())
        content[12] = archived(self.item, {"reused": 15})
        self.assertIsNone(lookup())

    def test_changed_or_unverifiable_runtimes_force_fresh_measurement(self):
        previous = self.lookup()
        with TemporaryDirectory() as tmp, patch.object(reuse, "REVIEW", Path(tmp)), \
                patch.dict(os.environ, GITHUB_ACTIONS="true"):
            path = Path(tmp) / "verified.json"
            path.write_text(json.dumps(previous))
            for role in ("runner", "scorer"):
                with patch.dict(self.plan["runtime"][role], runtime_sha256="0"*64):
                    self.assertIsNone(reuse.verified_result(self.plan))
                    self.assertIn("equivalence", self.plan["fresh_reason"])
                    self.assertNotIn("reused", self.plan)
            with patch.dict(self.plan, runtime=None):
                self.assertIsNone(reuse.verified_result(self.plan))
            with patch.dict(self.plan["runtime"]["runner"], image="sha256:" + "e"*64):
                rebuilt = deepcopy(self.plan)
                self.assertIsNotNone(reuse.verified_result(rebuilt))
                self.assertEqual(rebuilt["measured_runtime"], previous["report"]["runtime"])
            path.write_text("{")
            self.assertIsNone(reuse.verified_result(self.plan))

    def test_measure_configuration_and_binaries_without_mounting_a_submission(self):
        image = "sha256:" + "1"*64
        config = dict(Id=image, Os="linux", Architecture="amd64", Config={"Env": ["SEED=42"]})
        with patch.object(round_runtime.subprocess, "check_output") as docker:
            def measure():
                docker.side_effect = [json.dumps([config]).encode(), b"a"*64]
                return round_runtime._inspect("runner", image)["runtime_sha256"]
            digest = measure()
            cmd = docker.call_args.args[0]
            self.assertIn("--network=none", cmd)
            self.assertIn("--read-only", cmd)
            self.assertNotIn("--mount", cmd)
            config["Config"] = {"Env": ["SEED=7"]}
            self.assertNotEqual(measure(), digest)
            config["Architecture"] = "arm64"
            docker.side_effect = [json.dumps([config]).encode()]
            self.assertIsNone(round_runtime.measure(image, image))

    @unittest.skipIf(os.name == "nt", "Linux container permission bits")
    def test_read_only_runtime_ignores_write_bits_but_checks_execution_and_bytes(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "engine"
            path.write_bytes(b"engine")
            path.chmod(0o644)
            digest = round_runtime._digest([tmp])
            path.chmod(0o664)
            self.assertEqual(round_runtime._digest([tmp]), digest)
            path.chmod(0o755)
            self.assertNotEqual(round_runtime._digest([tmp]), digest)
            path.chmod(0o644)
            path.write_bytes(b"different")
            self.assertNotEqual(round_runtime._digest([tmp]), digest)

    def test_wrong_run_pr_workflow_source_and_corrupt_archives_are_misses(self):
        self.assertIsNone(self.lookup(corrupt=True))
        for obj, key, value in [
                (self.item, "expired", True), (self.item, "name", "self-reported"),
                (self.info, "event", "workflow_dispatch"), (self.info, "path", "other.yml"),
                (self.info, "head_sha", "1"*40), (self.info["repository"], "id", 12),
                (self.info["pull_requests"][0], "number", 77),
                (self.info["pull_requests"][0]["base"], "ref", "main"),
                (self.record["origin"], "pr", "75"), (self.record["origin"], "run", 17),
                (self.record["origin"], "attempt", 2), (self.record["origin"], "base", "1"*40),
                (self.record["origin"], "merge", "1"*40), (self.record["origin"], "repository_id", 17),
                (self.merge["parents"][0], "sha", "3"*40), (self.merge["parents"][1], "sha", "5"*40),
                (self.record["scores"]["settings"], "runner_image", "sha256:" + "6"*64),
                (self.record["scores"]["settings"], "scorer_image", "sha256:" + "7"*64),
                (self.record, "runtime", None), (self.record, "origin", None),
                (self.record["scores"], "ties", 15), (self.record["scores"], "recoveries", ["dev0000"]),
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
        self.program = "4"*40
        self.assertIsNone(self.lookup())
        self.program = "1"*40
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
