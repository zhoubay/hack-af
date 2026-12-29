"""Offline quick-task checks. Submitted Python remains inert, even in the verifier test."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
import unittest
from unittest.mock import patch

from tools import cloud_task


class CloudTaskTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        self.repo.mkdir()
        self.out = self.repo.parent / "task"
        self.git("init", "-q", "--template=")
        self.base = self.commit(None, {
            "submission/predict.py": b"raise RuntimeError('never execute baseline')\n",
            "submission/RULES.md": b"Fixture",
            "submission/old.py": b"X = 1\n",
            "tests/test_old.py": b"unused",
            "tools/cloud_task.py": b"never load tooling from this repo",
        })
        self.git("update-ref", "refs/remotes/origin/dev", self.base)

    def git(self, *args, data=b""):
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="")
        return subprocess.check_output([
            "git", "-C", str(self.repo), "-c", "core.hooksPath=.git/no-hooks",
            "-c", "user.name=Example", "-c", "user.email=test@example.invalid",
            "-c", "commit.gpgsign=false", *args], input=data, env=env).decode().strip()

    def commit(self, base, files):
        self.git("read-tree", base or "--empty")
        for path, content in files.items():
            if content is None:
                self.git("update-index", "--force-remove", "--", path)
                continue
            mode, raw = content if isinstance(content, tuple) else ("100644", content)
            oid = self.git("hash-object", "-w", "--stdin", data=raw)
            self.git("update-index", "--add", "--cacheinfo", mode, oid, path)
        return self.git("commit-tree", self.git("write-tree"), "-m", "example",
                        *(["-p", base] if base else []))

    def test_plan_scope_and_ancestry(self):
        changes = {"submission/predict.py": b"X = 1\n"}
        first = self.commit(self.base, changes)
        second = self.commit(first, {"tests/test_new.py": b"never read this"})
        self.assertEqual(set(cloud_task.validate(self.repo, self.base, second)),
                         {"predict.py", "old.py", "RULES.md"})
        unrelated = self.commit(None, changes)
        for base, candidate in ((self.base, self.base), (self.base, first[:8]), ("HEAD", first),
                                (self.base, unrelated), (self.base, self.git("write-tree"))):
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                cloud_task.validate(self.repo, base, candidate)
        invalid = [
            {"tools/cloud_task.py": b"changed"},
            {".github/workflows/compare.yml": b"changed"},
            {"tests/test_old.py": b"changed"},
            {"tests/test_OLD.py": b"shadow"},
            {"tests/test_new.py": ("120000", b"../submission/predict.py")},
            {"rules/catalog.json": ("120000", b"outside")},
            {"rules/catalog.json": b"a" * ((256 << 10) + 1)},
            {"submission/link.py": ("120000", b"../tools/cloud_task.py")},
            {"submission/old.PY": b"bad extension"},
            {"submission/OLD.py": b"case collision"},
            {"submission/.hidden.py": b"hidden"},
            {"submission/large.json": b"a" * (1 << 20)},
            {"submission/" + "a/" * 8 + "a.py": b"too deep"},
            {"submission/RULES.md": None},
        ]
        if sys.platform != "win32":  # Git for Windows rejects these before creating the fixture.
            invalid.extend([{"submission/AUX.py": b"reserved on Windows"},
                            {"submission/odd\nname.py": b"bad"}])
        for bad in invalid:
            with self.subTest(paths=list(bad)), self.assertRaises(ValueError):
                cloud_task.validate(self.repo, self.base, self.commit(first, bad))

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux submission audit")
    def test_offline_package_and_separate_verifier(self):
        from tools import experiment_archive, improve_task
        import install_dev

        files = {"submission/predict.py": b"raise RuntimeError('never execute candidate')\n",
                 "submission/old.py": None, "submission/nested/a.json": b"{}",
                 "tests/test_new.py": b"test kept outside",
                 "rules/catalog.json": b"catalog kept outside"}
        candidate = self.commit(self.base, files)
        # The checkout and index may disagree with both pinned commits.
        self.commit(self.base, {"submission/predict.py": b"import os\n"})
        (self.repo / "submission").mkdir()
        (self.repo / "submission/predict.py").write_bytes(b"must not enter task")
        receipt = cloud_task.build(self.repo, self.base, candidate, self.out)
        self.assertEqual(receipt["base_commit"], self.base)
        self.assertEqual(receipt["candidate_commit"], candidate)
        env = self.out / "environment"
        pin = json.loads((env / "base.json").read_text())
        self.assertEqual(pin["submission_sha256"], receipt["base_submission_sha256"])
        self.assertNotEqual(pin["submission_sha256"], receipt["submission_sha256"])
        self.assertTrue((env / "base/submission/old.py").is_file())
        self.assertEqual((self.out / "tests/verify.py").read_bytes(),
                         (improve_task.ROOT / "improve/tests/verify.py").read_bytes())
        expected = {"submission/RULES.md": b"Fixture", "submission/predict.py": files["submission/predict.py"],
                    "submission/nested/a.json": b"{}"}
        self.assertEqual(receipt["submission_sha256"], experiment_archive.submission_digest(expected))
        proposal = self.out / "solution/proposal"
        self.assertEqual({p.relative_to(proposal).as_posix(): p.read_bytes()
                          for p in (proposal / "submission").rglob("*") if p.is_file()}, expected)
        self.assertEqual({p.name for p in proposal.iterdir()}, {
            "submission", "base_commit.txt", "proposal.md", "experiments.json", "ablation.json"})
        script = self.out / "solution/solve.sh"
        subprocess.run(["sh", "-n", str(script)], check=True)
        self.assertEqual(script.stat().st_mode & 0o777, 0o755)
        config = tomllib.loads((self.out / "task.toml").read_text())
        self.assertEqual(config["task"]["name"], "zhoubay/hack-af-quick")
        self.assertEqual(config["metadata"], dict(base_commit=self.base, candidate_commit=candidate,
                                                   candidate_submission_sha256=receipt["submission_sha256"]))
        self.assertEqual(config["agent"], {"user": "contestant", "timeout_sec": 120})
        self.assertEqual(config["verifier"]["environment_mode"], "separate")
        self.assertEqual(config["verifier"]["timeout_sec"], 600)
        for role in (config, config["verifier"]):
            self.assertEqual(role["environment"]["network_mode"], "no-network")
            self.assertEqual(role["environment"]["build_timeout_sec"], 600)
        # Real AFDB archive, verifier, pin checks and report. No predictor subprocess.
        data = self.out.parent / "data"
        install_dev.install(env / "dev.tar.gz", data)
        logs = self.out.parent / "logs"
        with patch.object(sys, "path", [str(env), str(self.out / "tests"), *sys.path]), \
                patch.dict(sys.modules):
            import feedback
            import verify
            with patch.object(verify, "BASE", env / "base"), patch.object(verify, "DATA", data), \
                    patch.object(verify, "MANIFEST", env / "base.json"), \
                    patch.object(verify.os, "geteuid", return_value=0), \
                    patch.object(feedback, "_predict", return_value={"status": "ok", "score": 0.25}) as pred:
                verify.verify(proposal, logs)
                self.assertEqual(pred.call_count, 24)
        report = json.loads((logs / "improvement.json").read_text())
        self.assertEqual(report["base"]["submission_sha256"], receipt["base_submission_sha256"])
        self.assertEqual(report["candidate"]["submission_sha256"], receipt["submission_sha256"])
        self.assertEqual(report["total_cases"], 12)
        self.assertEqual(report["seed"], 42)
        self.assertEqual(report["base"]["cases"], report["candidate"]["cases"])
        self.assertEqual(report["reward"], 0)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux submission audit")
    def test_reject_invalid_input_without_echoing_or_publishing(self):
        for source in (b"import private_marker\n", b"private_marker = b'\0'\n",
                       b"# password = private_marker\n"):
            candidate = self.commit(self.base, {"submission/predict.py": source})
            output = StringIO()
            with redirect_stderr(output), redirect_stdout(output), self.assertRaises(ValueError) as caught:
                cloud_task.build(self.repo, self.base, candidate, self.out)
            self.assertNotIn("private_marker", str(caught.exception) + output.getvalue())
            self.assertFalse(self.out.exists())
        self.git("update-ref", "refs/remotes/origin/dev", candidate)
        with self.assertRaisesRegex(ValueError, "origin/dev"):
            cloud_task.build(self.repo, self.base, candidate, self.out)
        self.assertFalse(self.out.exists())
