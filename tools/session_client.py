"""Control a supervised Harbor session on this Linux host. Read exec commands from stdin."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import stat
import sys


REQUEST_LIMIT = 256 * 1024


@contextmanager
def endpoint(directory):
    """Pin a private directory and keep even long workspace paths within AF_UNIX limits."""
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError("Expected a private session directory owned by this user (0700)")
        yield Path(f"/proc/self/fd/{fd}/agent.sock")
    finally:
        os.close(fd)


def exchange(session, op, command=None):
    """Return a structured reply, with terminal control characters escaped."""
    message = {"op": op}
    if op == "exec":
        if not isinstance(command, str) or not command.strip() or "\0" in command:
            raise ValueError("Expected a nonempty command without NUL bytes")
        message["command"] = command
    data = json.dumps(message, ensure_ascii=False).encode() + b"\n"
    if len(data) > REQUEST_LIMIT:
        raise ValueError("Split the command into requests below 256 KiB")
    with endpoint(session) as path, socket.socket(socket.AF_UNIX) as channel:
        if not stat.S_ISSOCK(path.lstat().st_mode):
            raise ValueError("Expected a local session socket")
        channel.settimeout(270)
        channel.connect(str(path))
        channel.sendall(data)
        with channel.makefile("rb") as stream:
            raw = stream.readline(1 << 20)
    if not raw.endswith(b"\n"):
        raise ValueError("Incomplete session response")
    result = json.loads(raw)
    if (not isinstance(result, dict) or type(result.get("code")) is not int
            or not 0 <= result["code"] <= 255):
        raise ValueError("Invalid session response")
    reply = {"code": result["code"]}
    for key in ("stdout", "stderr"):
        value = result.get(key, "")
        if not isinstance(value, str):
            raise ValueError("Expected text output")
        if value:
            # Prevent container output from sending terminal control sequences.
            reply[key] = "".join(c if c.isprintable() or c in "\n\t" else ascii(c)[1:-1] for c in value)
    return reply


def request(session, op):
    command = sys.stdin.buffer.read(REQUEST_LIMIT + 1).decode() if op == "exec" else None
    result = exchange(session, op, command)
    for key, output in (("stdout", sys.stdout), ("stderr", sys.stderr)):
        text = result.get(key, "")
        if text:
            print(text, file=output, end="" if text.endswith("\n") else "\n")
    return result["code"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path)
    parser.add_argument("op", choices=["task", "exec", "pack", "finish"])
    args = parser.parse_args()
    try:
        return request(args.session, args.op)
    except (ValueError, OSError, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
