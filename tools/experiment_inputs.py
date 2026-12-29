"""Prepare selected predictor sources for offline exploration, never as evaluator code."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from tools import pr_inputs, revisions

MAX_SOURCES = 8


def _key(value):
    if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", value):
        raise argparse.ArgumentTypeError("Use a full archived commit SHA or experiment ID")
    return value


def options(parser):
    parser.add_argument("--from-commit", dest="starts", type=_key, action="append", default=[],
                        metavar="SHA", help="Start from an archived predictor. Repeat to combine changes.")
    parser.add_argument("--reference-commit", dest="references_only", type=_key, action="append", default=[],
                        metavar="SHA", help="Read this archived predictor without applying it. Repeatable.")
    parser.add_argument("--reference-pr", dest="reference_prs", type=pr_inputs.selector, action="append",
                        default=[], metavar="N[@HEAD]", help="Read an open dev PR without applying it. "
                        "Repeatable. Pin with a full head SHA. Requires GitHub read access.")


def validate(starts, references, prs=()):
    keys = starts + references
    if (len(keys) + len(prs) > MAX_SOURCES or len(keys) != len(set(keys))
            or len({pr_inputs.selector(pr).split("@")[0] for pr in prs}) != len(prs)):
        raise ValueError(f"Choose up to {MAX_SOURCES} distinct predictor sources")
    for key in keys:
        _key(key)


def resolve(repo, base, starts, references, *, remote=None, prs=()):
    """Only the trusted host talks to the official archive. Never trust local tag names."""
    if not starts and not references and not prs:
        return None
    from tools import experiment_archive

    validate(starts, references, prs)
    records = [experiment_archive.fetch(repo, key, remote=remote) for key in starts + references]
    parents = [row["candidate_commit"] for row in records]
    validate(parents, [])
    combined = parents[:len(starts)]
    evidence = [{key: row["measurement"][key] for key in
                 ("status", "tier", "total_cases", "delta", "base_valid_rate", "candidate_valid_rate")
                 if key in row["measurement"]} for row in records]
    lineage = dict(start_commit=combined[0] if combined else base, parents=parents,
                   reported_measurements=evidence,
                   combined_commits=combined, parent_experiments=[row["id"] for row in records],
                   bases=[row["base_commit"] for row in records])
    if prs:
        lineage["reference_prs"] = pr_inputs.fetch(repo, base, prs, remote=remote, archived=parents)
    return lineage


def _read(root):
    return {path.relative_to(root).as_posix(): path.read_bytes()
            for path in (root / "submission").rglob("*") if path.is_file()}


def _merge_file(name, ours, base, theirs):
    if ours == base or ours == theirs:
        return theirs
    if theirs == base:
        return ours
    # A delete/edit or competing creations cannot be resolved by choosing the last writer.
    if None not in (ours, base, theirs):
        with TemporaryDirectory() as directory:
            for label, data in zip(("current", "base", "next"), (ours, base, theirs)):
                (Path(directory) / label).write_bytes(data)
            result = subprocess.run(
                ["git", "merge-file", "-p", "current", "base", "next"], cwd=directory,
                env={"PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1",
                     "GIT_CONFIG_GLOBAL": os.devnull}, stdin=subprocess.DEVNULL,
                capture_output=True, timeout=20)
            if result.returncode == 0:
                return result.stdout
    raise ValueError(f"Conflict in {name}. Keep one --from-commit and use --reference-commit "
                     "for the other inputs to resolve the conflict explicitly in Harbor.")


def combine(current, ancestor, incoming):
    out = {}
    for name in sorted(current.keys() | ancestor.keys() | incoming.keys()):
        data = _merge_file(name, current.get(name), ancestor.get(name), incoming.get(name))
        if data is not None:
            out[name] = data
    return out


def stage(repo, lineage, root):
    """Materialize selected submission files only. No Git, workflow, test or host files."""
    from evaluator.submission import freeze_submission

    seed = None
    snapshots = []
    with TemporaryDirectory() as tmp:
        temp = Path(tmp)
        if lineage.get("reference_prs"):
            pr_inputs.stage(repo, lineage["reference_prs"], root, temp)
        for index, (oid, parent) in enumerate(zip(lineage["parents"], lineage["bases"], strict=True)):
            target = root / oid
            revisions.snapshot(repo, oid, target)
            digest = freeze_submission(target / "submission", temp / ("checked-" + oid))
            snapshots.append(dict(commit=oid, submission_sha256=digest))
            if index >= len(lineage["combined_commits"]):
                continue
            incoming = _read(target)
            if seed is None:
                seed = incoming
            else:
                # Apply this experiment's own delta, never unrelated changes from its dev.
                origin = temp / ("origin-" + oid)
                revisions.snapshot(repo, parent, origin)
                seed = combine(seed, _read(origin), incoming)
        if seed is not None:
            for name, data in seed.items():
                path = root / "seed" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as stream:
                    stream.write(data)
            seed_digest = freeze_submission(root / "seed/submission", temp / "checked-seed")
        else:
            seed_digest = None
    info = dict(lineage, snapshots=snapshots, seed_submission_sha256=seed_digest)
    raw = (json.dumps(info, sort_keys=True, indent=2) + "\n").encode()
    (root / "selection.json").write_bytes(raw)
    return sha256(raw).hexdigest()
