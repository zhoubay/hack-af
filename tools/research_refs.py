"""Explicit, host-approved citations for qualifying community PRs."""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re

from tools import attempts, improve_contract, revisions, trial_links
from tools.attempts import require


MARKER = "<!-- hack-af-research-v1 "
HEADING = "## Research references"
SLOT = ".session-references.json"
KINDS = ("uses", "replicates", "explains", "challenges")


def options(parser):
    parser.add_argument("--references", type=Path, metavar="FILE",
                        help="Preview a trusted host JSON list of research references for an automatic PR")
    parser.add_argument("--confirm-references", metavar="SHA256",
                        help="Confirm the exact reference preview for this task and baseline")


def validate(references):
    require(isinstance(references, list) and len(references) <= 8,
            "Supply a list of up to eight research references")
    seen = set()
    for ref in references:
        require(isinstance(ref, dict) and set(ref) == {"attempt_id", "kind", "reason"}
                and attempts.valid_id(ref["attempt_id"]) and ref["attempt_id"] not in seen
                and ref["kind"] in KINDS, "Expected distinct attempt IDs, a citation kind and a reason")
        attempts._line(ref["reason"])
        # Reasons appear as inline code and inside a single HTML comment.
        require("--" not in ref["reason"] and any(c.isalnum() for c in ref["reason"]),
                "Explain how you used each source in one plain-text line without double hyphens")
        seen.add(ref["attempt_id"])


def check(repo, task, base, references):
    """Apply the same first-parent and full ancestry visibility as offline history."""
    from tools import community

    validate(references)
    require(isinstance(task, str) and community.task_spec(task)["kind"] != "review"
            and improve_contract._oid(base), "Expected a publishable research task and baseline")
    line = set(revisions._git(repo, "rev-list", "--first-parent", base, "--").decode().splitlines())
    visible = set()
    for row in attempts.reviewed():
        if (row["task"] == task and row["base_commit"] in line
                and visible.issuperset(row["parent_attempts"])):
            visible.add(row["attempt_id"])
    require(all(r["attempt_id"] in visible for r in references),
            "Cite only earlier reviewed attempts visible on this task and baseline")


def sources(references):
    """Render links exclusively from pinned GitHub comment identities."""
    index = {row["attempt_id"]: row for row in attempts.reviewed()}
    links = []
    for ref in references:
        key = ref["attempt_id"]
        row = index.get(key, {})
        require({"issue", "comment", "contributor"}.issubset(row), "Missing archived source identity")
        issue, comment = attempts.number(row["issue"]), attempts.number(row["comment"])
        login = row["contributor"]
        require(isinstance(login, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}", login))
        url = f"https://github.com/{trial_links.PROJECT}/issues/{issue}#issuecomment-{comment}"
        links.append(f"- [{key}]({url}) by `{login}`")
    return "\n".join(["### Original records", "", *links]) if links else ""


def _preview(repo, task, base, references, run):
    check(repo, task, base, references)
    data = dict(project=trial_links.PROJECT, task=task, base_commit=base, run=run,
                references=references, sources=sources(references))
    return dict(data, status="preview", written=False, confirm=sha256(attempts.encode(data)).hexdigest())


def preview(repo, task, base, path, confirm, *, run=None):
    path = path.absolute()
    references = attempts.decode(attempts.read(path.parent, path.name))
    data = _preview(repo, task, base, references, run)
    if confirm is not None:
        require(confirm == data["confirm"], "References or destination changed. Preview again.")
    return data


def stage(directory, approval):
    """Freeze references after packing and before closing, under the session lock."""
    path = directory / SLOT
    if os.path.lexists(path):
        require(approval is not None and attempts.read(directory, SLOT) == attempts.encode(approval),
                "Retry finish with the same confirmed references")
    elif approval is not None:
        from tools import attempt_sharing
        attempt_sharing._create(path, attempts.encode(approval))


def session(repo, directory, task, base):
    # This file lives in the private host run directory, outside Harbor artifacts.
    if not os.path.lexists(directory / SLOT):
        return None
    raw = attempts.read(directory, SLOT)
    approved = attempts.decode(raw)
    require(isinstance(approved, dict) and "references" in approved)
    previewed = _preview(repo, task, base, approved["references"], directory.name)
    require(attempts.encode(previewed) == raw, "Confirmed references do not match this session")
    return previewed["references"]


def record(review, references):
    return dict(task=review["research_task"], base_commit=review["base_commit"],
                candidate_commit=review["candidate_commit"], patch_sha256=review["patch_sha256"],
                references=references)


def markdown(data):
    require(isinstance(data, dict)
            and set(data) == {"task", "base_commit", "candidate_commit", "patch_sha256", "references"}
            and isinstance(data["task"], str) and re.fullmatch(r"T[0-9]{3}", data["task"])
            and improve_contract._oid(data["base_commit"]) and improve_contract._oid(data["candidate_commit"])
            and data["base_commit"] != data["candidate_commit"]
            and isinstance(data["patch_sha256"], str) and re.fullmatch("[0-9a-f]{64}", data["patch_sha256"]),
            "Invalid research reference binding")
    validate(data["references"])
    lines = [HEADING, "", f"Prior work on `{data['task']}` pending attribution review.", ""]
    if not data["references"]:
        lines.append("The contributor reported no direct use of earlier attempts.")
    for ref in data["references"]:
        lines.append(f"- {ref['kind'].title()} `{ref['attempt_id']}` · `{ref['reason']}`")
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "\n".join([*lines, "", MARKER + payload + " -->"])


def parse(body):
    """The readable section must agree with exactly one canonical machine record."""
    require(isinstance(body, str) and len(body) <= 65536
            and body.count(MARKER) == 1 and body.splitlines().count(HEADING) == 1,
            "Missing or ambiguous research references")
    lines = body.splitlines()
    marker = next((line for line in lines if line.startswith(MARKER)), "")
    require(marker.endswith(" -->"), "Invalid research reference marker")
    data = attempts.decode(marker[len(MARKER):-4].encode())
    block = markdown(data).splitlines()
    end = lines.index(marker) + 1
    require(lines[end - len(block):end] == block, "Edited research references")
    return data


def section(data):
    """Derive every clickable source from the trusted archive."""
    return "\n\n".join(filter(None, [markdown(data), sources(data["references"])]))


def published(body):
    data = parse(body)
    normalized = body.replace("\r\n", "\n")
    require(section(data) in normalized and
            normalized.splitlines().count("### Original records") == int(bool(data["references"])),
            "The PR source links differ from the reviewed records")
    return data
