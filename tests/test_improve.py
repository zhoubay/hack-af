"""CLI smoke tests using local Git and intercepted external calls."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import improve


class FlowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.git("init", "--quiet", "--template=")
        self.git("symbolic-ref", "HEAD", "refs/heads/dev")
        shutil.copytree(improve.ROOT / "submission", self.repo / "submission")
        self.git("add", "submission")
        self.git("commit", "-qm", "test")
        self.base = self.git("rev-parse", "HEAD")
        self.out = self.tmp / "out"

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", str(self.repo), "-c", "core.hooksPath=/dev/null",
             "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
             "-c", "commit.gpgsign=false", *args], text=True).strip()

    def args(self, *args):
        return improve.options().parse_args([
            "improve", "--repo", str(self.repo), "--branch", "dev", "--out", str(self.out), *args])

    def call(self, *args):
        with redirect_stdout(io.StringIO()):
            return improve.run(self.args(*args))

    def test_pin_and_budget_and_incompatible_flags(self):
        self.assertEqual(improve.seconds("2h"), 7200)
        self.assertEqual(improve.seconds("30m"), 1800)
        for flags in ([], ["--agent", "oracle", "--check-only"],
                      ["--auto-pr", "--agent", "oracle", "--tier", "quick"],
                      ["--auto-pr", "--agent", "oracle", "--tier", "extended"],
                      ["--auto-pr", "--agent", "oracle", "--rounds", "2"],
                      ["--proposal", "x", "--check-only", "--auto-pr"],
                      ["--auto-pr", "--agent", "oracle", "--runner-image", "custom"],
                      ["--base", "a" * 40, "--prepare-only"]):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                self.call(*flags)
        self.assertFalse(self.out.exists())
        self.assertEqual(improve.pin(self.repo, "dev", False, self.base), self.base)

    def test_default_branch_and_fetch_ignore_other_refs(self):
        args = improve.options().parse_args(["improve", "--prepare-only"])
        self.assertEqual(args.branch, "origin/dev")
        self.git("branch", "main", self.base)
        self.git("commit", "--allow-empty", "-qm", "updated dev")
        tip = self.git("rev-parse", "HEAD")
        self.git("remote", "add", "origin", str(self.repo))
        self.git("update-ref", "refs/tags/origin/dev", self.base)
        self.git("update-ref", "refs/tags/refs/remotes/origin/dev", self.base)
        self.assertEqual(improve.pin(self.repo, args.branch, False, tip), tip)
        self.assertEqual(improve.pin(self.repo, args.branch, True, tip), tip)
        self.assertEqual(improve.pin(self.repo, "main", True, self.base), self.base)
        self.assertEqual(self.args("--main", "upstream/dev").branch, "upstream/dev")
        self.assertEqual(self.call("--main", "main", "--prepare-only")["start"], self.base)

    def test_main_cannot_be_published_even_at_same_sha(self):
        self.git("branch", "main", self.base)
        self.git("update-ref", "refs/remotes/origin/main", self.base)
        with patch.object(improve.improve_publish, "GitHub") as auth, \
                patch.object(improve, "pin") as pin, patch.object(improve, "launch") as launch:
            for option in ("--branch", "--main"):
                for branch in ("main", "origin/main", "topic", "refs/tags/dev", "bad..remote/dev"):
                    with self.subTest(option=option, branch=branch), self.assertRaisesRegex(ValueError, "dev"):
                        self.call(option, branch, "--agent", "oracle", "--auto-pr")
            auth.assert_not_called()
            pin.assert_not_called()
            launch.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_prepare_and_read_only_replay(self):
        data = self.call("--prepare-only")
        self.assertEqual(data["rounds"][0]["status"], "prepared")
        self.assertEqual(data["tier"], "full")
        pin = json.loads((self.out / "hack-af-improve/environment/base.json").read_text())
        self.assertEqual((pin["tier"], pin["limit"]), ("full", 1000))
        self.assertTrue((self.out / "hack-af-improve/task.toml").exists())
        self.assertFalse((self.out / "jobs").exists())
        with self.assertRaises(ValueError):
            self.call("--prepare-only")

    def test_selected_task_and_tier_reach_the_offline_agent(self):
        for task, explore in (("T001", True), ("T002", False)):
            self.out = self.tmp / task
            data = self.call("--prepare-only", "--research-task", task, "--tier", "extended")
            self.assertEqual(data["tier"], "extended")
            instructions = (self.out / "hack-af-improve/instruction.md").read_text()
            self.assertIn("`extended` panel of 100 public cases", instructions)
            self.assertEqual("## Explore predictor decisions" in instructions, explore)
            self.assertEqual("## Research prompt" in instructions, explore)

    def test_selected_task_uses_pinned_branch_and_only_reviewed_prompt(self):
        self.call("--prepare-only", "--research-task", "T003")
        assignment = (self.out / "hack-af-improve/instruction.md").read_text()
        self.assertIn("T003", assignment)
        self.assertIn(self.base, assignment)
        self.assertNotIn("Edit `submission/", assignment)
        self.assertNotIn("## Explore predictor decisions", assignment)
        self.assertEqual(json.loads((self.out / "run.json").read_bytes())["rounds"][0]["research_task"], "T003")
        with self.assertRaisesRegex(ValueError, "Unknown task"):
            self.call("--prepare-only", "--research-task", "custom")
        with self.assertRaisesRegex(ValueError, "when starting"):
            self.call("--proposal", "path", "--research-task", "T001")

    def test_credentials_never_written_or_forwarded(self):
        self.out.mkdir()
        args = self.args("--dry-run", "--model", "openai/example", "--budget", "2h")
        with patch.dict(os.environ, GH_TOKEN="secret", GITHUB_TOKEN="secret", SSH_AUTH_SOCK="secret",
                        OPENAI_API_KEY="provider"), patch.object(subprocess, "run") as run:
            improve.launch(args, self.out, self.out / "task", self.base)
        self.assertIn("--dry-run", run.call_args.args[0])
        self.assertNotIn("secret", run.call_args.kwargs["env"].values())
        content = (self.out / "job.yaml").read_text()
        self.assertNotIn("secret", content)
        self.assertNotIn("provider", content)
        self.assertEqual(json.loads(content)["agents"][0]["override_timeout_sec"], 7200)

    def test_failed_trials_do_not_become_reviews(self):
        trial = self.tmp / "jobs/run/trial"
        (trial / "verifier").mkdir(parents=True)
        (trial / "artifacts/app/proposal").mkdir(parents=True)
        check = {"base_commit": self.base, "reward": 0, "official": False, "total_cases": 1000}
        improve.save(trial / "verifier/improvement.json", check)
        result = {"verifier_environment_mode": "separate", "reward_valid": True,
                  "exception_info": None, "finished_at": "time", "verifier_result": {"rewards": {"reward": 0}}}
        for bad in ({"exception_info": "failed"}, {"reward_valid": False},
                    {"verifier_environment_mode": "shared"}, {"finished_at": None}):
            (trial / "result.json").write_text(json.dumps({**result, **bad}))
            with self.assertRaises(ValueError):
                improve.completed(self.tmp / "jobs", self.base)
        (trial / "result.json").write_text(json.dumps(result))
        self.assertEqual(improve.completed(self.tmp / "jobs", self.base)[1], check)
        with self.assertRaises(ValueError):
            improve.completed(self.tmp / "jobs", "a" * 40)
        for n in (12, 100, 999, 1000.0):
            (trial / "verifier/improvement.json").write_text(json.dumps(dict(check, total_cases=n)))
            with self.assertRaisesRegex(ValueError, "mismatched"):
                improve.completed(self.tmp / "jobs", self.base)
            if n in (12, 100):
                self.assertEqual(improve.read_trial(trial, self.base)[1]["total_cases"], n)
            else:
                with self.assertRaisesRegex(ValueError, "mismatched"):
                    improve.read_trial(trial, self.base)

    def test_handoff_advances_only_after_positive_host_result(self):
        seen = []
        host_review = improve.improve_review.review

        def agent(args, work, task, base):
            seen.append(base)
            src = task / ("environment/base" if len(seen) == 1 else "environment/research/seed")
            prop = work / "proposal"
            prop.mkdir()
            shutil.copytree(src / "submission", prop / "submission")
            self.assertFalse((src / "rules/catalog.json").exists())
            with (prop / "submission/RULES.md").open("a") as notes:
                notes.write(f"\nFixture {len(seen)}\n")
            for name in ("proposal.md", "experiments.json", "ablation.json"):
                (prop / name).write_text('{"fixture":true}')
            (prop / "base_commit.txt").write_text(base)
            check = {"reward": 0.01}
            agent.result = check
            return prop, check

        def simulate_score(repo, base, prop, evidence, **kwargs):
            result = host_review(repo, base, prop, evidence, check_only=True, lineage=kwargs.get("lineage"))
            agent.result.update(result["sources"])
            # Only the host score is simulated. Rebuild and validate real local Git objects.
            if len(seen) == 1:
                result.update(status="improved", delta=0.01)
            else:
                result.update(status="no_improvement", delta=0)
            return result

        with patch.object(improve, "launch", agent), \
                patch.object(improve.improve_review, "review", simulate_score), \
                patch.object(improve.improve_publish, "publish") as submit:
            report = self.call("--agent", "oracle", "--rounds", "3")
        submit.assert_not_called()
        candidate = report["rounds"][0]["candidate_commit"]
        self.assertNotEqual(candidate, self.base)
        self.assertEqual(seen, [self.base] * 3)
        # A later candidate can be recovered from the original repository
        # after the local relay checkout has gone away.
        for index, row in enumerate(report["rounds"][1:], start=2):
            self.assertEqual(row["start_commit"], candidate)
            folder = self.out / f"round-{index:02d}" / "review"
            # Background maintenance may still write .git/ after the final
            # fetch, racing TemporaryDirectory cleanup on fast CI runners.
            self.git("fetch", "--no-auto-gc", "--no-tags", str(folder / "candidate.bundle"),
                     "refs/heads/proposal")
            self.assertEqual(self.git("rev-parse", "FETCH_HEAD^"), self.base)
            self.assertIn("Fixture 1", self.git("show", "FETCH_HEAD:submission/RULES.md"))
        self.assertEqual(self.git("rev-parse", "dev"), self.base)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertIn("no_improvement", (self.out / "round-03/hack-af-improve/instruction.md").read_text())

    def test_missing_credential_stops_before_fetch_or_paid_work(self):
        with patch.dict(os.environ, {"GH_TOKEN": "", "GITHUB_TOKEN": ""}), \
                patch.object(improve, "pin") as pin, patch.object(improve, "launch") as launch:
            with self.assertRaisesRegex(improve.improve_publish.PublishError, "GH_TOKEN"):
                self.call("--auto-pr", "--model", "provider/model")
        pin.assert_not_called()
        launch.assert_not_called()
        self.assertFalse(self.out.exists())

    @patch.object(improve.improve_publish, "GitHub")
    def test_missing_round_stops_before_paid_work(self, client):
        with patch.object(improve, "launch") as launch, self.assertRaisesRegex(ValueError, "No round"):
            self.call("--auto-pr", "--model", "provider/model")
        launch.assert_not_called()
        self.assertFalse(self.out.exists())

    @patch.object(improve.improve_publish, "GitHub")
    def test_interrupted_submission_retains_the_host_review(self, client):
        self.enterContext(patch.object(improve.rounds, "current"))
        result = {"status": "improved", "candidate_commit": "c" * 40, "eligible": True,
                  "delta": .002, "patch_sha256": "b" * 64}
        with patch.object(improve.improve_review, "review", return_value=result), \
                patch.object(improve.improve_publish, "publish",
                             side_effect=improve.improve_publish.PublishError("interrupted")):
            with self.assertRaisesRegex(improve.improve_publish.PublishError, "interrupted"):
                self.call("--proposal", "prior", "--auto-pr")
        row = json.loads((self.out / "round.json").read_text())
        self.assertEqual(row, json.loads((self.out / "run.json").read_text())["rounds"][0])
        self.assertEqual(row["candidate_commit"], result["candidate_commit"])
        self.assertEqual(row["publication"], "unconfirmed")
        self.assertNotIn("pull_request", row)

    @patch.object(improve.improve_publish, "GitHub")
    def test_publication_uses_only_new_host_results(self, client):
        self.enterContext(patch.object(improve.rounds, "current"))
        result = {"status": "no_improvement", "candidate_commit": "a" * 40,
                  "eligible": False, "delta": 0, "patch_sha256": "a" * 64}
        with patch.object(improve.improve_review, "review", return_value=result) as review, \
                patch.object(improve.improve_publish, "publish") as submit:
            report = self.call("--proposal", "previous", "--auto-pr")
            self.assertEqual(report["rounds"][0]["publication"], "not_eligible")
            self.assertEqual(review.call_args.kwargs["tier"], "full")
            submit.assert_not_called()
            self.out = self.tmp / "second"
            result.update(eligible=True, status="improved", delta=0.02)
            submit.return_value = {"created": True}
            self.call("--proposal", "previous", "--auto-pr")
            self.assertEqual(review.call_count, 2)
            row = json.loads((self.out / "round.json").read_text())
            self.assertEqual(row["publication"], "created")
            self.assertEqual(row, json.loads((self.out / "run.json").read_text())["rounds"][0])
            self.assertIs(submit.call_args.kwargs["client"], client.return_value)
            self.assertIs(submit.call_args.args[1], result)
            self.assertEqual(submit.call_args.kwargs["bundle"], self.out / "review/candidate.bundle")
