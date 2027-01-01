"""Build an offline, oracle-only sponsored comparison from pinned Git objects."""
from __future__ import annotations

from pathlib import Path
import re
from tempfile import TemporaryDirectory

from tools import dev_branch, revisions, tiers
from tools.improve_contract import _oid
from tools.improve_review import _git


VERIFIER_TIMEOUT = {"quick": 600, "full": 1200}
DEV = dev_branch.ref(dev_branch.DEFAULT)


def _tree(repo, oid):
    """Read one level of metadata only, including empty trees and links."""
    entries = {}
    for record in _git(repo, "ls-tree", "-z", "-l", oid).split(b"\0"):
        if record:
            meta, name = record.split(b"\t", 1)
            mode, kind, obj, size = meta.split()
            if name in entries or b"/" in name:
                raise ValueError("Invalid Git tree")
            entries[name] = mode, kind, obj.decode("ascii"), size
    return entries


def _dir(repo, entry):
    if entry is None:
        return {}
    if entry[:2] != (b"040000", b"tree"):
        raise ValueError("Expected a regular Git directory")
    return _tree(repo, entry[2])


def _scope(repo, base, candidate):
    old, new = _tree(repo, base), _tree(repo, candidate)
    if old.get(b"submission") == new.get(b"submission"):
        raise ValueError("Change submission/ before requesting a comparison")
    before = _dir(repo, old.pop(b"rules", None))
    after = _dir(repo, new.pop(b"rules", None))
    before.pop(b"catalog.json", None)
    catalog = after.pop(b"catalog.json", None)
    if before != after or (catalog and (catalog[:2] != (b"100644", b"blob")
                                        or int(catalog[3]) > 256 << 10)):
        raise ValueError("Only a regular rules/catalog.json may change under rules/")
    existing = _dir(repo, old.pop(b"tests", None))
    proposed = _dir(repo, new.pop(b"tests", None))
    taken = {name.lower() for name in existing}
    if not existing.items() <= proposed.items() or len(proposed) > len(existing) + 32:
        raise ValueError("Only up to 32 new standalone tests may be added")
    for name in proposed.keys() - existing.keys():
        mode, kind, _, size = proposed[name]
        if (not re.fullmatch(rb"test_[A-Za-z0-9_]{1,120}\.py", name)
                or name.lower() in taken or (mode, kind) != (b"100644", b"blob")
                or int(size) > 64 << 10):
            raise ValueError("Expected a new standalone tests/test_*.py file")
        taken.add(name.lower())
    old.pop(b"submission", None)
    root = new.pop(b"submission", None)
    if old != new:
        raise ValueError("Only submission/, rules/catalog.json and new tests may change")
    return root


def validate(repo: Path, base: str, candidate: str) -> dict[str, tuple[str, int]]:
    """Portable plan check. Never check out files or read the candidate blobs."""
    for oid in (base, candidate):
        if not _oid(oid) or _git(repo, "cat-file", "-t", oid).strip() != b"commit":
            raise ValueError("Expected full commit IDs")
    if _git(repo, "merge-base", base, candidate).strip() != base.encode():
        raise ValueError("Update the candidate to include the current dev commit")
    return validate_program(repo, _scope(repo, base, candidate))


def validate_program(repo, root):
    """Apply the same Quick program limits after verifying the surrounding diff."""
    from benchmark.evaluator.submission import MAX_BYTES, MAX_DEPTH, MAX_ENTRIES

    files = {}
    remaining, budget = MAX_ENTRIES, MAX_BYTES

    def visit(entry, prefix, depth):
        nonlocal remaining, budget
        children = _dir(repo, entry)
        remaining -= len(children)
        if not children or remaining < 0 or depth > MAX_DEPTH:
            raise ValueError("Missing, empty or oversized submission tree")
        seen = set()
        for name, child in children.items():
            if not revisions.portable_component(name) or name.lower() in seen:
                raise ValueError("Unsupported or ambiguous submission path")
            seen.add(name.lower())
            path = prefix + name.decode("ascii")
            mode, kind, oid, size = child
            if kind == b"tree":
                visit(child, path + "/", depth + 1)
                continue
            if (mode not in (b"100644", b"100755") or kind != b"blob"
                    or not (path == "RULES.md" or path.endswith((".py", ".json")))):
                raise ValueError("Expected regular Python, JSON or RULES.md files")
            budget -= int(size)
            if budget < 0:
                raise ValueError("Submission exceeds 1 MiB")
            files[path] = oid, int(size)

    visit(root, "", 1)
    if not {"predict.py", "RULES.md"} <= files.keys():
        raise ValueError("Missing required submission files")
    return files


# Harbor uploads solution/ after building the image. No candidate file enters
# the build context, the oracle's import path or the separate verifier tools.
_ORACLE = b"""#!/bin/sh
set -eu
cp -R "$(dirname "$0")/proposal/." /app/proposal/
"""


def task_name(tier):
    if tier not in VERIFIER_TIMEOUT:
        raise ValueError("Expected a quick or full comparison")
    return f"zhoubay/hack-af-{tier}"


def _config(base, candidate, digest, tier="quick"):
    return f"""schema_version = "1.4"
artifacts = ["/app/proposal"]

[task]
name = "{task_name(tier)}"
version = "0.1.0-g{candidate}"
description = "Compare a pinned predictor with dev on {tiers.SIZES[tier]} public cases."

[metadata]
base_commit = "{base}"
candidate_commit = "{candidate}"
candidate_submission_sha256 = "{digest}"

[agent]
user = "contestant"
timeout_sec = 120

[environment]
network_mode = "no-network"
cpus = 2
memory_mb = 4096
storage_mb = 10240
build_timeout_sec = 600

[verifier]
environment_mode = "separate"
user = "root"
timeout_sec = {VERIFIER_TIMEOUT[tier]}

[verifier.environment]
network_mode = "no-network"
cpus = 2
memory_mb = 4096
build_timeout_sec = 600
""".encode("ascii")


def build(repo: Path, base: str, candidate: str, out: Path, *, tier="quick") -> dict:
    """Use the trusted generator checkout and origin/dev. Never load a candidate module."""
    from benchmark.evaluator.submission import freeze_submission
    from tools import improve_task, replay
    from tools.improve_contract import collect

    if tier not in VERIFIER_TIMEOUT:
        raise ValueError("Expected a quick or full comparison")
    if out.exists() or out.is_symlink() or out.resolve().is_relative_to((repo / "submission").resolve()):
        raise ValueError("Choose a new output directory outside submission/")
    if (not _oid(base) or _git(repo, "show-ref", "--verify", "--hash", DEV).strip() != base.encode()
            or _git(repo, "rev-parse", "--is-shallow-repository").strip() != b"false"):
        raise ValueError("Use the current origin/dev commit in a full trusted clone")
    files = validate(repo, base, candidate)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent, prefix=".cloud-") as tmp:
        raw = Path(tmp) / "input"
        for path, (oid, size) in files.items():
            data = _git(repo, "cat-file", "blob", oid)
            if len(data) != size or replay.SENSITIVE.search(data):
                raise ValueError("Unexpected or potentially sensitive submission content")
            improve_task._write(raw / path, data)
        task = Path(tmp) / "task"
        proposal = task / "solution/proposal"
        frozen = Path(tmp) / "checked"
        try:
            digest = freeze_submission(raw, frozen)
        except ValueError:
            # Static parser diagnostics can include arbitrary contributor text.
            raise ValueError("Candidate failed the submission audit") from None
        pin = improve_task.build(repo, base, task, tier=tier)
        if pin["seed"] != 42 or pin["submission_sha256"] == digest:
            raise ValueError("Expected a changed predictor on the pinned development panel")
        proposal.mkdir()
        proposal.chmod(0o755)
        frozen.rename(proposal / "submission")
        improve_task._write(proposal / "base_commit.txt", (base + "\n").encode())
        improve_task._write(proposal / "proposal.md", f"Public {tier} comparison only.\n".encode())
        improve_task._write(proposal / "experiments.json", f'{{"tier":"{tier}"}}\n'.encode())
        improve_task._write(proposal / "ablation.json", b'{"performed":false}\n')
        collect(proposal, base)
        (task / "solution/solve.sh").write_bytes(_ORACLE)
        (task / "task.toml").write_bytes(_config(base, candidate, digest, tier))
        (task / "instruction.md").write_bytes(
            b"Use the oracle to transfer the fixed proposal for separate verification.\n")
        if _git(repo, "show-ref", "--verify", "--hash", DEV).strip() != base.encode():
            raise ValueError("Trusted dev moved during task generation")
        task.rename(out)
    return dict(base_commit=base, candidate_commit=candidate, submission_sha256=digest,
                base_submission_sha256=pin["submission_sha256"], tier=pin["tier"],
                limit=pin["limit"], seed=pin["seed"], development_sha256=pin["development_sha256"])
