"""Optional two-file replay materials. Never fetch a candidate or trust its working tree."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import (attempt_archive, attempt_evidence, attempt_sharing, attempts, credit_review,
                   dev_branch, improve_contract, improve_review, revisions, rules)
from tools.attempts import require


ARCHIVE = ROOT / "records/artifacts"
# Pin the canonical manifest only after checking author consent and the actual diff.
# The manifest binds the author's exact report and the complete patch bytes.
REVIEWED = {}
PATCH = "changes.patch"
MANIFEST = "manifest.json"
MAX_PATCH = 8 << 20
IDENTITY = ("candidate_commit", "evaluation_tier", "patch_sha256")
# Reject obvious disclosures even in removed lines. Authors and maintainers
# must still review the diff, including any surrounding context.
SENSITIVE = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|sk-|xox[bpa]-)[\w-]{12,}"
    rb"|\bAKIA[A-Z0-9]{16}\b|\bbearer\s+[A-Za-z0-9._-]{10,}"
    rb"""|\b(?:password|passwd|api[_-]?key|access[_-]?token|secret)\s*["']?\s*[:=]\s*["']?[^\s'"]{6,}""",
    re.I)
_git = improve_review._git


def source(key, rows=None):
    require(attempts.valid_id(key), "Expected an attempt ID")
    records = attempts.reviewed() if rows is None else rows
    row = next((r for r in records if r["attempt_id"] == key), None)
    require(row is not None, "Review and pin the original attempt first")
    return row


def _manifest(row, patch):
    # No local paths, Trial IDs, notes, raw reports or bundle travel with the patch.
    report = {k: v for k, v in row.items() if k not in attempts.SOURCE}
    attempts.validate(report)
    e = credit_review._measured(report)
    require(0 < len(patch) <= MAX_PATCH and sha256(patch).hexdigest() == e["patch_sha256"],
            "Patch does not match this measured attempt")
    require(b"\0" not in patch and b"\nGIT binary patch\n" not in patch,
            "Only bounded text patches are accepted")
    patch.decode("utf-8")
    require(not SENSITIVE.search(patch), "Possible credential in patch. Do not share this package.")
    return dict(format=1, consent="archive-exact-patch", attempt_id=row["attempt_id"],
                attempt_sha256=sha256(attempts.encode(report)).hexdigest(),
                task=row["task"], base_commit=row["base_commit"], size=len(patch),
                **{k: e[k] for k in IDENTITY})


def _package(directory, row, pin=None):
    require(directory.resolve(strict=True) == directory and directory.is_dir(),
            "Expected an unlinked material directory")
    require({p.name for p in directory.iterdir()} == {MANIFEST, PATCH},
            "Provide only manifest.json and changes.patch")
    raw = attempts.read(directory, MANIFEST)
    digest = sha256(raw).hexdigest()
    require(pin is None or pin == digest, "Unreviewed material manifest")
    patch = attempts.read(directory, PATCH, limit=MAX_PATCH)
    require(raw == attempts.encode(_manifest(row, patch)), "Material manifest or report changed")
    return raw, digest, patch


def _write(directory, raw, patch):
    # Exclusive creation. An incomplete directory cannot pass inspection.
    directory.mkdir(mode=0o700)
    for name, data in ((PATCH, patch), (MANIFEST, raw)):
        with (directory / name).open("xb") as stream:
            stream.write(data)


def export(directory, row, state, confirm=None):
    record = attempt_sharing._draft(directory, row, state, False)
    patch = attempts.read(directory / "trial/review", PATCH, limit=MAX_PATCH)
    manifest = _manifest(record, patch)
    raw = attempts.encode(manifest)
    digest = sha256(raw).hexdigest()
    preview = dict(manifest=manifest, confirm=digest)
    if confirm is None:
        return dict(preview, status="preview", written=False, review_file=str(directory / "trial/review" / PATCH))
    require(confirm == digest, "Preview the exact completed report and patch before consenting")
    # Validate the scope of the patch locally before anyone else receives it.
    with TemporaryDirectory() as tmp:
        reconstruct(record, patch, Path(tmp))
    target = directory / record["attempt_id"]
    _write(target, raw, patch)
    return dict(preview, status="exported", directory=str(target), written=True)


def reconstruct(row, patch, temp):
    """Apply only to a disposable bare index, then rebuild the exact normal proposal."""
    base = row["base_commit"]
    repo = temp / "index.git"
    repo.mkdir()
    _git(repo, "init", "--quiet", "--bare", "--template=")
    _git(repo, "fetch", "--quiet", "--no-tags", str(ROOT), base)
    _git(repo, "update-ref", "refs/heads/dev", base)
    _git(repo, "read-tree", base)
    _git(repo, "apply", "--cached", "--whitespace=nowarn", "-", data=patch)
    tree = _git(repo, "write-tree").strip().decode()
    changes = _git(repo, "diff-tree", "--no-commit-id", "--no-renames", "-r", "-z",
                   "--name-status", base, tree, "--").rstrip(b"\0").split(b"\0")
    require(0 < len(changes) <= 2 * (2 * 256 + 33) and not len(changes) % 2)
    proposal = temp / "proposal"
    revisions.snapshot(repo, tree, proposal)
    for status, raw in zip(changes[::2], changes[1::2]):
        path = raw.decode("ascii")
        if path.startswith("submission/") or path == improve_contract.CATALOG:
            continue  # snapshot and collect enforce file types, paths and bounds
        require(status == b"A" and re.fullmatch(r"tests/test_[A-Za-z0-9_]+\.py", path),
                "Unexpected replay path or change to an existing test")
        entry = _git(repo, "ls-tree", "-l", tree, "--", path).split(b"\t")[0].split()
        require(entry[:2] == [b"100644", b"blob"] and int(entry[3]) <= 64 << 10,
                "Expected a small regular test file")
        (proposal / "tests").mkdir(exist_ok=True)
        (proposal / path).write_bytes(_git(repo, "cat-file", "blob", entry[2].decode()))
    # Packaging metadata is deliberately regenerated. It never becomes a Git change.
    (proposal / improve_contract.PIN).write_text(base + "\n")
    (proposal / "proposal.md").write_text("Independent replay of an archived change.\n")
    for name in ("experiments.json", "ablation.json"):
        (proposal / name).write_bytes(attempts.encode({"replay_of": row["attempt_id"]}))
    files = improve_contract.collect(proposal, base)
    original = temp / "original"
    revisions.snapshot(repo, base, original)
    rules.diff(original, proposal)
    work = temp / "canonical.git"
    candidate, _ = improve_review._candidate(repo, base, files, work, include_engineering=True)
    require(candidate == row["evidence"]["candidate_commit"]
            and improve_review.patch_bytes(work, base, candidate) == patch,
            "Reconstructed candidate or canonical patch differs from the attempt")
    return repo, proposal


def _verify(row, patch, line):
    require(row["base_commit"] in line, "Missing baseline on the trusted dev first-parent history")
    with TemporaryDirectory() as tmp:
        reconstruct(row, patch, Path(tmp))


def stage(key, directory, line, accept=None):
    row = source(key)
    require(key not in REVIEWED, "Materials already pinned")
    raw, digest, patch = _package(directory.absolute(), row)
    _verify(row, patch, line)
    preview = dict(attempt_id=key, manifest=attempts.decode(raw), sha256=digest)
    if accept is None:
        return dict(preview, status="preview")
    require(accept == digest, "Material preview changed")
    require(ARCHIVE.resolve(strict=True) == ARCHIVE, "Unexpected material archive link")
    _write(ARCHIVE / key, raw, patch)
    return dict(preview, status="staged", pin={key: digest})


def _pinned(row):
    key = row["attempt_id"]
    require(key in REVIEWED and isinstance(REVIEWED[key], str), "No reviewed materials for this attempt")
    return _package(ARCHIVE / key, row, REVIEWED[key])


def check(rows, line):
    require(ARCHIVE.resolve(strict=True) == ARCHIVE and ARCHIVE.is_dir(), "Unexpected material archive")
    require({p.name for p in ARCHIVE.iterdir()} - {"README.md"} == set(REVIEWED),
            "Review all materials and pins")
    for key in REVIEWED:
        row = source(key, rows)
        _, _, patch = _pinned(row)
        if line is not None:
            _verify(row, patch, line)


def compare(row, task, base, evidence):
    """Exact aggregate agreement is descriptive. Only reviewed identities can earn credit."""
    expected = row["evidence"]
    require(task == row["task"] and base == row["base_commit"]
            and evidence["trial_id"] != expected["trial_id"]
            and all(evidence[k] == expected[k] for k in IDENTITY),
            "Expected a fresh Trial of the same task, base, change and tier")
    return all(evidence[k] == expected[k] for k in (*attempt_evidence.METRICS, "result"))


def inspect(key, line, *, run=False):
    row = source(key)
    require(row["base_commit"] in line, "Unknown development baseline")
    raw, digest, patch = _pinned(row)
    with TemporaryDirectory() as tmp:
        repo, proposal = reconstruct(row, patch, Path(tmp))
        if run:
            from tools import replay_run
            return replay_run.run(row, repo, proposal)
    return dict(status="materials_verified", manifest=attempts.decode(raw), sha256=digest,
                scored=False, credit_awarded=False)


def main():
    parser = argparse.ArgumentParser(prog="hack-af replay", description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name, help_text in (("stage", "Preview or stage an author-approved directory"),
                            ("inspect", "Verify pinned materials offline, without scoring"),
                            ("run", "Launch one local Harbor Oracle trial and compare in Docker")):
        p = sub.add_parser(name, help=help_text, allow_abbrev=False)
        p.add_argument("attempt_id")
        p.add_argument("--branch", default=dev_branch.DEFAULT, help="Trusted origin/dev or upstream/dev")
        if name == "stage":
            p.add_argument("--from-dir", type=Path, required=True)
            p.add_argument("--accept-sha256")
    args = parser.parse_args()
    try:
        line = attempt_archive._baseline(args.branch)
        if args.action == "stage":
            result = stage(args.attempt_id, args.from_dir, line, args.accept_sha256)
        else:
            result = inspect(args.attempt_id, line, run=args.action == "run")
    except (ValueError, OSError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
