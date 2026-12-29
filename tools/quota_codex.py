"""Opt-in, account-wide Codex quota read over a short-lived app-server pipe."""
from __future__ import annotations

from contextlib import closing, nullcontext
import hashlib
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import time

from tools.quota import QuotaError, Snapshot, Window, decode

_TIMEOUT = 10
_MAX_OUTPUT = 256 * 1024
_UNKNOWN = "Codex returned no usable subscription quota."


def _window(value):
    if not isinstance(value, dict):
        raise QuotaError(_UNKNOWN)
    used = value.get("usedPercent")
    minutes = value.get("windowDurationMins")
    reset = value.get("resetsAt")
    if (type(used) is not int or not 0 <= used <= 100
            or (minutes is not None and (type(minutes) is not int or minutes <= 0))
            or (reset is not None and (type(reset) is not int or not 0 < reset <= 253402300799))):
        raise QuotaError(_UNKNOWN)
    return Window(100 - used, reset, minutes * 60 if minutes else None)


def parse(data: dict, observed_at: float) -> Snapshot:
    """Interpret a full rateLimits/read result. Never treat credits as included usage."""
    if not isinstance(data, dict):
        raise QuotaError(_UNKNOWN)
    allowed = data.get("ordinaryUsageAllowed")
    if allowed is not None and allowed is not True:
        raise QuotaError(_UNKNOWN)
    buckets = data.get("rateLimitsByLimitId")
    if buckets is None:
        buckets = {"default": data.get("rateLimits")}
    if not isinstance(buckets, dict) or not buckets:
        raise QuotaError(_UNKNOWN)
    # The compatibility view duplicates a bucket. Use the complete map when
    # present and preserve every window since the probe has no model binding.
    windows = []
    for bucket in buckets.values():
        if not isinstance(bucket, dict):
            raise QuotaError(_UNKNOWN)
        reached = bucket.get("spendControlReached")
        if (bucket.get("rateLimitReachedType") is not None
                or (reached is not None and reached is not False)):
            raise QuotaError(_UNKNOWN)
        measurements = [bucket.get(key) for key in ("primary", "secondary")]
        if all(m is None for m in measurements):
            raise QuotaError(_UNKNOWN)
        windows.extend(_window(m) for m in measurements if m is not None)
    # Optional on older clients. Pin an opaque account marker in the local
    # run so changing the signed-in profile cannot silently refill its quota.
    identity = data.get("accountId")
    scope = None
    if identity is not None:
        if not isinstance(identity, str) or not identity.strip():
            raise QuotaError(_UNKNOWN)
        try:
            scope = hashlib.sha256(identity.encode()).hexdigest()
        except UnicodeError:
            raise QuotaError(_UNKNOWN) from None
    return Snapshot(tuple(windows), observed_at, scope=scope)


def _windows_ready(pipe, deadline):
    """Windows selectors only handle sockets. Wait for pipe bytes without consuming them."""
    import ctypes
    from ctypes import wintypes
    import msvcrt

    peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
    peek.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD, wintypes.LPDWORD,
                     wintypes.LPDWORD, wintypes.LPDWORD]
    peek.restype = wintypes.BOOL
    handle = msvcrt.get_osfhandle(pipe.fileno())
    count = wintypes.DWORD()
    while time.monotonic() < deadline:
        if not peek(handle, None, 0, None, ctypes.byref(count), None):
            return False
        if count.value:
            return True
        time.sleep(0.01)
    return False


def _messages(pipe):
    """Bound the entire exchange, even if a line never ends or events keep arriving."""
    deadline = time.monotonic() + _TIMEOUT
    remaining = _MAX_OUTPUT
    pending = b""
    with (nullcontext() if os.name == "nt" else selectors.DefaultSelector()) as selector:
        if selector is not None:
            selector.register(pipe, selectors.EVENT_READ)
        while remaining:
            timeout = deadline - time.monotonic()
            if timeout <= 0:
                break
            if not (selector.select(timeout) if selector is not None else _windows_ready(pipe, deadline)):
                break
            chunk = os.read(pipe.fileno(), min(remaining, 16384))
            if not chunk:
                break
            remaining -= len(chunk)
            *lines, pending = (pending + chunk).split(b"\n")
            for line in lines:
                yield decode(line)
    raise QuotaError(_UNKNOWN)


def _send(pipe, message):
    pipe.write(json.dumps(message).encode() + b"\n")
    pipe.flush()


def _result(messages, expected):
    for msg in messages:
        if "id" not in msg and isinstance(msg.get("method"), str):
            continue  # Notifications can be sparse. Only consume the requested snapshot.
        if ("method" in msg or "error" in msg or type(msg.get("id")) is not int
                or msg["id"] != expected or not isinstance(msg.get("result"), dict)):
            raise QuotaError(_UNKNOWN)
        return msg["result"]
    raise QuotaError(_UNKNOWN)


def _exchange(proc):
    with closing(_messages(proc.stdout)) as messages:
        _send(proc.stdin, {"id": 1, "method": "initialize", "params": {
            "clientInfo": {"name": "hack_af", "version": "1"},
            "capabilities": {"explicitGatewayOauth": True}}})
        _result(messages, 1)
        _send(proc.stdin, {"method": "initialized"})
        observed_at = time.time()
        _send(proc.stdin, {"id": 2, "method": "account/rateLimits/read",
                           "params": {"excludeResetCreditDetails": True}})
        return parse(_result(messages, 2), observed_at)


def _environment():
    # Use Codex's own profile. Do not pass API keys, GitHub tokens, shell
    # startup options, or a relative PATH that could select checkout code.
    allow = {"HOME", "CODEX_HOME", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR",
             "LANG", "LC_ALL", "SSL_CERT_FILE"}
    if os.name == "nt":
        allow.update(("SYSTEMROOT", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"))
    # The user's Codex CLI can require an egress proxy even for read-only
    # account checks. Only pass the standard routing settings to this process.
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
        allow.update((key, key.lower()))
    env = {key: val for key, val in os.environ.items() if key in allow}
    if any(key in env and not os.path.isabs(env[key]) for key in ("HOME", "CODEX_HOME")):
        raise QuotaError(_UNKNOWN)
    root = Path(__file__).resolve().parents[1]
    binary = "codex.exe" if os.name == "nt" else "codex"
    paths = [p for p in os.get_exec_path() if os.path.isabs(p)
             and not (Path(p) / binary).resolve().is_relative_to(root)]
    if not paths:
        raise QuotaError(_UNKNOWN)
    env["PATH"] = os.pathsep.join(paths)
    return env


def probe() -> Snapshot:
    """Read the default Codex profile without creating a thread or running a model."""
    try:
        env = _environment()
        executable, cwd = "codex", "/"
        options = {"start_new_session": True}
        if os.name == "nt":
            # Windows does not use the child PATH to resolve the executable.
            executable = next((str(p / "codex.exe") for p in map(Path, env["PATH"].split(os.pathsep))
                               if (p / "codex.exe").is_file()), None)
            if not executable or not os.path.isabs(env.get("SYSTEMROOT", "")):
                raise QuotaError(_UNKNOWN)
            cwd = env["SYSTEMROOT"]
            options = {"creationflags": subprocess.CREATE_NO_WINDOW}
        with subprocess.Popen([executable, "app-server"], cwd=cwd, env=env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, bufsize=0, **options) as proc:
            try:
                return _exchange(proc)
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    if os.name == "nt":
                        proc.kill()
                    else:
                        os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        raise QuotaError("Could not read Codex quota. Check the CLI and signed-in profile.") from None
