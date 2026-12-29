"""Shared input contract and reward for the Harbor verifier and independent host review."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import stat

REPORTS = ("proposal.md", "experiments.json", "ablation.json")
CATALOG = "rules/catalog.json"
PIN = "base_commit.txt"


def _read_flags():
    # Static reviews import the schema on Windows. Only the Linux verifier
    # opens untrusted proposals, and every protection below is mandatory.
    if os.name != "posix":
        raise ValueError("Proposal verification requires Linux amd64 (WSL2 on Windows).")
    return os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY


def _oid(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) is not None


def _report(data):
    def unique(items):
        result = dict(items)
        if len(result) != len(items):
            raise ValueError("Duplicate JSON key in proposal")
        return result

    def finite(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Non-finite number in proposal")
        return number

    try:
        value = json.loads(data.decode(), object_pairs_hook=unique, parse_float=finite,
                           parse_constant=finite)
    except RecursionError as exc:
        raise ValueError("Excessive nesting in proposal") from exc
    records = value if isinstance(value, list) else [value]
    if not records or not all(isinstance(row, dict) and row for row in records):
        raise ValueError("Expected a nonempty object or list of nonempty objects")


def _read(fd, name, limit):
    def regular(info):
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Proposal files must be regular, unlinked files")
    regular(os.stat(name, dir_fd=fd, follow_symlinks=False))
    with os.fdopen(os.open(name, _read_flags(), dir_fd=fd), "rb") as stream:
        regular(os.fstat(stream.fileno()))
        data = stream.read(limit + 1)
    if len(data) > limit or b"\0" in data or not data.decode().strip():
        raise ValueError("Expected bounded, nonempty UTF-8 proposal files")
    return data


def collect(proposal: Path, base_commit: str) -> dict[str, bytes]:
    """Capture only the allowed bytes once. Never follow agent-supplied links."""
    flags = _read_flags()
    if __package__ == "tools":
        from benchmark.evaluator.submission import _capture
    else:  # Standalone Harbor verifier with the same pinned practice evaluator.
        from evaluator.submission import _capture

    if not _oid(base_commit):
        raise ValueError("Expected the full pinned GitHub commit ID")
    result = {}

    def visit(fd, folder):
        with os.scandir(fd) as entries:
            for count, entry in enumerate(entries, 1):
                name = entry.name
                if folder == "tests/":
                    if count > 32 or not re.fullmatch(r"test_[A-Za-z0-9_]+\.py", name):
                        raise ValueError("Expected up to 32 flat tests/test_*.py files")
                elif folder == "rules/":
                    if folder + name != CATALOG:
                        raise ValueError("Only rules/catalog.json may be proposed")
                elif name == "submission":
                    # Keep the proposal directory pinned even if its name is replaced.
                    files = _capture(Path(f"/proc/self/fd/{fd}/submission"))
                    result.update(("submission/" + key, data) for key, data in files.items())
                    continue
                elif name in ("rules", "tests"):
                    child = os.open(name, flags | os.O_DIRECTORY, dir_fd=fd)
                    try:
                        visit(child, name + "/")
                    finally:
                        os.close(child)
                    continue
                elif name not in (*REPORTS, PIN):
                    raise ValueError("Unexpected top-level proposal entry")
                key = folder + name
                result[key] = _read(fd, name, (256 if key == CATALOG else 64) << 10)

    try:
        root = os.open(proposal, flags | os.O_DIRECTORY)
        try:
            visit(root, "")
        finally:
            os.close(root)
    except OSError as exc:
        raise ValueError("Cannot capture proposal directory safely") from exc
    for key in (*REPORTS, PIN, "submission/predict.py", "submission/RULES.md"):
        if key not in result:
            raise ValueError(f"Missing proposal file {key}")
    if result[PIN] not in (base_commit.encode(), (base_commit + "\n").encode()):
        raise ValueError("Proposal does not identify the pinned base commit")
    for key in ("experiments.json", "ablation.json", CATALOG):
        if key in result:
            _report(result[key])
    return result


def reward(base_score: float, candidate_score: float, base_valid_rate: float,
           candidate_valid_rate: float) -> float:
    """Nonnegative gain on the same panel, with full validity required."""
    if not all(type(v) in (int, float) and 0 <= v <= 1
               for v in (base_score, candidate_score, base_valid_rate, candidate_valid_rate)):
        raise ValueError("Expected finite scores and validity rates in [0, 1]")
    if base_valid_rate != 1 or candidate_valid_rate != 1:
        return 0.0
    return max(0.0, candidate_score - base_score)
