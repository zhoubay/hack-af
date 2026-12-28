"""Freeze one integrated revision for private contest intake without executing it."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "benchmark"), str(ROOT)]
from evaluator import package
from evaluator.cases import digest
from tools import lineage, revisions, rules


def _ref(repo: Path, ref: str) -> str:
    # Exact namespace lookup keeps a tag called "main" from overriding the branch.
    try:
        oid = revisions._git(repo, "show-ref", "--verify", "--hash", ref).decode().strip()
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"Missing or invalid Git ref {ref}") from exc
    return revisions.commit(repo, oid)  # Peel annotated tags.


def _main(repo: Path, name: str) -> str:
    if name in ("main", "refs/heads/main"):
        return _ref(repo, "refs/heads/main")
    if match := re.fullmatch(r"(?:refs/remotes/)?([A-Za-z0-9][A-Za-z0-9_.-]*)/main", name):
        return _ref(repo, f"refs/remotes/{match[1]}/main")
    raise ValueError("Use main or a trusted remote's main branch")


def _revision(repo: Path, name: str) -> str:
    if re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", name):
        if revisions.commit(repo, name) != name:
            raise ValueError("Expected the exact commit ID")
        return name
    tag = name.removeprefix("refs/tags/")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+/-]*", tag):
        raise ValueError("Provide a full commit ID or tag")
    return _ref(repo, "refs/tags/" + tag)


def export(repo: Path, revision: str, out: Path, main: str = "main") -> dict:
    """Make a reproducible ZIP and receipt from a full, trusted copy of main."""
    if out.exists() or out.is_symlink() or out.resolve().is_relative_to((repo / "submission").resolve()):
        raise ValueError("Choose a new output directory outside submission/")
    tip = _main(repo, main)
    oid = _revision(repo, revision)
    lineage.first_parent(repo, oid, tip)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent, prefix=".milestone-") as folder:
        source = Path(folder) / "snapshot"
        revisions.snapshot(repo, oid, source)
        rules.validate(source)
        bundle = Path(folder) / "handoff"
        packed = package.pack(source / "submission", bundle / "submission.zip")
        receipt = {"format": 1, "commit": oid,
                   "catalog_sha256": digest(source / "rules/catalog.json"), **packed}
        (bundle / "receipt.json").write_text(
            json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        bundle.rename(out)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--revision", required=True, help="Full commit ID or tag")
    parser.add_argument("--main", default="main", help="Trusted main or remote/main branch")
    parser.add_argument("--out", type=Path, required=True, help="New output directory")
    args = parser.parse_args()
    try:
        result = export(args.repo, args.revision, args.out, args.main)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
