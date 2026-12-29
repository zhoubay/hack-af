"""Offline tests for the Windows cold start, with no Docker or live accounts."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from tools import attempts, doctor, quota_codex
from tools.quota import QuotaError


ROOT = Path(__file__).resolve().parents[1]


class PortableChecks(unittest.TestCase):
    def test_kit_integrity_and_relative_paths(self):
        import hashlib
        with TemporaryDirectory() as scratch, patch.object(doctor, "ROOT", Path(scratch).resolve()):
            folder = doctor.ROOT / "benchmark"
            folder.mkdir()
            sample = folder / "index"
            sample.write_bytes(b"correct")
            digest = hashlib.sha256(sample.read_bytes()).hexdigest()
            manifest = doctor.ROOT / "benchmark.sha256"
            manifest.write_text(digest + "  benchmark/index\n", encoding="ascii")
            self.assertTrue(doctor._windows_kit())
            sample.write_bytes(b"changed")
            self.assertFalse(doctor._windows_kit())
            for row in ("", "malformed", digest + "  benchmark/../private"):
                manifest.write_text(row, encoding="ascii")
                self.assertFalse(doctor._windows_kit())

    def test_launcher_rejects_unknown_commands(self):
        result = subprocess.run([sys.executable, "-IB", ROOT / "bin/hack-af.py", "../tools/improve"],
                                capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"Unsupported Windows command", result.stderr)

    def test_launcher_exposes_commit_archive_without_starting_harbor(self):
        for command in ("list", "fetch", "publish", "import"):
            p = subprocess.run([sys.executable, "-IB", ROOT / "bin/hack-af.py",
                                "experiments", command, "--help"], capture_output=True, timeout=20)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn(("hack-af experiments " + command).encode(), p.stdout)


@unittest.skipUnless(sys.platform == "win32", "native Windows CLI")
class WindowsTests(unittest.TestCase):
    def cli(self, *args, code=0):
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
        env["PYTHON"] = sys.executable
        with TemporaryDirectory(prefix="审查 test ") as cwd:
            p = subprocess.run([str(ROOT / "bin/hack-af.cmd"), *args], cwd=cwd, env=env,
                               capture_output=True, timeout=20, encoding="utf-8")
        self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(p.returncode, code, p.stderr + p.stdout)
        return json.loads(p.stdout)

    def test_cold_start_and_explicit_choices(self):
        first = self.cli("brief")["suggested_review"]
        plan = self.cli("contribute", "plan", "--level", "auto", "--budget", "10m")
        self.assertEqual((plan["status"], plan["task"], plan["level"]), ("static_review", first, 1))
        plan = self.cli("contribute", "plan", "--level", "auto", "--budget", "30m", "--no-fetch")
        self.assertEqual((plan["status"], plan["sponsor_issue"], plan["level"]), ("cloud_quick", 32, 2))
        self.assertIsNone(plan["sponsor_quota"])
        self.assertFalse(plan["auto_pr"])
        self.assertEqual(self.cli("contribute", "plan", "--level", "1", "--task", "T003")["task"], "T003")
        for args in (("start",), ("plan", "--level", "2"), ("plan", "--level", "auto", "--auto-pr")):
            result = self.cli("contribute", *args, code=1)
            self.assertEqual(result["status"], "blocked")
            self.assertIn("WSL2", result["reason"])

    def test_quota_can_never_be_silently_ignored(self):
        self.assertFalse(self.cli("contribute", "quota")["host_feeds"])
        for source, extra in (("manual", []), ("codex", ["--strict-reserve"])):
            decision = self.cli("contribute", "plan", "--level", "auto", "--quota-source",
                                source, *extra, code=1)
            self.assertEqual(decision["status"], "blocked")

    def test_archived_record_rejects_links_and_oversized_files(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp).resolve()
            path = folder / ("A" + "0" * 20 + ".json")
            path.write_bytes(b"{}")
            self.assertEqual(attempts.read(folder, path.name), b"{}")
            link = folder / "other.json"
            link.hardlink_to(path)
            with self.assertRaises(ValueError):
                attempts.read(folder, path.name)
            link.unlink()
            path.write_bytes(b"a" * (attempts.LIMIT + 1))
            with self.assertRaises(ValueError):
                attempts.read(folder, path.name)
            with self.assertRaises(ValueError):
                attempts.read(folder, "../" + path.name)

    def test_bounded_pipe_with_fake_codex_no_live_credentials(self):
        # Exercise native anonymous pipes. The child is a local test double.
        body = """
import json
assert json.loads(input())["method"] == "initialize"
print('{"id":1,"result":{}}', flush=True)
assert json.loads(input())["method"] == "initialized"
assert json.loads(input())["method"] == "account/rateLimits/read"
print('{"id":2,"result":{"rateLimits":{"primary":{"usedPercent":43}}}}', flush=True)
"""
        with subprocess.Popen([sys.executable, "-IB", "-c", body], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, bufsize=0) as child:
            self.assertEqual(quota_codex._exchange(child).windows[0].remaining, 57)
        r, w = os.pipe()
        try:
            with os.fdopen(r, "rb") as pipe, patch.object(quota_codex, "_TIMEOUT", 0.1):
                os.write(w, b"unfinished")
                start = time.monotonic()
                with self.assertRaises(QuotaError):
                    next(quota_codex._messages(pipe))
                self.assertLess(time.monotonic() - start, 2)
        finally:
            os.close(w)
