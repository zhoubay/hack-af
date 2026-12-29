"""Quota admission through a real supervisor, with no model, Docker or GitHub."""
from io import BytesIO, TextIOWrapper
import json
from pathlib import Path
import shutil
import stat
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from test_session_supervisor import FAKE, ROOT
from tools import contribute as app, quota, quota_codex, quota_host
from tools import session_supervisor as supervisor


class QuotaSessionTests(unittest.TestCase):
    flags = ("--quota-source", "codex", "--confirm-no-overage")
    scope = "c" * 64

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        worker = root / "tools/session_supervisor.py"
        worker.parent.mkdir()
        shutil.copyfile(supervisor.__file__, worker)
        # Reuse the isolated server from test_session_supervisor. Only its stub
        # environment sees the test commands, which it echoes without running.
        worker.with_name("improve.py").write_text(
            f"import sys\nsys.argv.extend(['--repo', {str(ROOT)!r}])\n" + FAKE)
        self.enterContext(patch.object(app, "ROOT", root))
        self.enterContext(patch.object(supervisor, "_SUPERVISOR", worker))
        self.enterContext(patch.object(app, "official", return_value="origin/dev"))
        self.enterContext(patch.object(app, "refresh"))
        self.enterContext(patch.object(app.improve, "pin", return_value="a" * 40))
        self.enterContext(patch.object(app.doctor, "check", return_value=0))
        self.enterContext(patch.object(app.doctor, "probe", return_value="false"))
        self.start = self.enterContext(patch.object(supervisor, "start", wraps=supervisor.start))
        self.probe = self.enterContext(patch.object(quota_codex, "probe"))
        self.reading(76.543)
        self.initial = self.cli("start", "--budget", "90s", *self.flags)
        self.run_id = self.initial["run"]
        self.directory = app.workspace() / self.run_id
        self.addCleanup(self.close)
        self.wait("ready")

    def reading(self, remaining, *, age=0):
        self.probe.return_value = quota.Snapshot(
            (quota.Window(remaining, None),), time.time() - age, scope=self.scope)

    def cli(self, action, *args, data=b""):
        with TextIOWrapper(BytesIO(data)) as stdin, patch.object(sys, "stdin", stdin):
            return app.dispatch(app.options().parse_args([action, *args]))

    def wait(self, state):
        stop = time.monotonic() + 8
        while time.monotonic() < stop:
            reply = supervisor.status(self.directory)
            if reply["status"] == state:
                return
            if reply["status"] == "failed":
                self.fail((self.directory / "session.log").read_text())
            time.sleep(.02)
        self.fail(f"Timed out waiting for {state}")

    def close(self):
        if supervisor.status(self.directory)["status"] == "ready":
            supervisor.finish(self.directory)
        self.wait("finished")

    def operations(self):
        path = self.directory / "trial/session/transcript.jsonl"
        return [json.loads(line)["request"]["op"] for line in path.read_text().splitlines()]

    def test_pause_persists_until_explicit_fresh_resume_of_same_worker(self):
        run = self.run_id
        plan = (self.directory / "plan.json").read_bytes()
        self.assertFalse(self.initial["reconnected"])
        self.assertNotIn(self.scope, json.dumps(self.initial))
        self.assertNotIn("quota", json.loads(plan))
        self.assertEqual(self.cli("task", run)["code"], 0)
        self.reading(25)
        self.assertEqual(self.cli("exec", run, data=b"blocked")["status"], "paused")
        self.assertEqual(self.cli("status", run)["status"], "paused")
        self.assertEqual(self.cli("list")["runs"][0]["status"], "paused")
        self.assertEqual(self.cli("resume", run)["status"], "paused")
        self.reading(80, age=quota.MAX_AGE + 1)
        self.assertEqual(self.cli("resume", run)["status"], "paused")
        self.reading(80)
        for flags in ((), (*self.flags, "--reserve-percent", "10"),
                      (*self.flags, "--margin-percent", "0")):
            with self.subTest(flags=flags), self.assertRaisesRegex(ValueError, "different budget"):
                self.cli("start", "--budget", "90s", *flags)
        again = self.cli("start", "--budget", "90s", *self.flags)
        self.assertTrue(again["reconnected"])
        self.assertEqual((again["run"], again["status"]), (run, "paused"))
        self.assertEqual(self.cli("task", run)["status"], "paused")
        self.assertEqual(self.cli("exec", run, data=b"still blocked")["status"], "paused")
        self.assertEqual(self.operations(), ["task"])
        resumed = self.cli("resume", run)
        self.assertEqual((resumed["status"], resumed["budget_sec"]), ("ready", 90))
        self.assertEqual(resumed["started_at"], self.initial["started_at"])
        self.assertEqual((self.directory / "plan.json").read_bytes(), plan)
        self.assertTrue(self.cli("exec", run, data=b"pwd")["stdout"].endswith("pwd"))
        self.assertEqual(self.operations(), ["task", "exec"])
        self.start.assert_called_once()

    def test_private_progress_and_finish_retry_while_paused(self):
        run = self.run_id
        self.assertEqual(self.cli("exec", run, data=b"pwd")["code"], 0)
        self.reading(5)
        note = b"PRIVATE progress for the next session"
        reply = self.cli("checkpoint", run, "--save-note", data=note)
        self.assertEqual((reply["status"], reply["progress"]), ("paused", quota_host.NOTE))
        path = self.directory / quota_host.NOTE
        self.assertEqual(path.read_bytes(), note)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        for row in (reply, self.cli("list"), self.cli("status", run)):
            self.assertNotIn(note.decode(), json.dumps(row))
            self.assertNotIn(self.scope, json.dumps(row))

        send = supervisor._send

        def disconnect(root, op, command=None):
            if op == "finish":
                raise TimeoutError()
            return send(root, op, command)

        self.probe.side_effect = AssertionError("Finishing must not require more quota")
        with patch.object(supervisor, "_send", disconnect), self.assertRaises(TimeoutError):
            self.cli("finish", run)
        self.assertEqual(self.cli("finish", run)["code"], 0)
        self.wait("finished")
        self.assertEqual(self.cli("finish", run)["status"], "finished")
        self.assertEqual(self.cli("resume", run)["code"], 1)
        self.assertEqual(self.operations(), ["exec", "pack", "finish"])
        command = self.start.call_args.args[1]
        self.assertFalse(any(arg.startswith(("--quota", "--confirm-no-overage")) for arg in command))
        for file in (self.directory / "trial").rglob("*"):
            if file.is_file():
                data = file.read_bytes()
                for private in (note, self.scope.encode(), b"76.543", b"quota_policy"):
                    self.assertNotIn(private, data)
