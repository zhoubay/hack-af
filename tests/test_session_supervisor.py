"""Exercise the one-round supervisor across real processes and a private Unix socket."""
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from tools import session_client, session_supervisor as supervisor


ROOT = Path(__file__).resolve().parents[1]

# Use the real socket server. Replace only the Harbor environment and host-side
# review; the fake never executes the requested container commands on this host.
FAKE = r'''
import asyncio, json, os, sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, sys.argv[sys.argv.index("--repo") + 1])
sys.modules["harbor.agents.base"] = SimpleNamespace(BaseAgent=object)
from tools.improve_session import LocalSessionAgent

out = Path(sys.argv[sys.argv.index("--out") + 1])
out.mkdir()
keys = ["HARBOR_API_KEY", "OPENAI_API_KEY", "GH_TOKEN", "GITHUB_TOKEN", "DOCKER_CONTEXT"]
(out / "keys").write_text(json.dumps([key for key in keys if key in os.environ]))

class Env:
    async def exec(self, command, cwd, timeout_sec):
        if command == "python -EsB /opt/af/finish.py":
            if (out.parent / "reject").exists():
                return SimpleNamespace(return_code=1, stdout="", stderr="Missing report")
            # The real packager also requires an empty proposal on entry.
            (out / "packed").touch(exist_ok=False)
        return SimpleNamespace(return_code=0, stdout="\x1b[31m" + command, stderr="")

async def run():
    if "--crash" in sys.argv:
        raise SystemExit("private failure")
    server = LocalSessionAgent(session_dir=str(out / "session"))
    async with asyncio.timeout(12):
        await server.run("Finally run `python /opt/af/finish.py` once", Env(), None)
    (out / "run.json").write_text("{}")
    if "--auto-pr" in sys.argv:
        raise SystemExit(2)

asyncio.run(run())
'''


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.run_dir = self.base / ("r" * 112)
        self.run_dir.mkdir(mode=0o700)
        self.trial = self.run_dir / "trial"
        self.worker = self.base / "session_supervisor.py"
        shutil.copyfile(supervisor.__file__, self.worker)
        program = self.worker.with_name("improve.py")
        program.write_text(FAKE)
        self.command = [sys.executable, "-IB", str(program), "improve", "--agent", "session",
                        "--out", str(self.trial), "--repo", str(ROOT)]
        self.env = patch.dict(os.environ, {key: "sample" for key in
                              ("GH_TOKEN", "GITHUB_TOKEN", "OPENAI_API_KEY", "HARBOR_API_KEY", "DOCKER_CONTEXT")})
        self.env.start()
        self.addCleanup(self.env.stop)
        isolated = patch.object(supervisor, "_SUPERVISOR", self.worker)
        isolated.start()
        self.addCleanup(isolated.stop)

    def wait(self, status):
        stop = time.monotonic() + 8
        while time.monotonic() < stop:
            reply = supervisor.status(self.run_dir)
            if reply["status"] == status:
                return reply
            if reply["status"] == "failed":
                self.fail((self.run_dir / "session.log").read_text())
            time.sleep(.02)
        self.fail(f"Expected {status}, got {reply}")

    def test_second_process_resumes_and_finishes_one_trial(self):
        root = self.run_dir
        self.assertEqual(supervisor.status(root)["status"], "not_started")
        self.assertNotEqual(supervisor.task(root)["code"], 0)
        launch = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from tools import session_supervisor as s
s._SUPERVISOR = Path(sys.argv[2])
print(json.dumps(s.start(Path(sys.argv[3]), sys.argv[4:], cwd=Path(sys.argv[1]))))
"""
        output = subprocess.check_output(
            [sys.executable, "-IB", "-c", launch, str(ROOT), str(self.worker), str(root), *self.command],
            timeout=5, text=True)
        self.assertIn(json.loads(output)["status"], ("starting", "ready"))
        self.wait("ready")
        self.assertEqual(supervisor.start(root, self.command, cwd=ROOT)["status"], "ready")
        self.assertEqual(json.loads((self.trial / "keys").read_text()), ["DOCKER_CONTEXT"])
        self.assertIn("contribute finish", supervisor.task(root)["stdout"])
        result = supervisor.execute(root, "pwd")
        self.assertEqual(result["code"], 0)
        self.assertIn("pwd", result["stdout"])
        self.assertNotIn("\x1b", result["stdout"])
        for invalid in (" ", "\0", "x" * (256 << 10)):
            with self.assertRaises(ValueError):
                supervisor.execute(root, invalid)
        self.assertIn(supervisor.finish(root)["status"], ("reviewing", "finished"))
        self.wait("finished")
        self.assertEqual(supervisor.finish(root)["status"], "finished")
        self.assertEqual(supervisor.start(root, self.command, cwd=ROOT)["status"], "finished")
        self.assertNotEqual(supervisor.execute(root, "pwd")["code"], 0)
        transcript = self.trial / "session/transcript.jsonl"
        events = [json.loads(line)["request"] for line in transcript.read_text().splitlines()]
        self.assertEqual([e["op"] for e in events], ["task", "exec", "pack", "finish"])
        self.assertTrue((self.trial / "packed").is_file())
        for path in (transcript, root / "session.log", root / ".session-worker"):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_retry_invalid_package_then_lost_close(self):
        root = self.run_dir
        (root / "reject").touch()
        supervisor.start(root, self.command, cwd=ROOT)
        self.wait("ready")
        result = supervisor.finish(root)
        self.assertEqual(result["code"], 1)
        self.assertEqual(result["stderr"], "Missing report")
        self.assertNotEqual(session_client.exchange(self.trial / "session", "finish")["code"], 0)
        self.assertEqual(supervisor.execute(root, "fix missing report")["code"], 0)
        (root / "reject").unlink()
        original = supervisor._send
        def drop_close(root, op, command=None):
            if op == "finish":
                raise TimeoutError()
            return original(root, op, command)
        with patch.object(supervisor, "_send", drop_close), self.assertRaises(TimeoutError):
            supervisor.finish(root)
        self.assertNotEqual(supervisor.execute(root, "change again")["code"], 0)
        supervisor.finish(root)
        self.wait("finished")
        lines = (self.trial / "session/transcript.jsonl").read_text().splitlines()
        self.assertEqual([json.loads(row)["request"]["op"] for row in lines], ["pack", "exec", "pack", "finish"])

    def test_disconnected_before_pack_acknowledgement(self):
        root = self.run_dir
        supervisor.start(root, self.command, cwd=ROOT)
        self.wait("ready")
        session = self.trial / "session"
        # The original client disconnects immediately after sending the request.
        with session_client.endpoint(session) as path, socket.socket(socket.AF_UNIX) as channel:
            channel.connect(str(path))
            channel.sendall(b'{"op":"pack"}\n')
        stop = time.monotonic() + 5
        while not (self.trial / "packed").exists():
            if time.monotonic() >= stop:
                self.fail("No proposal was packed")
            time.sleep(.02)
        self.assertFalse((root / ".session-packaged").exists())
        self.assertNotEqual(supervisor.execute(root, "change again")["code"], 0)
        self.assertEqual(supervisor.finish(root)["code"], 0)
        self.wait("finished")
        lines = (session / "transcript.jsonl").read_text().splitlines()
        replies = [json.loads(line)["response"] for line in lines if json.loads(line)["request"]["op"] == "pack"]
        self.assertEqual(len(replies), 2)
        self.assertEqual(replies[0], replies[1])

    def test_failed_after_receipt_is_not_success(self):
        self.command.append("--auto-pr")
        supervisor.start(self.run_dir, self.command, cwd=ROOT)
        self.wait("ready")
        self.assertEqual(json.loads((self.trial / "keys").read_text()), ["GH_TOKEN", "DOCKER_CONTEXT"])
        supervisor.finish(self.run_dir)
        self.assertNotEqual(self.wait("failed")["code"], 0)
        self.assertTrue((self.trial / "run.json").exists())

    def test_failed_start_does_not_expose_logs_or_restart(self):
        supervisor.start(self.run_dir, self.command + ["--crash"], cwd=ROOT)
        result = self.wait("failed")
        self.assertNotIn("private failure", str(result))
        self.assertEqual(supervisor.start(self.run_dir, self.command, cwd=ROOT), result)

    def test_private_fresh_run_and_trusted_entrypoint_required(self):
        root = self.run_dir
        for command in (["sh", "-c", "true"], self.command + ["--agent", "oracle"]):
            with self.assertRaises(ValueError):
                supervisor.start(root, command, cwd=ROOT)
        with supervisor._exclusive(root), self.assertRaisesRegex(ValueError, "in progress"):
            supervisor.start(root, self.command, cwd=ROOT)
        (root / "trial").symlink_to(self.base, target_is_directory=True)
        with self.assertRaises(ValueError):
            supervisor.start(root, self.command, cwd=ROOT)
        with self.assertRaises(ValueError):
            supervisor.status(root)
        root.chmod(0o755)
        with self.assertRaises(ValueError):
            supervisor.status(root)
