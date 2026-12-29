"""Detached controller for one host-side improve process per private run."""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import runpy
import stat
import subprocess
import sys
import threading


_SUPERVISOR = Path(__file__).resolve()


def _worker():
    """Run only our trusted improve entry point. Record completion after any PR attempt."""
    fd = int(sys.argv[1])
    os.set_inheritable(fd, False)
    program = _SUPERVISOR.with_name("improve.py")
    sys.argv = [str(program), *sys.argv[2:]]
    try:
        runpy.run_path(str(program), run_name="__main__", init_globals={"_SUPERVISED": True})
    except SystemExit as exc:
        if exc.code not in (0, None):
            raise
    os.write(fd, b"ok\n")


if __name__ == "__main__":
    _worker()
    sys.exit(0)


from tools import research_refs, session_client


def _private(path):
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o700 or path.absolute() != path.resolve()):
        raise ValueError("Use a private, unlinked run directory owned by this user (0700)")


@contextmanager
def _exclusive(root):
    """Serialize controller actions across CLI invocations, including both finish calls."""
    _private(root)
    fd = os.open(root / ".session-lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Another action is in progress. Check status before retrying.") from None
        yield
    finally:
        os.close(fd)


def _environment(publish):
    allow = {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "DOCKER_HOST", "DOCKER_CONTEXT",
             "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "DOCKER_CONFIG", "XDG_RUNTIME_DIR",
             "NO_PROXY", "HTTPS_PROXY", "HTTP_PROXY", "SSL_CERT_FILE"}
    if publish:
        allow.add("GH_TOKEN" if os.environ.get("GH_TOKEN") else "GITHUB_TOKEN")
    return {key: os.environ[key] for key in allow if key in os.environ}


def _value(command, flag):
    index = command.index(flag) + 1
    if command.count(flag) == 1 and index < len(command):
        return command[index]


def start(root: Path, command: list[str], *, cwd: Path) -> dict:
    """Launch once. Never read host commands, credentials or process IDs from a run."""
    with _exclusive(root):
        if (root / ".session-worker").exists():
            return status(root)
        if (command[:4] != [sys.executable, "-IB", str(_SUPERVISOR.with_name("improve.py")), "improve"]
                or "--agent" not in command or _value(command, "--agent") != "session"
                or "--out" not in command or _value(command, "--out") != str(root / "trial")):
            raise ValueError("Expected a trusted local session command")
        if os.path.lexists(root / "trial"):
            raise ValueError("Expected a fresh trial directory")
        # An advisory lock inherited across exec is released even on a crash.
        # The observer never signals a PID, so PID recycling is harmless.
        fd = os.open(root / ".session-worker", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with open(root / "session.log", "xb", opener=_private_log) as log:
                worker = subprocess.Popen(
                    [sys.executable, "-IB", str(_SUPERVISOR), str(fd), *command[3:]],
                    cwd=cwd, pass_fds=(fd,), start_new_session=True, umask=0o077,
                    env=_environment(any(flag in command for flag in
                                         ("--auto-pr", "--from-commit", "--reference-commit", "--reference-pr"))),
                    stdin=subprocess.DEVNULL,
                    stdout=log, stderr=subprocess.STDOUT)
            # Reap the child for long-lived callers. The CLI may exit immediately.
            threading.Thread(target=worker.wait, daemon=True).start()
        finally:
            os.close(fd)
        return status(root)


def _private_log(path, flags):
    return os.open(path, flags, 0o600)


def status(root: Path) -> dict:
    _private(root)
    trial = root / "trial"
    if os.path.lexists(trial):
        _private(trial)
    try:
        fd = os.open(root / ".session-worker", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {"status": "not_started", "code": 0}
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            session = trial / "session"
            if os.path.lexists(session):
                _private(session)
            if (root / ".session-closed").exists():
                state = "reviewing"
            elif (session / "agent.sock").is_socket():
                state = "ready"
            elif (root / ".session-packaged").exists():
                state = "reviewing"
            else:
                state = "starting"
            return {"status": state, "code": 0}
        receipt = trial / "run.json"
        if os.read(fd, 4) == b"ok\n" and receipt.is_file() and not receipt.is_symlink():
            return {"status": "finished", "code": 0}
        return {"status": "failed", "code": 1,
                "stderr": "The local session exited unsuccessfully. Inspect private session.log and "
                          "check any publication in trial/run.json before retrying."}
    finally:
        os.close(fd)


def _send(root, op, command=None):
    try:
        return session_client.exchange(root / "trial/session", op, command)
    except (ConnectionError, FileNotFoundError, TimeoutError) as exc:
        raise ValueError("Lost the session connection. Check status before retrying.") from exc


def _action(root, op, command=None, *, guard=None, approval=None):
    with _exclusive(root):
        state = status(root)
        if state["status"] != "ready":
            if op == "finish" and state["status"] in ("reviewing", "finished"):
                if approval is not None and not (root / research_refs.SLOT).exists():
                    raise ValueError("This session already closed without references")
                if approval is not None:
                    research_refs.stage(root, approval)
                return state
            return {"status": state["status"], "code": 1,
                    "stderr": state.get("stderr", "The session is not ready. Check status.")}
        packaged = root / ".session-packaged"
        if op == "finish":
            # The server remembers a successful pack even if the reply was lost.
            if not packaged.exists():
                reply = _send(root, "pack")
                if reply["code"]:
                    return {"status": "ready", **reply}
                packaged.touch(mode=0o600, exist_ok=False)
            research_refs.stage(root, approval)
            reply = _send(root, "finish")
            if not reply["code"]:
                (root / ".session-closed").touch(mode=0o600, exist_ok=False)
                return status(root)
        elif packaged.exists():
            return {"status": "ready", "code": 1, "stderr": "Already packaged. Retry finish only."}
        else:
            if guard is not None:
                check = guard()
                if check["status"] != "ready":
                    return check
            reply = _send(root, op, command)
        return {"status": "ready", **reply}


def task(root: Path, *, guard=None) -> dict:
    reply = _action(root, "task", guard=guard)
    if "stdout" in reply:
        reply["stdout"] = reply["stdout"].replace(
            "Finally run `python /opt/af/finish.py` once",
            "Finally ask the host to run `bin/hack-af contribute finish <RUN>` once")
    return reply


def execute(root: Path, command: str, *, guard=None) -> dict:
    return _action(root, "exec", command, guard=guard)


def finish(root: Path, *, approval=None) -> dict:
    return _action(root, "finish", approval=approval)
