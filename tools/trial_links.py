"""Host-generated Harbor references. GitHub records are discovery hints, never score evidence."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlencode
from uuid import UUID

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TASK = "zhoubay/hack-af-improve"
PROJECT = "zhoubay/hack-af"
MARKER = "<!-- hack-af-trial-v1 "
FIELDS = {"source", "task", "task_revision", "task_digest", "base_commit", "trial_id", "job_id"}


def identifier(value):
    try:
        parsed = UUID(str(value))
    except ValueError:
        raise ValueError("Expected a Harbor UUID") from None
    if not parsed.int or str(parsed) != value:
        raise ValueError("Expected a canonical Harbor UUID")
    return value


def validated(origin, base):
    if (not isinstance(origin, dict) or set(origin) != FIELDS or origin["task"] != TASK
            or origin["source"] not in ("hosted", "uploaded", "local")
            or origin["base_commit"] != base or not re.fullmatch("[0-9a-f]{40}", base)
            or not re.fullmatch("[0-9a-f]{64}", str(origin["task_digest"]))
            or type(origin["task_digest"]) is not str):
        raise ValueError("Invalid Harbor task or baseline")
    rev = origin["task_revision"]
    if origin["source"] == "local":
        if rev is not None:
            raise ValueError("Local execution does not establish a Hub revision")
    elif type(rev) is not int or rev < 1:
        raise ValueError("Invalid Harbor task revision")
    for key in ("trial_id", "job_id"):
        identifier(origin[key])
    return dict(origin)


def metadata(trial, name):
    """Only accept bounded, unlinked regular files in known trial locations."""
    from tools import improve_contract as contract

    def unique(items):
        data = dict(items)
        if len(data) != len(items):
            raise ValueError("Duplicate field in trial metadata")
        return data

    if name not in ("verifier/improvement.json", "result.json", "lock.json"):
        raise ValueError("Unexpected trial metadata path")
    flags = contract._read_flags() | os.O_DIRECTORY
    try:
        root = os.open(trial, flags)
        try:
            if "/" not in name:
                raw = contract._read(root, name, 4 << 20)
            else:
                verifier = os.open("verifier", flags, dir_fd=root)
                try:
                    raw = contract._read(verifier, "improvement.json", 4 << 20)
                finally:
                    os.close(verifier)
        finally:
            os.close(root)
        return json.loads(raw.decode("utf8"), object_pairs_hook=unique)
    except (OSError, ValueError, RecursionError):
        raise ValueError("Invalid or oversized trial metadata") from None


def original(data):
    return (data.get("source_trial") is None and not data.get("source_jobs")
            and not data.get("regrade") and not data.get("install_only"))


def local(trial, base, result):
    """A local lock describes a local run. Never construct a Hub link from it."""
    manifest = metadata(trial, "lock.json")
    if not all(original(row) for row in (manifest, result, result["config"])):
        raise ValueError("Expected an original local trial")
    lock = manifest["task"]
    if (result.get("task_name") != TASK or lock["name"] not in (TASK, TASK.split("/")[-1])
            or lock["type"] not in ("local", "package")):
        raise ValueError("Unexpected local Harbor task")
    return validated(dict(source="local", task=TASK, base_commit=base,
                          task_digest=lock["digest"].removeprefix("sha256:"), task_revision=None,
                          trial_id=result["id"], job_id=result["config"]["job_id"]), base)


def record(review):
    origin = validated(review["harbor"], review["base_commit"])
    candidate, patch = review["candidate_commit"], review["patch_sha256"]
    if not re.fullmatch("[0-9a-f]{40}", candidate) or not re.fullmatch("[0-9a-f]{64}", patch):
        raise ValueError("Invalid candidate or patch")
    return dict(origin, candidate_commit=candidate, patch_sha256=patch)


def markdown(review):
    if "harbor" not in review:
        return ""
    fields = record(review)
    job = fields["job_id"]
    hosted = fields["source"] != "local"
    revision = f"@{fields['task_revision']}" if hosted else " (local build)"
    lines = ["## Harbor experiment", "", f"- Execution  `{fields['source']}`",
             f"- Task  `{TASK}{revision}`",
             f"- Task digest  `sha256:{fields['task_digest']}`",
             f"- Job ID  `{job}`", f"- Trial ID  `{fields['trial_id']}`"]
    if hosted:
        lines.extend([f"- [Open the Harbor job](https://hub.harborframework.com/jobs/{job})",
                      "", "Harbor access is required. The host review determines eligibility."])
    lines.extend(["", MARKER + json.dumps(fields, sort_keys=True, separators=(",", ":")) + " -->"])
    return "\n".join(lines)


def parse(body, branch):
    """Accept only the narrow, versioned record for the candidate branch."""
    for line in (body or "").splitlines():
        if not line.startswith(MARKER) or not line.endswith(" -->") or len(line) > 1024:
            continue
        try:
            data = json.loads(line[len(MARKER):-4])
            if set(data) != FIELDS | {"candidate_commit", "patch_sha256"}:
                continue
            clean = record({**data, "harbor": {k: data[k] for k in FIELDS}})
        except (KeyError, TypeError, ValueError, RecursionError):
            continue
        if branch == "harbor/" + clean["candidate_commit"]:
            yield clean


def references(client, repo, pr):
    """Only use the PR opener's own follow-up records for repeated experiments."""
    branch = pr["head"]["ref"]
    yield from parse(pr["body"], branch)
    author = pr["user"]["login"].lower()
    for page in range(1, 11):
        path = f"repos/{repo}/issues/{pr['number']}/comments?per_page=100&page={page}"
        comments = client.api(path)
        if not isinstance(comments, list):
            raise ValueError("Cannot verify existing PR references")
        for comment in comments:
            if (comment.get("user") or {}).get("login", "").lower() == author:
                yield from parse(comment.get("body"), branch)
        if len(comments) < 100:
            return
    raise ValueError("Too many comments to verify the complete trial history")


def associate(client, repo, pr, login, review):
    """An explicit --auto-pr may attach a new run to a previously opened candidate."""
    if pr["user"]["login"].lower() != login.lower():
        raise ValueError("Only the original author may attach another trial")
    wanted = record(review)
    exists = False
    for found in references(client, repo, pr):
        if found["trial_id"] != wanted["trial_id"]:
            continue
        if found == wanted:
            exists = True
            continue
        # Harbor preserves the original job and trial IDs on upload. Keep
        # the local receipt, then add the first verified Hub reference once.
        if ({wanted["source"], found["source"]} != {"local", "uploaded"}
                or any(found[k] != wanted[k] for k in found if k not in ("source", "task_revision"))):
            raise ValueError("Conflicting trial record on the candidate PR")
        if wanted["source"] == "local":
            exists = True
    if exists:
        return
    body = markdown(review)
    saved = client.api(f"repos/{repo}/issues/{pr['number']}/comments", {"body": body})
    if saved.get("body") != body or saved["user"]["login"].lower() != login.lower():
        raise ValueError("Unconfirmed trial link. Check the PR before retrying.")


def lookup(client, *, trial_id=None, pr_number=None):
    if trial_id is not None:
        identifier(trial_id)
        query = f'repo:{PROJECT} is:pr in:body,comments "{trial_id}"'
        result = client.api("search/issues?" + urlencode({"q": query, "per_page": 100}))
        if result["incomplete_results"] or result["total_count"] != len(result["items"]):
            raise ValueError("Trial search incomplete. Use --pr to look up one PR.")
        numbers = [row["number"] for row in result["items"]]
    else:
        numbers = [pr_number]
    rows = []
    for number in numbers:
        if type(number) is not int or number <= 0:
            raise ValueError("Expected a positive PR number")
        pr = client.api(f"repos/{PROJECT}/pulls/{number}")
        if pr["number"] != number or pr["base"]["repo"]["full_name"].lower() != PROJECT:
            raise ValueError("Unexpected GitHub PR")
        for item in references(client, PROJECT, pr):
            if trial_id is None or item["trial_id"] == trial_id:
                row = dict(item, pull_request=f"https://github.com/{PROJECT}/pull/{number}")
                if item["source"] != "local":
                    row["job_url"] = "https://hub.harborframework.com/jobs/" + item["job_id"]
                if row not in rows:
                    rows.append(row)
    return rows


def main():
    from tools.improve_publish import GitHub, PublishError
    parser = argparse.ArgumentParser(prog="hack-af find-trial", description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument("--trial-id", type=identifier)
    options.add_argument("--pr", type=int)
    args = parser.parse_args()
    try:
        rows = lookup(GitHub(), trial_id=args.trial_id, pr_number=args.pr)
    except (KeyError, TypeError, AttributeError, ValueError, PublishError):
        parser.error("Cannot verify GitHub references. Check the PR number, search results and token access.")
    print(json.dumps({"verified_by_harbor": False, "references": rows}, indent=2))


if __name__ == "__main__":
    main()
