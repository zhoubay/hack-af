"""Materialize exactly the submission and optional catalog stored in a Git commit."""
from __future__ import annotations

from pathlib import Path
import re
import subprocess

_DEVICE = re.compile(rb"(?:CON|NUL|AUX|PRN|COM[0-9]|LPT[0-9])(?:\..*)?", re.I)


def portable_component(name: bytes) -> bool:
    """Check a single Git path component before materializing or archiving it."""
    return bool(re.fullmatch(rb"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", name)
                and not name.endswith(b".") and not _DEVICE.fullmatch(name))


def _git(repo, *args):
    return subprocess.check_output(
        ["git", "--no-replace-objects", "-C", str(repo), *args],
        timeout=60, stdin=subprocess.DEVNULL)


def commit(repo: Path, revision: str) -> str:
    if not revision or revision.startswith("-"):
        raise ValueError("Provide a Git revision")
    oid = _git(repo, "rev-parse", "--verify", revision + "^{commit}").decode().strip()
    if not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", oid):
        raise ValueError("Unexpected Git object ID")
    return oid


def parents(repo: Path, oid: str) -> list[str]:
    # Read the actual object even when a shallow checkout hides its parents.
    header = _git(repo, "cat-file", "commit", oid).split(b"\n\n", 1)[0]
    return [line[7:].decode("ascii") for line in header.splitlines() if line.startswith(b"parent ")]


def catalog(repo: Path, oid: str, root: Path) -> dict:
    """Only an unchanged first-parent catalog may have stale source references."""
    from tools import rules
    index = rules.validate(root, allow_stale=True)
    if not index and rules.catalog_digest(root) is not None:
        line = parents(repo, oid)
        path = "rules/catalog.json"
        if not line or (_git(repo, "ls-tree", "-z", oid, "--", path)
                        != _git(repo, "ls-tree", "-z", line[0], "--", path)):
            raise ValueError("New or changed catalog contains stale annotations")
    return index


def snapshot(repo: Path, oid: str, target: Path) -> None:
    """No checkout, archive expansion, symlinks, filters or candidate scripts."""
    directory = _git(repo, "ls-tree", "-z", oid, "--", "rules")
    if directory and not directory.startswith(b"040000 tree "):
        raise ValueError("Expected a regular rules directory")
    tree = _git(repo, "ls-tree", "-r", "-l", "-z", oid, "--", "submission", "rules/catalog.json")
    entries = tree.rstrip(b"\0").split(b"\0")
    if not tree or len(entries) > 257:
        raise ValueError("Missing or oversized submission tree")
    target.mkdir()
    budget = 1 << 20
    for item in entries:
        meta, raw = item.split(b"\t", 1)
        mode, kind, blob, size = meta.split()
        if mode not in (b"100644", b"100755") or kind != b"blob":
            raise ValueError("Only regular files may appear in the submission and catalog")
        name = raw.decode("ascii")
        parts = name.split("/")
        if name == "rules/catalog.json":
            if int(size) > 256 << 10:
                raise ValueError("Catalog exceeds 256 KiB")
        else:
            if (parts[0] != "submission" or not 2 <= len(parts) <= 10
                    or not all(portable_component(p.encode()) for p in parts)):
                raise ValueError("Unsupported Git path")
            budget -= int(size)
            if budget < 0:
                raise ValueError("Submission exceeds 1 MiB")
        data = _git(repo, "cat-file", "blob", blob.decode("ascii"))
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)
