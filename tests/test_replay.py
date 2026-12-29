"""Real Git handoff. Only the Harbor/Docker boundary and remote identity are synthetic."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import (attempt_archive, attempt_sharing, attempts, contribute, credit_review,
                   improve, improve_review, replay, replay_run, research_history, trial_links)
from test_attempt_evidence import receipts
from test_credit_review import cite, role
from test_attempts import isolate_credits


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        cls.repo = root / "source"
        cls.repo.mkdir()
        git = improve_review._git
        git(cls.repo, "init", "--quiet", "--template=")
        files = {}
        for name in ("submission", "rules"):
            shutil.copytree(replay.ROOT / name, cls.repo / name)
            for path in (cls.repo / name).rglob("*"):
                if path.is_file():
                    files[path.relative_to(cls.repo).as_posix()] = path.read_bytes()
        for name in ("benchmark/fixture", *credit_review.EVALUATOR_INPUTS[1:]):
            path = cls.repo / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"# synthetic evaluator identity\n")
        git(cls.repo, "add", "submission", "rules/catalog.json", "tools", "benchmark")
        git(cls.repo, "commit", "-qm", "Control", timestamp=1700000000)
        cls.base = git(cls.repo, "rev-parse", "HEAD").decode().strip()
        files["submission/predict.py"] += b"\n# Synthetic replay handoff\n"
        files["tests/test_replay_example.py"] = b'raise RuntimeError("never execute")\n'
        work = root / "candidate.git"
        cls.candidate, _ = improve_review._candidate(cls.repo, cls.base, files, work)
        cls.change = improve_review.patch_bytes(work, cls.base, cls.candidate)
        # The recipient never has the original candidate Git object or local run.

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        isolate_credits(self, self.root)
        (self.root / "attempts").mkdir()
        self.enterContext(patch.object(attempts, "ARCHIVE", self.root / "attempts"))
        self.enterContext(patch.object(attempts, "REVIEWED", {}))
        self.enterContext(patch.object(replay, "ROOT", self.repo))
        self.enterContext(patch.object(contribute, "ROOT", self.root))
        self.line = [self.base]
        plan, run, review = receipts(auto=True)
        plan.update(issue=15, started_at=123, base_commit=self.base)
        review["harbor"]["base_commit"] = run["start"] = self.base
        for item in (run["rounds"][0], review):
            item.update(base_commit=self.base, candidate_commit=self.candidate,
                        patch_sha256=sha256(self.change).hexdigest())
        self.author = contribute.workspace() / plan["run"]
        self.author.mkdir(mode=0o700)
        self.run_id = plan["run"]
        self.review = self.author / "trial/review"
        self.review.mkdir(parents=True, mode=0o700)
        (self.author / "trial").chmod(0o700)
        (self.author / ".session-worker").write_bytes(b"ok\n")
        (self.author / "session.log").write_text("PRIVATE_LOG")
        (self.review / "candidate.bundle").write_bytes(b"PRIVATE_BUNDLE")
        (self.review / "changes.patch").write_bytes(self.change)
        improve.save(self.author / "plan.json", plan)
        improve.save(self.author / "trial/run.json", run)
        improve.save(self.review / "review.json", review)
        draft = self.cli("report")["attempt"]
        draft.update(hypothesis="A testable change.", findings=["A decline."], next_steps=["Repeat it."])
        (self.author / attempt_sharing.DRAFT).write_bytes(attempts.encode(draft))
        self.key = draft["attempt_id"]
        self.original = dict(draft, author_id=1, contributor="alice", issue=15, comment=99,
                             created_at="2026-12-12T12:00:00Z")
        self.pin(self.original)

    def cli(self, command, *flags):
        return contribute.dispatch(contribute.options().parse_args([command, self.run_id, *flags]))

    def pin(self, row):
        key = row["attempt_id"]
        raw = attempts.encode(row)
        (attempts.ARCHIVE / (key + ".json")).write_bytes(raw)
        attempts.REVIEWED[key] = sha256(raw).hexdigest()

    def export(self):
        preview = self.cli("export")
        self.assertFalse(preview["written"])
        self.assertFalse((self.author / self.key).exists())
        return Path(self.cli("export", "--confirm", preview["confirm"])["directory"])

    def archive(self):
        folder = self.export()
        preview = replay.stage(self.key, folder, self.line)
        self.assertFalse((replay.ARCHIVE / self.key).exists())
        result = replay.stage(self.key, folder, self.line, preview["sha256"])
        replay.REVIEWED.update(result["pin"])
        shutil.rmtree(self.author)

    def test_consent_disclosure_and_legacy(self):
        self.assertEqual(attempt_archive.check()["attempts"], 1)
        self.assertNotIn("replay_available", attempts.summary(self.original))
        with self.assertRaisesRegex(ValueError, "No reviewed materials"):
            replay.inspect(self.key, self.line)
        with self.assertRaises(ValueError):
            self.cli("export", "--confirm", "0" * 64)
        folder = self.export()
        self.assertEqual({x.name for x in folder.iterdir()}, {"manifest.json", "changes.patch"})
        self.assertEqual((folder / replay.PATCH).read_bytes(), self.change)
        raw = (folder / replay.MANIFEST).read_text()
        for text in ("PRIVATE", "trial_id", "job_id", "log", "notes", "alice", self.run_id):
            self.assertNotIn(text, raw)
        (folder / "extra").write_text("rejected")
        with self.assertRaises(ValueError):
            replay.stage(self.key, folder, self.line)
        with self.assertRaises(ValueError):
            replay.source("../attempts")
        with self.assertRaises(ValueError):
            replay._manifest(self.original, b"")

    def test_wrong_manifest_patch_pin_or_baseline(self):
        folder = self.export()
        file = folder / replay.MANIFEST
        raw = file.read_bytes()
        for key in ("attempt_id", "task", "candidate_commit", "evaluation_tier", "base_commit",
                    "patch_sha256", "attempt_sha256", "consent"):
            data = json.loads(raw)
            data[key] = "changed"
            file.write_bytes(attempts.encode(data))
            with self.subTest(key=key), self.assertRaises(ValueError):
                replay.stage(self.key, folder, self.line)
        file.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "baseline"):
            replay.stage(self.key, folder, [])
        with self.assertRaisesRegex(ValueError, "preview"):
            replay.stage(self.key, folder, self.line, "f" * 64)
        (folder / replay.PATCH).write_bytes(self.change + b"\n")
        with self.assertRaises(ValueError):
            replay.stage(self.key, folder, self.line)
        with self.assertRaises(ValueError):
            replay.inspect(self.key, self.line)
        (folder / replay.PATCH).unlink()
        os.link(self.review / replay.PATCH, folder / replay.PATCH)
        with self.assertRaises(ValueError):
            replay.stage(self.key, folder, self.line)

    def test_no_credentials_or_unmeasured_attempts(self):
        record = deepcopy(self.original)
        patch_data = self.change + b"\n-API_KEY = 'synthetic-value'\n"
        record["evidence"]["patch_sha256"] = sha256(patch_data).hexdigest()
        with self.assertRaisesRegex(ValueError, "credential"):
            replay._manifest(record, patch_data)
        record.update(status="technical_failure", evidence={"result": "not_measured",
                                                           "evaluation_tier": "quick"})
        with self.assertRaisesRegex(ValueError, "valid measurement"):
            replay._manifest(record, self.change)

    def test_wrong_candidate_and_out_of_scope_even_with_matching_hash(self):
        folder = self.export()
        change = self.change.replace(b"tests/test_replay_example.py", b"tools/bypass.py")
        for data in (self.change, change, change.replace(b"tools/bypass.py", b"../outside.py")):
            bad = deepcopy(self.original)
            bad["evidence"].update(candidate_commit="7" * 40, patch_sha256=sha256(data).hexdigest())
            self.pin(bad)
            (folder / replay.PATCH).write_bytes(data)
            (folder / replay.MANIFEST).write_bytes(attempts.encode(replay._manifest(bad, data)))
            with self.subTest(data=data[-60:]), self.assertRaises(ValueError):
                replay.stage(self.key, folder, self.line)
        self.assertFalse((self.root / "outside.py").exists())
        self.assertFalse((self.repo / "tools/bypass.py").exists())

    def test_unpinned_modified_and_linked_files(self):
        self.archive()
        directory = replay.ARCHIVE / self.key
        replay.check(attempts.reviewed(), self.line)
        with patch.object(replay, "reconstruct", side_effect=AssertionError("shallow check")):
            attempt_archive.check()
        self.assertTrue(attempts.summary(self.original)["replay_available"])
        self.assertTrue(research_history._attempts(self.line)[0]["replay_available"])
        self.assertFalse(replay.inspect(self.key, self.line)["scored"])
        digest = replay.REVIEWED.pop(self.key)
        with self.assertRaises(ValueError):
            attempt_archive.check()
        replay.REVIEWED[self.key] = "0" * 64
        with self.assertRaises(ValueError):
            replay.inspect(self.key, self.line)
        replay.REVIEWED[self.key] = digest
        outside = self.root / "outside"
        directory.rename(outside)
        directory.symlink_to(outside, target_is_directory=True)
        with self.assertRaises((ValueError, OSError)):
            replay.inspect(self.key, self.line, run=True)

    def prepare_trial(self, fresh=True, delta=-0.125):
        def build(repo, base, task, *, main):
            self.assertEqual(improve_review._git(repo, "rev-parse", main).decode().strip(), self.base)
            (task / "environment").mkdir(parents=True)
            (task / "solution").mkdir()

        def launch(args, work, task, base):
            self.assertEqual((args.agent, args.model), ("oracle", None))
            self.assertIn("--chown=contestant:contestant replay/", (task / "environment/Dockerfile").read_text())
            trial = work / "jobs/job/trial"
            received = trial / "artifacts/app/proposal"
            shutil.copytree(task / "environment/replay", received)
            original = self.original["evidence"]["trial_id"]
            improve.save(trial / "result.json", dict(task_name=trial_links.TASK,
                         id=original[:-1] + "2" if fresh else original, config={"job_id": original}))
            improve.save(trial / "lock.json", dict(task=dict(type="local", name=trial_links.TASK,
                                                             digest="e" * 64)))
            return received, self.fingerprints

        def compare(repo, base, candidate, out, tier, check_only, *images):
            self.assertEqual((base, candidate, tier, check_only), (self.base, self.candidate, "extended", False))
            def side(name, reward):
                return dict(self.fingerprints[name], reward=reward, median_runtime_sec=1, valid_rate=1)
            scores = dict(total_cases=100, base=side("base", 0.25), candidate=side("candidate", 0.25 + delta),
                          wins=0, ties=0, losses=100)
            return dict(scores=scores, tier=tier, review_required=False, rules={}, sources=self.fingerprints)

        self.fingerprints = {"base": dict(submission_sha256="a" * 64, commit=self.base),
                             "candidate": dict(submission_sha256="b" * 64, commit=self.candidate)}
        self.enterContext(patch.object(replay_run.improve_task, "build", build))
        self.enterContext(patch.object(improve, "launch", launch))
        self.enterContext(patch.object(improve_review, "_compare", compare))

    def test_independent_handoff_and_no_duplicate_credit(self):
        self.archive()
        with self.assertRaises(ValueError):
            improve_review._git(self.repo, "cat-file", "-e", self.candidate)
        self.prepare_trial()
        result = replay.inspect(self.key, self.line, run=True)
        self.assertTrue(result["aggregate_match"])
        self.assertFalse(result["credit_awarded"])
        self.run_id = result["run"]
        self.assertEqual(self.cli("status")["status"], "finished")
        draft = self.cli("report")["attempt"]
        self.assertEqual(draft["parent_attempts"], [self.key])
        self.assertNotEqual(draft["evidence"]["trial_id"], self.original["evidence"]["trial_id"])
        draft.update(hypothesis="Repeat.", findings=["Same decline."], next_steps=["Check generality."])
        path = contribute.workspace() / self.run_id / attempt_sharing.DRAFT
        path.write_bytes(attempts.encode(draft))
        preview = self.cli("share", "--issue", "35")
        self.assertFalse(preview["written"])
        with patch.object(attempt_sharing.improve_publish, "GitHub") as client:
            client.return_value.api.return_value = {"id": 1}
            with self.assertRaisesRegex(ValueError, "Self-replay"):
                self.cli("share", "--issue", "35", "--publish", "--confirm", preview["confirm"])
            client.return_value.api.assert_called_once_with("user")
        path.write_bytes(attempts.encode(dict(draft, parent_attempts=[])))
        with self.assertRaisesRegex(ValueError, "citation"):
            self.cli("share")
        row = dict(draft, issue=15, contributor="bob", author_id=2, comment=100,
                   created_at="2026-12-12T12:05:00Z")
        index = {r["attempt_id"]: r for r in attempts.ordered([self.original, row])}
        def verify(record, seen):
            decision = credit_review._template(record)
            decision.update(roles=[role("independent_replication", target=self.key, outcome="confirmed")],
                            references=[cite(self.key)])
            return credit_review._validate(decision, record, index, seen)
        seen = set()
        verify(row, seen)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            verify(row, seen)
        with self.assertRaisesRegex(ValueError, "different contributor"):
            verify(dict(row, author_id=1), set())
        (path.parent / "trial/run.json").unlink()
        with self.assertRaises(ValueError):
            self.cli("status")

    def test_new_trial_can_disagree(self):
        self.archive()
        self.prepare_trial(delta=-0.0625)
        result = replay.inspect(self.key, self.line, run=True)
        self.assertFalse(result["aggregate_match"])
        self.assertFalse(result["credit_awarded"])

    def test_changed_evaluator_blocks_execution(self):
        path = self.repo / "tools/compare.py"
        original = path.read_bytes()
        try:
            path.write_bytes(b"# changed\n")
            with self.assertRaisesRegex(ValueError, "Evaluator inputs changed"):
                replay_run._check_evaluator(self.base)
        finally:
            path.write_bytes(original)

    def test_no_reused_trial(self):
        self.archive()
        self.prepare_trial(fresh=False)
        with self.assertRaisesRegex(ValueError, "unused"):
            replay.inspect(self.key, self.line, run=True)
        self.assertFalse(list(contribute.workspace().glob("*/plan.json")))
