"""Exercise the import command with real local Git objects and no network or model."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import hub_trial, improve, improve_publish, improve_review, trial_links


TRIAL = "74747474-7474-4747-8474-747474747474"
JOB = "65656565-6565-4565-8565-656565656565"


class ImportFlowTests(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.work = Path(t.name).resolve()
        self.repo = self.work / "repo"
        self.repo.mkdir()
        shutil.copytree(improve.ROOT / "submission", self.repo / "submission")
        self.git("init", "-q", "--template=")
        self.git("symbolic-ref", "HEAD", "refs/heads/dev")
        self.git("add", "submission")
        self.git("commit", "-qm", "fixture")
        self.base = self.git("rev-parse", "HEAD")
        self.identity = dict(task=trial_links.TASK, source="hosted", task_revision=3,
                             task_digest="a"*64, base_commit=self.base, trial_id=TRIAL, job_id=JOB)
        self.out = self.work / "out"
        self.trial = self.work / "input"
        self.fixture(self.trial)
        self.args = ["import-trial", "--repo", str(self.repo), "--out", str(self.out), "--branch", "dev"]

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), "-c", "core.hooksPath=/dev/null",
            "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
            "-c", "commit.gpgsign=false", *args], text=True).strip()

    def fixture(self, folder):
        prop = folder / "artifacts/app/proposal"
        prop.mkdir(parents=True)
        shutil.copytree(self.repo / "submission", prop / "submission")
        for doc in ("ablation.json", "experiments.json", "proposal.md"):
            (prop / doc).write_text('{"note": "should stay private"}')
        (prop / "base_commit.txt").write_text(self.base)
        review = improve_review.review(self.repo, self.base, prop, self.work / "fixture", check_only=True)
        (folder / "verifier").mkdir()
        improve.save(folder / "verifier/improvement.json", {
            "reward": 0.0, "total_cases": 12, "official": False, "base_commit": self.base, **review["sources"]})
        improve.save(folder / "result.json", dict(task_name=trial_links.TASK, id=TRIAL,
            config={"job_id":JOB}, exception_info=None, finished_at="2026-01-01",
            reward_valid=True, verifier_environment_mode="separate", verifier_result={"rewards":{"reward":0}}))
        improve.save(folder / "lock.json", {"task": {"name": "hack-af-improve", "type":"local",
                                                   "digest":"sha256:" + "b"*64}})

    def retrieve(self, trial, base, dest):
        self.assertEqual((trial,base), (TRIAL,self.base))
        shutil.copytree(self.trial, dest)
        return self.identity

    def run_cli(self, *flags):
        with redirect_stdout(io.StringIO()):
            return improve.run(improve.options().parse_args([*self.args, *flags]))["rounds"][0]

    def test_real_review_carries_verified_identity_and_no_approval(self):
        with patch.object(hub_trial, "import_trial", self.retrieve), patch.object(improve, "launch") as launch:
            row = self.run_cli("--trial-id", TRIAL, "--check-only")
        launch.assert_not_called()
        self.assertEqual(row["status"], "checked")
        self.assertFalse(row["eligible"])
        self.assertEqual(row["harbor"], self.identity)
        self.assertEqual(json.loads((self.out / "review/review.json").read_text())["harbor"], self.identity)
        markdown = (self.out / "review/review.md").read_text()
        self.assertIn("https://hub.harborframework.com/jobs/" + JOB, markdown)
        self.assertIn(TRIAL, markdown)
        self.assertNotIn("should stay private", markdown)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_local_claims_never_generate_hub_links(self):
        row = self.run_cli("--local-dir", str(self.trial), "--check-only")
        self.assertEqual(row["harbor"]["source"], "local")
        self.assertIsNone(row["harbor"]["task_revision"])
        self.assertNotIn("https://hub", (self.out / "review/review.md").read_text())

    def test_old_trial_can_be_rechecked_only_on_its_original_dev_for_archival(self):
        self.git("commit", "--allow-empty", "-qm", "another experiment landed")
        tip = self.git("rev-parse", "HEAD")
        flags = ("--trial-id", TRIAL, "--archive-base")
        with patch.object(hub_trial, "import_trial", side_effect=self.retrieve) as retrieve, \
                patch.object(improve_publish, "publish") as publish:
            with self.assertRaisesRegex(ValueError, "development history"):
                self.run_cli(*flags, "e" * 40, "--check-only")
            with self.assertRaisesRegex(ValueError, "cannot publish"):
                self.run_cli(*flags, self.base, "--auto-pr")
            retrieve.assert_not_called()
            row = self.run_cli(*flags, self.base, "--check-only")
            retrieve.assert_called_once()
            publish.assert_not_called()
        self.assertTrue(json.loads((self.out / "review/review.json").read_text())["archive_only"])
        self.assertEqual((row["base_commit"], row["eligible"]), (self.base, False))
        self.assertEqual(self.git("rev-parse", "HEAD"), tip)

    def test_reject_untrusted_local_metadata_and_regrades(self):
        for name in ("result.json", "lock.json", "verifier/improvement.json"):
            path = self.trial / name
            original = path.read_bytes()
            path.unlink()
            path.symlink_to(self.trial / "artifacts/app/proposal/experiments.json")
            with self.assertRaises(ValueError):
                trial_links.metadata(self.trial, name)
            path.unlink()
            os.mkfifo(path)
            with self.assertRaises(ValueError):
                trial_links.metadata(self.trial, name)
            path.unlink()
            path.write_bytes(original)
        result = trial_links.metadata(self.trial, "result.json")
        result["config"]["source_trial"] = "other"
        with self.assertRaisesRegex(ValueError, "original"):
            trial_links.local(self.trial, self.base, result)
        with (self.trial / "result.json").open("wb") as stream:
            stream.truncate((4 << 20) + 1)
        with self.assertRaisesRegex(ValueError, "oversized"):
            trial_links.metadata(self.trial, "result.json")
        folder = self.trial / "verifier"
        folder.rename(self.trial / "separate")
        folder.symlink_to(self.trial / "separate")
        with self.assertRaises(ValueError):
            trial_links.metadata(self.trial, "verifier/improvement.json")

    def test_older_local_trial_explains_how_to_refresh_the_baseline(self):
        with self.assertRaisesRegex(ValueError, "Rerun the experiment"):
            improve.read_trial(self.trial, "b" * 40)

    def test_stale_or_different_trial_stops_before_review(self):
        with patch.object(hub_trial, "import_trial", side_effect=self.retrieve) as retrieve, \
                patch.object(improve_review, "review") as review:
            with self.assertRaisesRegex(ValueError, "baseline"):
                self.run_cli("--trial-id", TRIAL, "--base", "c"*40)
            with self.assertRaisesRegex(ValueError, "dev"):
                self.run_cli("--trial-id", TRIAL, "--branch", "main")
            retrieve.assert_not_called()
            self.identity["trial_id"] = JOB
            with self.assertRaisesRegex(ValueError, "identity"):
                self.run_cli("--trial-id", TRIAL, "--check-only")
            review.assert_not_called()

    def test_audit_requires_unchanged_source_and_retains_assignment(self):
        proposal = self.trial / "artifacts/app/proposal"
        review = improve_review.review(self.repo, self.base, proposal, self.out,
                                       check_only=True, research_task="T003")
        self.assertEqual(review["research_task"], "T003")
        self.assertIn("T003", (self.out / "review.md").read_text())
        doc = proposal / "submission/RULES.md"
        doc.write_text(doc.read_text() + "\nEdited during audit.\n")
        with patch.object(improve_review, "_compare") as compare:
            with self.assertRaisesRegex(ValueError, "unchanged proposal"):
                improve_review.review(self.repo, self.base, proposal, self.work / "audit",
                                      research_task="T003")
            compare.assert_not_called()

    def test_changed_prediction_source_cannot_be_approved(self):
        path = self.trial / "artifacts/app/proposal/submission/RULES.md"
        path.write_text(path.read_text() + "\nChanged proposal.\n")
        with patch.object(hub_trial, "import_trial", self.retrieve):
            with self.assertRaisesRegex(ValueError, "submission changed"):
                self.run_cli("--trial-id", TRIAL, "--check-only")
        self.assertFalse((self.out / "review/review.json").exists())

    def test_auto_pr_requires_new_independent_review(self):
        self.enterContext(patch.object(improve.rounds, "current"))
        with patch.object(hub_trial, "import_trial", self.retrieve), \
                patch.object(improve_publish, "GitHub"), patch.object(improve_publish, "publish") as publish, \
                patch.object(improve_review, "review") as review:
            for flags in (["--tier", "quick"], ["--tier", "extended"], ["--check-only"],
                          ["--archive-base", self.base], ["--runner-image", "unsafe"]):
                with self.assertRaises(ValueError):
                    self.run_cli("--trial-id", TRIAL, "--auto-pr", *flags)
            review.assert_not_called()
            evidence = {"status":"no_improvement", "eligible":False, "delta":0,
                        "candidate_commit":"e"*40, "patch_sha256":"f"*64}
            review.return_value = evidence
            row = self.run_cli("--trial-id", TRIAL, "--auto-pr")
            self.assertEqual(row["publication"], "not_eligible")
            self.assertEqual(review.call_args.kwargs["tier"], "full")
            self.assertEqual(review.call_args.kwargs["harbor"], self.identity)
            publish.assert_not_called()
            self.args[self.args.index(str(self.out))] = str(self.work / "again")
            review.return_value = dict(evidence, status="improved", eligible=True, delta=.001, harbor=self.identity)
            publish.return_value = {"created": True, "number": 8}
            row = self.run_cli("--trial-id", TRIAL, "--tier", "full", "--auto-pr")
            self.assertEqual(review.call_count, 2)
            self.assertEqual(row["pull_request"]["number"], 8)
            self.assertEqual(publish.call_args.args[1]["harbor"], self.identity)
