"""Local Harbor control over a private socket. All commands run inside the task."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import time

from harbor.agents.base import BaseAgent
from tools.session_client import endpoint, REQUEST_LIMIT


def _clip(text, limit):
    text = text or ""
    return text if len(text) <= limit else text[:limit] + "\n[truncated]"


class LocalSessionAgent(BaseAgent):
    @staticmethod
    def name():
        return "hack-af-local-session"

    def version(self):
        return "1"

    def __init__(self, *args, session_dir: str, **kwargs):
        super().__init__(*args, **kwargs)
        self.session_dir = Path(session_dir)

    async def setup(self, environment):
        pass

    async def run(self, instruction, environment, context):
        self.session_dir.mkdir(mode=0o700)
        with endpoint(self.session_dir) as path:
            fd = os.open(path.parent / "transcript.jsonl", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as log:
                await self._serve(path, log, instruction, environment)

    async def _serve(self, path, log, instruction, environment):
        started = time.monotonic()
        finished = asyncio.Event()
        lock = asyncio.Lock()
        executed = False
        packing = False
        packaged = None

        async def perform(req):
            nonlocal executed, packing, packaged
            if finished.is_set() or not isinstance(req, dict):
                raise ValueError
            if req == {"op": "task"}:
                return {"code": 0, "stdout": _clip(instruction, 40000)}
            # Low-level clients may still package manually via exec. A client that
            # uses pack must get a successful result before it can close.
            if req == {"op": "finish"} and executed and (not packing or packaged is not None):
                return {"code": 0, "stdout": "Submission closed. No further changes."}
            if req == {"op": "pack"}:
                if packaged is not None:
                    return packaged
                packing = True
                # Keep the script directory on sys.path for finish.py's sibling imports.
                command = "python -EsB /opt/af/finish.py"
            else:
                command = req.get("command")
                if (req.keys() != {"op", "command"} or req["op"] != "exec"
                        or not isinstance(command, str) or not command.strip() or "\0" in command):
                    raise ValueError
                if packaged is not None:
                    return {"code": 1, "stderr": "Already packaged. Retry finish only."}
            try:
                result = await environment.exec(command=command, cwd="/app", timeout_sec=240)
            except Exception:
                # Host-side exception messages may contain privileged runtime details.
                return {"code": 2, "stderr": "Harbor could not complete the command."}
            executed = True
            code = result.return_code
            reply = {"code": code if type(code) is int and 0 <= code <= 255 else 1,
                     "stdout": _clip(result.stdout, 40000), "stderr": _clip(result.stderr, 8000)}
            if req["op"] == "pack" and reply["code"] == 0:
                # Under the same lock and before replying. Reconnecting clients
                # must never run finish.py again on a populated proposal.
                packaged = reply
            return reply

        async def handle(reader, writer):
            try:
                try:
                    raw = await asyncio.wait_for(reader.readuntil(b"\n"), 15)
                    req = json.loads(raw.decode())
                    async with lock:
                        result = await perform(req)
                        event = {"elapsed_sec": round(time.monotonic() - started, 3),
                                 "request": req, "response": result}
                        log.write(json.dumps(event) + "\n")
                        log.flush()
                        if req["op"] == "finish":
                            finished.set()
                except (ValueError, RecursionError, asyncio.LimitOverrunError):
                    result = {"code": 2, "stderr": "Invalid request. Run a command before finish."}
                writer.write(json.dumps(result).encode() + b"\n")
                await asyncio.wait_for(writer.drain(), 5)
            except (ConnectionError, TimeoutError, asyncio.IncompleteReadError):
                pass
            finally:
                writer.close()

        # Bind in the new host-only directory. No TCP listener or Docker mount.
        try:
            async with asyncio.TaskGroup() as group:
                def accept(reader, writer):
                    group.create_task(handle(reader, writer))

                async with await asyncio.start_unix_server(accept, path=path, limit=REQUEST_LIMIT):
                    await finished.wait()
        finally:
            path.unlink(missing_ok=True)
