"""Offline participant checks. Keep provider credentials and Docker out of unit tests."""
from contextlib import redirect_stdout
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import doctor


class DoctorTests(unittest.TestCase):
    def test_automatic_routing_probes_are_short_read_only_and_stop_at_first_gap(self):
        healthy = {"git": "false", "sha256sum": "GNU", "compose": "v2.39.0",
                   "info": "linux", "image": "linux/amd64\nlinux/amd64"}
        for key, bad in (("git", "true"), ("git", None), ("sha256sum", None), ("compose", "v1.0"),
                         ("info", "windows"), ("image", "linux/arm64"), ("harbor", None), (None, None)):
            data = {**healthy, key: bad}
            calls = []

            def respond(*command, timeout):
                self.assertLessEqual(timeout, 3)
                calls.append(command[1] if command[0] == "docker" else command[0])
                return data[calls[-1]]

            with self.subTest(key=key, bad=bad), patch.object(doctor.sys, "platform", "linux"), \
                    patch.object(doctor.sys, "version_info", (3, 12)), patch.object(doctor.os, "uname") as uname, \
                    patch.object(doctor, "sqlite_available", return_value=True), \
                    patch.object(doctor.shutil, "which", return_value=None if key == "harbor" else "/bin/harbor"), \
                    patch.object(doctor, "probe", side_effect=respond):
                uname.return_value.machine = "x86_64"
                reason = doctor.trial_gap()
                self.assertEqual(reason is None, key is None)
                if key == "harbor":
                    self.assertIn("Harbor", reason)
                    self.assertNotIn("harbor", calls)
                elif key is not None:
                    self.assertEqual(calls[-1], key)
                else:
                    self.assertCountEqual(calls, healthy)

    def test_unsupported_host_is_detected_before_cli_probes(self):
        with patch.object(doctor, "probe", side_effect=AssertionError):
            with patch.object(doctor.sys, "platform", "darwin"):
                self.assertIn("Linux", doctor.trial_gap())
            with patch.object(doctor.sys, "platform", "linux"), patch.object(doctor.os, "uname") as uname, \
                    patch.object(doctor.sys, "version_info", (3, 11)):
                uname.return_value.machine = "x86_64"
                self.assertIn("Python", doctor.trial_gap())

    def check(self, main="origin/dev", trial=False, **overrides):
        calls = []
        data = {"git": "1" * 40, "sha256sum": "", "make": "GNU Make", "tar": "tar",
                "harbor": "0.31.0", "compose": "v2.39.0", "info": "linux",
                "image": "linux/amd64\nlinux/amd64", "remotes": "origin\nupstream", **overrides}

        def respond(*cmd):
            calls.append(cmd)
            if cmd[0] == "docker":
                return data[cmd[1]]
            return data["remotes" if cmd == ("git", "remote") else cmd[0]]

        output = io.StringIO()
        with patch.object(doctor, "probe", side_effect=respond), redirect_stdout(output):
            status = doctor.check(main, trial)
        return status, output.getvalue(), calls

    def test_prepare_only_uses_local_tools_and_explicit_namespace(self):
        status, log, calls = self.check()
        self.assertEqual(status, 0)
        self.assertEqual({c[0] for c in calls}, {"git", "sha256sum"})
        self.assertIn("--branch upstream/dev", log)
        self.assertEqual(calls[0][-1], "refs/remotes/origin/dev")
        self.assertIn("--no-fetch --prepare-only", log)
        for main, ref in (("dev", "refs/heads/dev"), ("upstream/dev", "refs/remotes/upstream/dev"),
                          ("main", "refs/heads/main"), ("upstream/main", "refs/remotes/upstream/main")):
            status, log, calls = self.check(main)
            self.assertEqual(status, 0)
            self.assertEqual(calls[0][-1], ref)
            self.assertIn(f"--branch {main} ", log)
        with self.assertRaises(ValueError):
            self.check("--help/main")

    def test_missing_prerequisites_report_remedies_and_stop(self):
        for fault in ("git", "sha256sum", "compose", "harbor", "info", "image"):
            with self.subTest(fault=fault):
                status, log, calls = self.check(trial=True, **{fault: None})
                self.assertEqual(status, 1)
                self.assertIn("FAIL", log)
                self.assertNotIn("Next ", log)
                if fault == "info":
                    self.assertFalse(any(c[:2] == ("docker", "image") for c in calls))
        with patch.object(doctor, "sqlite_available", return_value=False):
            self.assertEqual(self.check()[0], 1)

    def test_trial_probes_only_and_suggests_unmodified_oracle(self):
        status, log, calls = self.check(trial=True)
        self.assertEqual(status, 0)
        self.assertIn("--agent oracle", log)
        self.assertEqual(self.check(trial=True, make=None, tar=None)[0], 0)
        self.assertEqual([c[1] for c in calls if c[0] == "docker"], ["compose", "info", "image"])
        self.assertEqual(self.check(trial=True, compose="1.29.2")[0], 1)
        self.assertEqual(self.check(trial=True, image="linux/amd64\nlinux/arm64")[0], 1)

    def test_trial_explains_remote_mount_requirement_without_echoing_endpoint(self):
        with patch.dict(os.environ, DOCKER_HOST="ssh://private-docker-host"):
            self.assertNotIn("Remote Docker", self.check()[1])
            status, log, _ = self.check(trial=True)
        self.assertEqual(status, 0)
        self.assertIn("shared checkout, output and temporary directories", log)
        self.assertIn("identical absolute paths", log)
        self.assertNotIn("private-docker-host", log)

    def test_probe_redacts_output_and_drops_tokens(self):
        with patch.dict(os.environ, GH_TOKEN="sensitive", GITHUB_TOKEN="sensitive",
                        OPENAI_API_KEY="sensitive"), patch.object(subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess(["git"], 1, b"sensitive")
            self.assertIsNone(doctor.probe("git"))
            env = run.call_args.kwargs["env"]
            self.assertNotIn("sensitive", env.values())
            self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "")
            run.side_effect = subprocess.TimeoutExpired(["harbor"], 45)
            self.assertIsNone(doctor.probe("harbor", "--version"))

    def test_entry_point_from_another_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            help_text = subprocess.check_output([doctor.ROOT / "bin/hack-af"], cwd=directory, text=True)
            for command in ("doctor", "improve", "preflight"):
                self.assertIn(command, help_text)
                text = subprocess.check_output(
                    [doctor.ROOT / "bin/hack-af", command, "--help"], cwd=directory,
                    env={**os.environ, "PYTHON": sys.executable}, text=True)
                self.assertIn(f"hack-af {command}", text)

    def test_preflight_dispatch_passes_flags_and_exit_status_without_credentials(self):
        env = {**os.environ, "PYTHON": sys.executable}
        for key in ("GH_TOKEN", "GITHUB_TOKEN"):
            env.pop(key, None)
        # A malformed ref can never proceed to API checks, even in a clone with a token.
        result = subprocess.run([doctor.ROOT / "bin/hack-af", "preflight", "--main", "bad/ref"],
                                env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["status"], "blocked")
        self.assertEqual(json.loads(result.stdout)["branch_write"], "unverified")
