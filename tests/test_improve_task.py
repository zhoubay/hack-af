"""Build a real task offline. Never execute even the fixture predictor or its tests."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import improve_task


class ImprovementTaskTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "community"
        self.repo.mkdir()
        self.task = self.root / "task"
        self.env = self.task / "environment"
        self.git("init", "-q")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.source = self.repo / "submission/predict.py"
        self.source.parent.mkdir()
        self.source.write_text("X = 1\nraise RuntimeError('must never run')\n")
        (self.repo / "submission/RULES.md").write_text("Test fixture")
        (self.repo / "rules").mkdir()
        (self.repo / "rules/README.md").write_text("Rule documentation")
        (self.repo / "rules/catalog.json").write_text(json.dumps({"version": 1, "rules": [{
            "id": "R001", "name": "fixture", "when": "always", "basis": "test",
            "limits": "test", "depends_on": [], "code": {"predict.py": ["X"]}}]}))
        for name in (".env", ".github/workflows/attack.yml", "private/reference.pdb",
                     "tests/test_unsafe.py", "rules/other.md", "benchmark/install_dev.py",
                     "improve/tests/verify.py"):
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("never include this fixture")
        self.base = self.save()
        self.git("update-ref", "refs/remotes/origin/dev", self.base)

    def git(self, *args):
        return subprocess.check_output([
            "git", "-C", str(self.repo), "-c", "user.name=Fixture",
            "-c", "user.email=fixture@example.invalid", "-c", "core.hooksPath=/dev/null",
            "-c", "commit.gpgsign=false", *args], text=True).strip()

    def save(self):
        self.git("add", "-f", ".")
        self.git("commit", "-qm", "Test input")
        return self.git("rev-parse", "HEAD")

    @staticmethod
    def inventory(root):
        return {str(p.relative_to(root)): (hashlib.sha256(p.read_bytes()).hexdigest(),
                                           p.stat().st_mode & 0o777)
                for p in root.rglob("*") if p.is_file()}

    def test_build_from_objects_with_only_public_inputs(self):
        original = self.source.read_bytes()
        self.source.write_text("import socket\n")
        (self.repo / "submission/.env").write_text("local changes must be ignored")
        receipt = improve_task.build(self.repo, self.base, self.task)
        self.assertEqual(receipt, json.loads((self.env / "base.json").read_text()))
        self.assertEqual(receipt["base_commit"], self.base)
        self.assertEqual(receipt["reserved_tests"], ["tests/test_unsafe.py"])
        self.assertEqual(receipt["limit"], 12)
        history = self.env / "history.json"
        self.assertEqual(receipt["history_sha256"], hashlib.sha256(history.read_bytes()).hexdigest())
        self.assertEqual(json.loads(history.read_text())["base_commit"], self.base)
        view = [sys.executable, "-IB", str(self.env / "history.py")]
        self.assertEqual(json.loads(subprocess.check_output(view))["versions"][0]["commit"], self.base)
        filtered = json.loads(subprocess.check_output(view + ["--rule", "R001"]))
        self.assertIsNone(filtered["changes"][0]["change"]["before"])
        self.assertEqual(json.loads(subprocess.check_output(view + ["--experiments"]))["experiments"], [])
        self.assertIn("COPY history.py history.json /opt/af/", (self.env / "Dockerfile").read_text())
        self.assertIn("!history.json", (self.env / ".dockerignore").read_text())
        self.assertIn("!history.py", (self.env / ".dockerignore").read_text())
        self.assertEqual((self.env / "base/submission/predict.py").read_bytes(), original)
        self.assertEqual(set(self.inventory(self.env / "base")), {
            "submission/predict.py", "submission/RULES.md", "rules/catalog.json", "rules/README.md"})
        for path in self.task.rglob("*"):
            self.assertFalse(path.is_symlink())
            self.assertNotIn(path.name, (".git", ".env", ".github", "private", "index.sqlite"))
            if path.is_file():
                self.assertNotIn(b"never include this fixture", path.read_bytes())
        config = tomllib.loads((self.task / "task.toml").read_text())
        self.assertEqual(config["artifacts"], ["/app/proposal"])
        self.assertEqual(config["metadata"]["base_commit"], self.base)
        self.assertIn(self.base, (self.task / "instruction.md").read_text())
        self.assertEqual(config["agent"]["user"], "contestant")
        self.assertEqual(config["verifier"]["environment_mode"], "separate")
        for role in (config, config["verifier"]):
            self.assertEqual(role["environment"]["network_mode"], "no-network")
        for name in ("tests/test.sh", "solution/solve.sh"):
            self.assertEqual((self.task / name).stat().st_mode & 0o777, 0o755)
            subprocess.run(["sh", "-n", str(self.task / name)], check=True)
        second = self.root / "second"
        cli = [sys.executable, "-IB", str(improve_task.ROOT / "tools/improve_task.py"),
               "--repo", str(self.repo), "--base", self.base, "--out", str(second)]
        self.assertEqual(json.loads(subprocess.check_output(cli, cwd=self.root)), receipt)
        self.assertEqual(self.inventory(self.task), self.inventory(second))
        history.write_bytes(history.read_bytes() + b" ")
        changed = subprocess.run(view, capture_output=True, text=True)
        self.assertNotEqual(changed.returncode, 0)
        self.assertIn("History differs", changed.stderr)

    def test_reject_ambiguous_stale_or_moved_branch(self):
        self.source.write_text("X = 2\n")
        new = self.save()
        for main, base in (("main", self.base), ("origin/dev", new), ("main", "HEAD"),
                           ("main", new[:10]), ("refs/tags/main", new), ("refs/tags/dev", new), ("topic", new)):
            with self.subTest(main=main, base=base), self.assertRaises(ValueError):
                improve_task.build(self.repo, base, self.task, main=main)
        with patch.object(improve_task.milestone, "_ref", side_effect=[self.base, new]):
            with self.assertRaisesRegex(ValueError, "moved"):
                improve_task.build(self.repo, self.base, self.task)
        self.assertFalse(self.task.exists())
        self.task.mkdir()
        with self.assertRaisesRegex(ValueError, "new output"):
            improve_task.build(self.repo, new, self.task, main="main")

    def test_reject_unsafe_snapshot_and_damaged_kit(self):
        with patch.object(improve_task, "_source", return_value=b""):
            with self.assertRaisesRegex(ValueError, "checksum"):
                improve_task.build(self.repo, self.base, self.task)
        self.source.write_text("import os\nX = 1\n")
        with self.assertRaisesRegex(ValueError, "Disallowed import"):
            improve_task.build(self.repo, self.save(), self.task, main="main")
        self.source.write_text("X = 3\n")
        (self.repo / "submission/answer.pdb").write_text("forbidden")
        with self.assertRaisesRegex(ValueError, "Unsupported submission"):
            improve_task.build(self.repo, self.save(), self.task, main="main")
        (self.repo / "submission/answer.pdb").unlink()
        (self.repo / "NOTICE.md").symlink_to(".env")
        with self.assertRaisesRegex(ValueError, "regular context"):
            improve_task.build(self.repo, self.save(), self.task, main="main")
        self.assertFalse(self.task.exists())

    def test_handoff_and_separate_verifier_ignore_agent_metrics(self):
        pin = improve_task.build(self.repo, self.base, self.task)
        repo, artifact = self.root / "repo", self.root / "proposal"
        shutil.copytree(self.env / "base", repo)
        (repo / "submission/predict.py").write_text("X = 2\n")
        (repo / "proposal.md").write_text("Fixture change")
        (repo / "experiments.json").write_text('{"claimed_reward":1.0}')
        (repo / "ablation.json").write_text('[{"difference":1}]')
        (repo / "tests").mkdir()
        (repo / "tests/test_idea.py").write_text("raise AssertionError('never run')\n")
        (repo / "ignored.txt").write_text("unrelated agent file")
        artifact.mkdir()
        # Import the generated helpers as the image does. The test substitutes
        # the process boundary, without executing a submitted predict.py.
        with patch.object(sys, "path", [str(self.env), str(self.task / "tests"), *sys.path]), \
                patch.dict(sys.modules):
            import feedback
            import finish
            import verify

            reserved = repo / "tests/test_UNSAFE.py"
            reserved.write_text("do not replace")
            with self.assertRaisesRegex(ValueError, "new test"):
                finish.finish(repo, artifact, pin)
            reserved.unlink()
            selected = finish.finish(repo, artifact, pin)
            self.assertEqual(set(selected), {
                "base_commit.txt", "submission/predict.py", "submission/RULES.md",
                "rules/catalog.json", "tests/test_idea.py", "proposal.md",
                "experiments.json", "ablation.json"})
            self.assertEqual((artifact / "base_commit.txt").read_text().strip(), self.base)
            with self.assertRaisesRegex(ValueError, "empty"):
                finish.finish(repo, artifact, pin)

            cases = [SimpleNamespace(id=str(i)) for i in range(pin["limit"])]
            logs = self.root / "logs"
            with patch.object(verify, "BASE", self.env / "base"), \
                    patch.object(verify, "MANIFEST", self.env / "base.json"), \
                    patch.object(verify.os, "geteuid", return_value=0), \
                    patch.object(feedback, "read_split", return_value=({"version": "test"}, cases)), \
                    patch.object(feedback, "_predict") as predict:
                predict.side_effect = lambda src, *_: {
                    "status": "ok", "score": 0.25 if src.name == "base" else 0.375}
                verify.verify(artifact, logs)
                result = json.loads((logs / "improvement.json").read_text())
                self.assertFalse(result["official"])
                self.assertEqual(result["rule_changes"]["modified"], ["R001"])
                self.assertEqual(result["delta"], 0.125)
                self.assertEqual(float((logs / "reward.txt").read_text()), 0.125)
                self.assertEqual([call.args[-1] for call in predict.call_args_list],
                                 list(range(61000, 61024)))
                (artifact / "base_commit.txt").write_text("0" * 40)
                verify.verify(artifact, logs)
                self.assertEqual(float((logs / "reward.txt").read_text()), 0)
                self.assertEqual(predict.call_count, 24)

    def test_handoff_with_outdated_or_missing_catalog_preserves_full_submission(self):
        pin = improve_task.build(self.repo, self.base, self.task)
        repo = self.root / "repo"
        shutil.copytree(self.env / "base", repo)
        (repo / "submission/predict.py").write_text("from replacement import solve\n")
        (repo / "submission/replacement.py").write_text("def solve(): pass\n")
        for name in ("proposal.md", "experiments.json", "ablation.json"):
            (repo / name).write_text('{"fixture":true}')
        cases = [SimpleNamespace(id="fixture")]
        with patch.object(sys, "path", [str(self.env), *sys.path]), patch.dict(sys.modules):
            import feedback
            import finish

            for status in ("stale", "absent"):
                artifact = self.root / status
                artifact.mkdir()
                if status == "absent":
                    (repo / "rules/catalog.json").unlink()
                files = finish.finish(repo, artifact, pin)
                self.assertEqual("rules/catalog.json" in files, status == "stale")
                self.assertIn("submission/replacement.py", files)
                with patch.object(feedback, "read_split", return_value=({"version": "test"}, cases)), \
                        patch.object(feedback, "_predict", return_value={"status": "ok", "score": .25}):
                    report = feedback.compare(pin, self.env / "base", artifact, None, 1, verifier=False)
                    self.assertFalse(any(report["rule_changes"].values()))
                    self.assertEqual(report["delta"], 0)

            (repo / "submission/RULES.md").unlink()
            empty = self.root / "empty"
            empty.mkdir()
            with self.assertRaisesRegex(ValueError, "RULES.md"):
                finish.finish(repo, empty, pin)

        self.source.write_text("def replacement(): pass\n")
        stale = improve_task.build(self.repo, self.save(), self.root / "stale-task", main="main")
        self.assertEqual(stale["catalog_sha256"], pin["catalog_sha256"])
        (self.repo / "rules/catalog.json").unlink()
        plain = improve_task.build(self.repo, self.save(), self.root / "plain-task", main="main")
        self.assertIsNone(plain["catalog_sha256"])
