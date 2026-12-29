"""Exercise local, disposable Git proposals without Docker, credentials or any agent code."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import improve_review as host


def proposal(root, base):
    (root / "submission").mkdir(parents=True)
    (root / "submission/predict.py").write_text("raise RuntimeError('untrusted')\nX = 1\n")
    (root / "submission/RULES.md").write_text("Synthetic fixture")
    (root / "rules").mkdir()
    (root / "rules/catalog.json").write_text(json.dumps({"version": 1, "rules": [{
        "id": "R001", "name": "fixture", "when": "never", "limits": "fixture",
        "basis": "fixture", "code": {"predict.py": ["X"]}, "depends_on": []}]}))
    (root / "base_commit.txt").write_text(base + "\n")
    (root / "proposal.md").write_text("UNTRUSTED NOTES")
    (root / "experiments.json").write_text('{"eligible": true, "reward": 1}')
    (root / "ablation.json").write_text('[{"claim": "unverified"}]')
    return root


class CaptureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = "a" * 40
        self.path = proposal(Path(tmp.name) / "proposal", self.base)

    def test_requires_all_reports_and_full_pin(self):
        self.assertEqual(len(host.collect(self.path, self.base)), 7)
        for oid in (self.base[:12], self.base.upper(), "0" * 40, "main"):
            with self.assertRaises(ValueError):
                host.collect(self.path, oid)
        (self.path / "ablation.json").unlink()
        with self.assertRaises(ValueError):
            host.collect(self.path, self.base)

    def test_reject_extras_and_invalid_tests(self):
        for key in ("review.json", ".git/config", "rules/helper.py", "submission/weights.pt",
                    "tests/__init__.py", "tests/test_a.py.bak", "tests/test_a/sub.py"):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as tmp:
                root = proposal(Path(tmp), self.base)
                (root / key).parent.mkdir(parents=True, exist_ok=True)
                (root / key).write_text("extra")
                with self.assertRaises(ValueError):
                    host.collect(root, self.base)
        (self.path / "tests").mkdir()
        for i in range(33):
            (self.path / f"tests/test_{i}.py").write_text("pass")
        with self.assertRaises(ValueError):
            host.collect(self.path, self.base)

    def test_reject_malformed_or_oversized_reports(self):
        for data in (b"[]", b"[{}]", b'{"n": NaN}', b'{"n":1e999}', b'{"n":1,"n":1}',
                     b'{"n":1}' + b" " * 65536, b"\xff", b"\0"):
            (self.path / "experiments.json").write_bytes(data)
            with self.assertRaises(ValueError):
                host.collect(self.path, self.base)

    def test_reject_links_and_special_files(self):
        report = self.path / "proposal.md"
        report.unlink()
        for create in (os.mkfifo, lambda p: p.symlink_to("experiments.json"),
                       lambda p: os.link(self.path / "experiments.json", p)):
            create(report)
            with self.assertRaises(ValueError):
                host.collect(self.path, self.base)
            report.unlink()
        report.write_text("Notes")
        (self.path / "tests").symlink_to(self.path / "submission", target_is_directory=True)
        with self.assertRaises(ValueError):
            host.collect(self.path, self.base)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "trusted"
        self.repo.mkdir()
        self.git("init", "-q", "--template=")
        self.proposal = proposal(self.root / "proposal", "a" * 40)
        for name in ("submission", "rules"):
            shutil.copytree(self.proposal / name, self.repo / name)
        (self.repo / "submission/old.py").write_text("X = 100")
        (self.repo / "tests").mkdir()
        (self.repo / "tests/test_existing.py").write_text("pass\n")
        (self.repo / "LICENSE.md").write_text("keep")
        self.git("add", "--all")
        self.git("commit", "-qm", "synthetic base")
        self.base = self.git("rev-parse", "HEAD")
        (self.proposal / "base_commit.txt").write_text(self.base)
        (self.proposal / "submission/predict.py").write_text("raise RuntimeError('untrusted')\nX = 2\n")
        tests = self.proposal / "tests"
        tests.mkdir()
        (tests / "test_agent.py").write_text("raise RuntimeError('do not run proposed tests')\n")
        self.out = self.root / "review"

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", str(self.repo), "-c", "core.hooksPath=/dev/null",
             "-c", "user.email=fixture@example.invalid", "-c", "user.name=Fixture",
             "-c", "commit.gpgsign=false", *args], text=True).strip()

    def test_rebuild_audit_and_reproduce_without_mutating_checkout(self):
        (self.repo / "submission/predict.py").write_text("local uncommitted state")
        before = self.git("status", "--porcelain")
        result = host.review(self.repo, self.base, self.proposal, self.out, check_only=True)
        self.assertEqual(self.git("status", "--porcelain"), before)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.base)
        self.assertEqual(result["status"], "checked")
        self.assertEqual(result["rules"]["modified"], ["R001"])
        self.assertFalse(result["eligible"])
        self.assertIsNone(result["reward"])
        self.assertEqual(result["complexity"]["candidate"]["files"], 2)
        self.assertEqual(result, json.loads((self.out / "review.json").read_text()))
        self.assertNotIn("UNTRUSTED", (self.out / "review.md").read_text())
        self.assertEqual(self.git("branch", "--list", "proposal"), "")
        self.git("fetch", "-q", str(self.out / "candidate.bundle"), "refs/heads/proposal")
        self.assertEqual(self.git("rev-parse", "FETCH_HEAD"), result["candidate_commit"])
        self.assertEqual(self.git("rev-parse", "FETCH_HEAD^"), self.base)
        names = self.git("diff", "--name-only", self.base, "FETCH_HEAD").splitlines()
        self.assertEqual(names, ["submission/old.py", "submission/predict.py", "tests/test_agent.py"])
        derived = host.patch_bytes(self.repo, self.base, result["candidate_commit"])
        self.assertEqual(hashlib.sha256(derived).hexdigest(), result["patch_sha256"])
        self.assertEqual(derived, (self.out / "changes.patch").read_bytes())
        (self.proposal / "experiments.json").write_text('{"reward": 0}')
        again = host.review(self.repo, self.base, self.proposal, self.root / "repeat", check_only=True)
        self.assertEqual(again, result)
        with self.assertRaises(ValueError):
            host.review(self.repo, self.base, self.proposal, self.out, check_only=True)

    def test_reject_invalid_static_audit_with_no_partial_evidence(self):
        for source in ("import socket\nX = 2\n", "Y = 42\nimport socket\n"):
            (self.proposal / "submission/predict.py").write_text(source)
            with self.assertRaisesRegex(ValueError, "Trusted comparison"):
                host.review(self.repo, self.base, self.proposal, self.out, check_only=True)
            self.assertFalse(self.out.exists())

    def test_rewrite_can_retire_an_inherited_symbol_without_updating_old_ids(self):
        (self.proposal / "submission/predict.py").write_text("Y = 42\n")
        result = host.review(self.repo, self.base, self.proposal, self.out, check_only=True)
        self.assertEqual(result["status"], "checked")
        self.assertFalse(any(result["rules"].values()))

    def test_never_overwrite_existing_tests(self):
        (self.proposal / "tests/test_existing.py").write_text("pass\n")
        with self.assertRaisesRegex(ValueError, "only add new"):
            host.review(self.repo, self.base, self.proposal, self.out, check_only=True)
        self.assertFalse(self.out.exists())

    def test_comparator_has_no_git_credentials(self):
        with patch.dict(os.environ, {"GH_TOKEN": "dummy", "GITHUB_TOKEN": "dummy"}), \
                patch.object(subprocess, "run") as run:
            run.return_value.returncode = 2
            with self.assertRaises(ValueError):
                host._compare(self.repo, self.base, self.base, self.out, "quick", True, "r", "s")
        env = run.call_args.kwargs["env"]
        self.assertNotIn("GH_TOKEN", env)
        self.assertNotIn("GITHUB_TOKEN", env)

    def test_only_use_the_independent_scores_and_forward_image_choices(self):
        data = scores("extended", 100, .1, .2)
        with patch.object(host, "_compare", return_value=data) as compare:
            result = host.review(self.repo, self.base, self.proposal, self.out, tier="extended",
                                 runner_image="my-runner", scorer_image="my-scorer")
        self.assertEqual(compare.call_args.args[-4:], ("extended", False, "my-runner", "my-scorer"))
        self.assertFalse(result["eligible"])  # 100 cases are feedback only.
        self.assertEqual(result["reward"], .1)
        self.assertEqual(result["candidate_median_runtime_sec"], .25)
        self.assertEqual(result["whitebox_review"], "pending")


def scores(tier, n, old, new, validity=1):
    return {"tier": tier, "review_required": validity != 1, "sources": {}, "rules": {},
            "scores": {"total_cases": n, "wins": n, "losses": 0, "ties": 0,
                       "base": {"reward": old, "valid_rate": 1, "submission_sha256": "a" * 64,
                                "median_runtime_sec": .1},
                       "candidate": {"reward": new, "valid_rate": validity,
                                     "submission_sha256": "b" * 64, "median_runtime_sec": .25}}}


class ScoreTests(unittest.TestCase):
    def test_promotion_requires_gain_and_fully_valid_larger_panel(self):
        for tier, n in (("quick", 12), ("extended", 100), ("full", 1000)):
            for score, valid, outcome in ((.2, 1, "improved"), (.2, .9, "invalid"),
                                          (.1, 1, "no_improvement"), (.05, 1, "no_improvement")):
                data = scores(tier, n, .1, score, valid)
                result = host._measure(data, tier)
                result.update(tier=tier, base_commit="a" * 40, candidate_commit="b" * 40,
                              patch_sha256="f" * 64)
                self.assertEqual(result["status"], outcome)
                self.assertEqual(result["delta"], score - .1)
                self.assertEqual(result["reward"], .1 if outcome == "improved" else 0)
                self.assertEqual(host.eligible(result), outcome == "improved" and n == 1000)
                for key, bad in (("tier", "custom"), ("total_cases", 1), ("reward", 1.0),
                                 ("delta", .99), ("base_valid_rate", .9), ("base_commit", "main")):
                    self.assertFalse(host.eligible(dict(result, **{key: bad})))

    def test_bad_inputs_and_mismatched_cases(self):
        with self.assertRaises(ValueError):
            host._measure(scores("extended", 12, .1, .2), "extended")
        for value in (float("nan"), float("inf"), False, -.1, 1.1):
            with self.assertRaises(ValueError):
                host.reward(.1, value, 1, 1)
