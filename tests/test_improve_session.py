"""Exercise the supervised CLI over a real private socket without Harbor or Docker."""
import asyncio
import importlib.util
import json
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch


TOOLS = Path(__file__).resolve().parents[1] / "tools"


def agent_type():
    spec = importlib.util.spec_from_file_location("session", TOOLS / "improve_session.py")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"harbor.agents.base": SimpleNamespace(BaseAgent=object)}):
        spec.loader.exec_module(module)
    return module.LocalSessionAgent


class SessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / ("session-" + "x" * 110)
        self.agent = agent_type()(session_dir=str(self.path))
        self.environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=7, stdout="ok", stderr="warning")))

    async def start(self):
        running = asyncio.create_task(self.agent.run("Read the rules.", self.environment, None))
        async with asyncio.timeout(5):
            while not (self.path / "agent.sock").is_socket():
                if running.done():
                    await running
                    self.fail("No socket")
                await asyncio.sleep(.01)
        return running

    async def client(self, op, command=""):
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-IB", str(TOOLS / "session_client.py"), str(self.path), op,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(process.communicate(command.encode()), 8)
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        return process.returncode, out.decode().rstrip(), err.decode().rstrip()

    async def test_control_exec_and_finish(self):
        running = await self.start()
        self.assertEqual(self.agent.name(), "hack-af-local-session")
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o700)
        self.assertEqual(await self.client("task"), (0, "Read the rules.", ""))
        self.assertEqual((await self.client("finish"))[0], 2)
        for invalid in ("  ", "bad\0request", "x" * 300000):
            self.assertEqual((await self.client("exec", invalid))[0], 2)
        self.environment.exec.assert_not_called()
        self.assertEqual(await self.client("exec", "pwd\n"), (7, "ok", "warning"))
        self.environment.exec.assert_awaited_once_with(command="pwd\n", cwd="/app", timeout_sec=240)
        self.assertEqual((await self.client("finish"))[0], 0)
        await asyncio.wait_for(running, 2)
        self.assertFalse((self.path / "agent.sock").exists())
        log = self.path / "transcript.jsonl"
        self.assertEqual(stat.S_IMODE(log.stat().st_mode), 0o600)
        events = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertEqual([e["request"]["op"] for e in events], ["task", "exec", "finish"])
        self.assertEqual(events[1]["response"]["code"], 7)

    async def test_private_bounded_output_and_timeout_cleanup(self):
        running = await self.start()
        self.environment.exec.side_effect = RuntimeError("private host detail")
        code, _, err = await self.client("exec", "pwd")
        self.assertEqual(code, 2)
        self.assertNotIn("private host detail", err)
        self.assertEqual((await self.client("finish"))[0], 2)
        self.environment.exec.side_effect = None
        self.environment.exec.return_value.stdout = "\x1b[31m" + "x" * 90000
        _, out, _ = await self.client("exec", "pwd")
        self.assertNotIn("\x1b", out)
        self.assertTrue(out.endswith("[truncated]"))
        self.assertLess(len(out), 40100)
        running.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await running
        self.assertFalse((self.path / "agent.sock").exists())

    async def test_never_reuse_session_directory(self):
        self.path.mkdir(mode=0o700)
        with self.assertRaises(FileExistsError):
            await self.agent.run("task", self.environment, None)
        self.assertEqual(list(self.path.iterdir()), [])
