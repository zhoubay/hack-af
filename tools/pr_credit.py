"""Reviewed PR references. Only the maintainer's staging command contacts GitHub."""
from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from pathlib import Path
import re

from tools import attempt_evidence, attempts, community, dev_branch, improve_publish, research_refs
from tools.attempts import number, require

ARCHIVE = Path(__file__).resolve().parents[1] / "records/credits/prs"
# Pins bind the PR author, original candidate, references and reviewed attribution.
REVIEWED = {}


def _validate(row, index):
    fields = {
        "format", "pr", "author_id", "contributor", "created_at", "task", "base_commit",
        "candidate_commit", "patch_sha256", "references", "proposal"
    }
    require(isinstance(row, dict) and row.keys() in (fields, fields | {"experiment_commit"})
            and type(row["format"]) is int and row["format"] == 1, "Unexpected PR credit fields")
    if "experiment_commit" in row:
        require(isinstance(row["experiment_commit"], str)
                and re.fullmatch("[a-f0-9]{40}", row["experiment_commit"])
                and row["experiment_commit"] not in (row["base_commit"], row["candidate_commit"]),
                "Expected a distinct experiment commit")
    number(row["pr"])
    number(row["author_id"])
    require(isinstance(row["contributor"], str) and re.fullmatch(
        "[a-zA-Z0-9][a-zA-Z0-9-]{0,38}", row["contributor"]), "Invalid GitHub author")
    stamp = row["created_at"]
    require(isinstance(stamp, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z", stamp))
    datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
    for field, length in (("base_commit", 40), ("candidate_commit", 40), ("patch_sha256", 64)):
        require(isinstance(row[field], str) and re.fullmatch(f"[0-9a-f]{{{length}}}", row[field]))
    require(row["base_commit"] != row["candidate_commit"]
            and community.task_spec(row["task"])["kind"] != "review", "Expected a rule change")
    require(row["patch_sha256"] != attempt_evidence.EMPTY_PATCH, "Missing proposed change")
    proposal = row["proposal"]
    if proposal is not None:
        require(isinstance(proposal, dict) and set(proposal) == {"proposal", "reason"}
                and isinstance(proposal["proposal"], str)
                and re.fullmatch(r"Q[0-9]{3,9}", proposal["proposal"]), "Expected a reviewed proposal ID")
        attempts._line(proposal["reason"])
    research_refs.validate(row["references"])
    require(proposal or row["references"], "No reviewed proposal or direct citation to credit")
    for ref in row["references"]:
        target = index.get(ref["attempt_id"])
        require(target and target["task"] == row["task"] and target["created_at"] < stamp,
                "Expected earlier reviewed sources on the PR task")
        if proposal:
            require(target["evidence"].get("patch_sha256") != row["patch_sha256"],
                    "Reusing a cited patch is not a new proposal")


def reviewed(rows, *, check_files=False):
    index = {r["attempt_id"]: r for r in rows}
    if check_files:
        require(ARCHIVE.resolve(strict=True) == ARCHIVE and ARCHIVE.is_dir()
                and {p.name for p in ARCHIVE.iterdir()} - {"README.md"}
                == {f"{number(pr)}.json" for pr in REVIEWED}, "Check PR credit files and pins")
    result = []
    candidates = set()
    for pr, digest in sorted(REVIEWED.items()):
        raw = attempts.read(ARCHIVE, f"{number(pr)}.json")
        require(sha256(raw).hexdigest() == digest, "Unreviewed PR credit")
        row = attempts.decode(raw)
        _validate(row, index)
        require(row["pr"] == pr and raw == attempts.encode(row) and row["candidate_commit"] not in candidates,
                "Inconsistent PR or duplicate candidate")
        candidates.add(row["candidate_commit"])
        result.append(row)
    return result


def source(client, pr_number, proposal, commits):
    """Read the current PR head. Never trust an attribution embedded by its author."""
    number(pr_number)
    project = community.PROJECT
    pr = client.api(f"repos/{project}/pulls/{pr_number}")
    require(number(pr["number"]) == pr_number
            and pr["base"]["repo"]["full_name"].lower() == project
            and pr["base"]["ref"] == dev_branch.TARGET, "PR repository or target mismatch")
    data = research_refs.published(pr["body"])
    row = dict(data, format=1, pr=pr_number, author_id=pr["user"]["id"],
               contributor=pr["user"]["login"], created_at=pr["created_at"],
               proposal=proposal)
    index = {r["attempt_id"]: r for r in attempts.reviewed()}
    _validate(row, index)
    require(pr["head"]["ref"] == "harbor/" + row["candidate_commit"], "PR candidate changed")
    head = pr["head"]["sha"]
    if pr["body"].startswith("Archive [experiment "):
        # Previously the branch tip was the reviewed candidate itself. A round
        # archive has its own immutable head. Bind both IDs in the staged pin.
        require(head != row["candidate_commit"], "Expected an archive PR")
        repo = pr["head"]["repo"]["full_name"]
        require(re.fullmatch(improve_publish._LOGIN + "/hack-af", repo), "Unexpected source repository")
        identifier, round_number = improve_publish.archive_identity(client, repo, head, row)
        require(pr["body"].splitlines()[0] == improve_publish.archive_line(repo, head, identifier, round_number),
                "PR archive changed")
        row["experiment_commit"] = head
    else:
        require(head == row["candidate_commit"], "PR candidate changed")
    require(row["base_commit"] in commits, "Unknown development baseline")
    visible = set(commits[:commits.index(row["base_commit"]) + 1])
    eligible = set()
    for key, record in index.items():
        if record["base_commit"] in visible and eligible.issuperset(record["parent_attempts"]):
            eligible.add(key)
    require(all(ref["attempt_id"] in eligible for ref in row["references"]),
            "An earlier source is unavailable at this PR baseline")
    return row
