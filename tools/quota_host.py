"""Trusted-host quota inputs, policy checks and resumable checkpoints."""
from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import time

from tools import quota, quota_codex, quota_providers
from tools.quota import Policy, QuotaError, Snapshot, Window

STATE = "quota-state.json"
NOTE = "progress.md"
NOTE_LIMIT = 16 * 1024


def options(parser):
    parser.add_argument("--quota-source", choices=quota.SOURCES,
                        help="Opt into a live Codex check or a fresh host feed")
    parser.add_argument("--quota-channel", help="Private local feed name (default: default)")
    parser.add_argument("--reserve-percent", type=int, help="Best-effort reserve per window (default 20)")
    parser.add_argument("--margin-percent", type=int, help="Extra stop margin in percentage points (default 5)")
    parser.add_argument("--strict-reserve", action="store_true",
                        help="Require guaranteed reservation. Current providers will decline.")
    parser.add_argument("--confirm-no-overage", action="store_true",
                        help="Confirm paid fallback is disabled when the source cannot report it")


def update_options(parser):
    parser.add_argument("source", choices=quota.FEEDS)
    parser.add_argument("--quota-channel", default="default")
    parser.add_argument("--observed-at", type=float, help="Original observation time in Unix seconds")
    parser.add_argument("--remaining-percent", action="append", type=float,
                        help="Manual only. Repeat for each applicable window.")


def policy(args):
    if args.quota_source is None:
        if (args.reserve_percent is not None or args.margin_percent is not None
                or args.quota_channel is not None or args.confirm_no_overage or args.strict_reserve):
            raise QuotaError("Select --quota-source for a quota policy.")
        return None
    return Policy(args.quota_source,
                  20 if args.reserve_percent is None else args.reserve_percent,
                  5 if args.margin_percent is None else args.margin_percent,
                  "default" if args.quota_channel is None else args.quota_channel,
                  args.confirm_no_overage, args.strict_reserve)


def capabilities():
    return dict(status="capabilities", codex_on_path=bool(shutil.which("codex")),
                host_feeds=() if os.name == "nt" else quota.FEEDS, max_age_sec=quota.MAX_AGE,
                strict_reservation=False, account_checked=False)


def _write(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def save(path, data):
    _write(path, json.dumps(data, allow_nan=False).encode())


def _read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise QuotaError("Expected a private quota file.")
        return quota.decode(stream.read(quota.MAX_INPUT + 1))


def _feed(root, p, *, create=False):
    folder = root / "build" / "quota"
    if folder.resolve() != folder:
        raise QuotaError("Expected a local quota directory without links.")
    if create:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = folder.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise QuotaError("Expected a private quota directory.")
    return folder / f"{p.source}.{p.channel}.json"


def update(root, args, stream):
    """Replace one complete reading. A malformed refresh revokes an older positive reading."""
    if os.name == "nt":
        raise QuotaError("Private quota feeds require Linux. Use WSL2 on Windows.")
    import fcntl
    p = Policy(args.source, channel=args.quota_channel)
    path = _feed(root, p, create=True)
    started = time.time()
    at = started if args.observed_at is None else args.observed_at
    if not 0 < at <= started:
        raise QuotaError("Invalid observation time.")
    raw = None if p.source == "manual" else stream.read(quota.MAX_INPUT + 1)
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            previous = _read(path)
        except FileNotFoundError:
            previous = {}
        if previous.get("observed_at", 0) >= at:
            raise QuotaError("Ignored an out-of-order quota observation.")
        try:
            if p.source == "manual":
                snapshot = Snapshot(tuple(Window(x, None) for x in args.remaining_percent or []), at)
            else:
                if args.remaining_percent is not None:
                    raise QuotaError("Only manual inputs accept --remaining-percent.")
                snapshot = quota_providers.parse(p.source, quota.decode(raw), at)
            snapshot.check_time(time.time())
        except QuotaError:
            save(path, {"observed_at": at, "invalid": True})
            raise
        save(path, asdict(snapshot))
    finally:
        os.close(fd)
    return dict(status="updated", source=p.source, observed_at=at, windows=len(snapshot.windows))


def _snapshot(root, p):
    if p.source == "codex":
        return quota_codex.probe()
    if os.name == "nt":
        raise QuotaError("Private quota feeds require Linux. Use WSL2 on Windows.")
    data = _read(_feed(root, p))
    if data.get("invalid"):
        raise QuotaError("The last refresh failed. Supply a fresh observation.")
    return Snapshot(tuple(Window(**row) for row in data["windows"]), data["observed_at"],
                    data["overage"])


def inspect(root, p):
    """Return a display-safe decision and a separate, private account binding."""
    if p.strict:
        return quota.strict_block(), None
    try:
        snapshot = _snapshot(root, p)
        # If a weekly window disappears, do not interpret that as restored quota.
        # Sort so that an innocuous reordering of the same windows still works.
        layout = sorted(w.period_seconds or 0 for w in snapshot.windows)
        binding = hashlib.sha256(json.dumps([snapshot.scope, layout]).encode()).hexdigest()
        return p.decide(snapshot, time.time()), binding
    except QuotaError as exc:
        return dict(action="stop", reason=str(exc)), None
    except (OSError, ValueError, KeyError, RuntimeError, TypeError, OverflowError):
        return dict(action="stop", reason="No trusted reading. Refresh the selected quota source."), None


def query(root, args):
    p = policy(args)
    if p is None:
        return capabilities()
    decision, _ = inspect(root, p)
    return dict(status="blocked" if decision["action"] == "stop" else "available",
                source=p.source, **decision)


def checkpoint(directory, *, paused, reason):
    save(directory / STATE, dict(paused=paused, reason=reason, checked_at=time.time()))


def paused(directory):
    state = _read(directory / STATE)
    if type(state.get("paused")) is not bool:
        raise QuotaError("Invalid quota checkpoint.")
    return state["paused"]


def write_note(directory, stream):
    raw = stream.read(NOTE_LIMIT + 1)
    if not raw.strip() or len(raw) > NOTE_LIMIT or b"\0" in raw:
        raise QuotaError("Supply a nonempty UTF-8 progress note up to 16 KiB.")
    try:
        raw.decode("utf-8")
    except UnicodeError:
        raise QuotaError("Expected a UTF-8 progress note.") from None
    _write(directory / NOTE, raw)


def gate(root, directory, plan, *, resume=False):
    """Called with the run lock held, before dispatching any further research work."""
    p = Policy(**plan["quota_policy"])
    if paused(directory) and not resume:
        return dict(status="paused", code=1, reason="Quota paused. Use contribute resume RUN to recheck.")
    decision, scope = inspect(root, p)
    if decision["action"] != "stop" and scope != plan["quota_scope"]:
        decision = dict(action="stop", reason="Quota profile or windows changed. Check the original source.")
    stop = decision["action"] == "stop"
    checkpoint(directory, paused=stop, reason=decision["reason"])
    if stop:
        return dict(status="paused", code=1, reason=decision["reason"], quota=decision)
    return dict(status="ready", code=0, quota=decision)
