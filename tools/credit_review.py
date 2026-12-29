"""Validate maintainer decisions on archived attempts, without publishing anything."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import attempt_evidence, attempts, community, research_refs, revisions
from tools.attempts import require


ARCHIVE = ROOT / "records/credits/reviews"
# Each pin covers the review and the exact source attempt it annotates.
REVIEWED = {}
ROLES = {"rule_proposal": {"proposal"}, "independent_replication": {"target", "outcome"},
         "valuable_negative": set(), "audit_finding": {"finding"}}
EVALUATOR_INPUTS = ("benchmark", "tools/compare.py", "tools/paired.py", "tools/tiers.py")
INPUTS = ("submission", "rules/catalog.json", *EVALUATOR_INPUTS)


def _template(row):
    return dict(attempt_id=row["attempt_id"], attempt_sha256=sha256(attempts.encode(row)).hexdigest(),
                roles=[], references=[])


def _source(commit):
    # Adding a handoff to dev may move the baseline without changing the experiment.
    # Read Git IDs from the trusted clone, never a caller's --repo or a working tree.
    try:
        tree = revisions._git(ROOT, "ls-tree", "-z", commit, "--", *INPUTS)
    except (OSError, subprocess.SubprocessError):
        raise ValueError("Use a full trusted checkout to compare replication baselines") from None
    # The index can be absent. Keep every other input mandatory, and compare
    # the full tree (including the optional catalog when present) as before.
    count = tree.count(b"\0")
    require(count == len(INPUTS) or count == len(INPUTS) - 1 and b"\trules/catalog.json\0" not in tree,
            "Incomplete replication baseline")
    return tree


def _measured(row):
    e = row["evidence"]
    require(e.get("result") in ("improved", "no_improvement")
            and e["patch_sha256"] != attempt_evidence.EMPTY_PATCH,
            "Expected a valid measurement of a nonempty change")
    return e


def _role_keys(role, row, refs, index):
    """Return the reviewer's stable work ID and any objective duplicate checks."""
    name = role["role"]
    if name == "audit_finding":
        require(isinstance(role["finding"], str) and re.fullmatch("F[0-9]{3,9}", role["finding"]),
                "Assign a stable finding ID such as F001")
        require((row.get("kind") == "static_review" and row["status"] == "observation")
                or (community.task_spec(row["task"])["kind"] == "review"
                    and row["evidence"].get("result") == "no_improvement"),
                "Confirm a source observation or a completed audit session")
        return [role["finding"]]

    e = _measured(row)
    patch = e["patch_sha256"]
    if name == "rule_proposal":
        require(isinstance(role["proposal"], str) and re.fullmatch("Q[0-9]{3,9}", role["proposal"]),
                "Assign a stable proposal ID such as Q001")
        require(all(index[parent]["evidence"].get("patch_sha256") != patch
                    for parent in row["parent_attempts"]),
                "Reusing a parent's patch is not a new proposal")
        return [role["proposal"], patch]
    if name == "valuable_negative":
        require(e["delta"] < 0, "Expected a measured decline")
        return [(row["base_commit"], patch, e["evaluation_tier"])]

    target = role["target"]
    require(attempts.valid_id(target) and refs.get(target) == "replicates"
            and role["outcome"] in ("confirmed", "not_confirmed"),
            "Identify a reviewed replication target and outcome")
    prior = index[target]
    first = _measured(prior)
    require(prior["author_id"] != row["author_id"] and first["trial_id"] != e["trial_id"],
            "Independent replication requires a different contributor and trial")
    require(first["patch_sha256"] == patch and first["evaluation_tier"] == e["evaluation_tier"]
            and (prior["base_commit"] == row["base_commit"]
                 or _source(prior["base_commit"]) == _source(row["base_commit"])),
            "Replication must match the original change, tier and baseline inputs")
    return [target]


def _validate(data, row, index, seen):
    template = _template(row)
    require(isinstance(data, dict) and set(data) == set(template)
            and data["attempt_id"] == row["attempt_id"]
            and data["attempt_sha256"] == template["attempt_sha256"],
            "Credit review must match the archived attempt and its digest")
    roles, references = data["roles"], data["references"]
    require(isinstance(roles, list) and isinstance(references, list) and (roles or references),
            "Review at least one role or direct citation")
    if references:
        research_refs.validate(references)
    refs = {ref["attempt_id"]: ref["kind"] for ref in references}
    require(set(refs).issubset(row["parent_attempts"]), "Only review citations of this attempt's direct parents")
    for role in roles:
        require(isinstance(role, dict) and isinstance(role.get("role"), str) and role["role"] in ROLES
                and set(role) == {"role", "reason"} | ROLES[role["role"]], "Unexpected credit role or fields")
        attempts._line(role["reason"])
        require(any(c.isalnum() for c in role["reason"]), "Describe the evidence for this role")
        for key in _role_keys(role, row, refs, index):
            identity = (row["author_id"], role["role"], key)
            require(identity not in seen, "Duplicate recognition for the same contributor and work")
            seen.add(identity)
    require(len({role["role"] for role in roles}) == len(roles), "Use each role once per attempt")
    return dict(roles=roles, references=references)


def _load(rows, preview_id=None):
    # rows comes from attempts.reviewed(), including complete, sorted parentage.
    index = {row["attempt_id"]: row for row in rows}
    annotations, seen, preview_pin = {}, set(), {}
    keys = set(REVIEWED)
    if preview_id is not None:
        keys.add(preview_id)
    for key in sorted(keys):
        require(attempts.valid_id(key) and key in index, "Expected a reviewed attempt ID")
        raw = attempts.read(ARCHIVE, key + ".json")
        digest = sha256(raw).hexdigest()
        if key == preview_id:
            preview_pin[key] = digest
        else:
            require(REVIEWED[key] == digest, "Unreviewed credit annotation")
        annotations[key] = _validate(attempts.decode(raw), index[key], index, seen)
    return annotations, preview_pin


def reviewed(rows, *, check_files=False):
    """Only project pinned decisions for the complete trusted attempt archive."""
    if check_files:
        require(ARCHIVE.resolve(strict=True) == ARCHIVE and ARCHIVE.is_dir(), "Unexpected review directory")
        names = {path.name for path in ARCHIVE.iterdir()} - {"README.md"}
        require(names == {key + ".json" for key in REVIEWED}, "Check all credit reviews and their pins")
    return _load(rows)[0]


def preview(attempt_id):
    require(attempts.valid_id(attempt_id), "Expected an attempt ID")
    annotations, pin = _load(attempts.reviewed(), preview_id=attempt_id)
    return dict(attempt_id=attempt_id, review=annotations[attempt_id], pin=pin)


def check(rows):
    return dict(status="checked", reviews=len(reviewed(rows, check_files=True)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("check", help="Verify all review files and pins")
    sub.add_parser("template", help="Print a blank decision bound to one source").add_argument("attempt_id")
    sub.add_parser("preview", help="Check one review and print its proposed pin").add_argument("attempt_id")
    args = parser.parse_args()
    try:
        if args.action == "check":
            result = check(attempts.reviewed())
        elif args.action == "preview":
            result = preview(args.attempt_id)
        else:
            index = {r["attempt_id"]: r for r in attempts.reviewed()}
            require(args.attempt_id in index, "Expected a reviewed attempt ID")
            result = _template(index[args.attempt_id])
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
