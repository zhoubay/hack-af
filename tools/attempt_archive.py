"""Maintainer review of research handoffs. All GitHub operations are read-only."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import (attempts, community, credits, dev_branch, improve_publish, pr_credit,
                   revisions, static_review, trial_links)
from tools.attempts import require


def _baseline(branch):
    ref = dev_branch.ref(branch, for_pr=True)
    return revisions._git(ROOT, "rev-list", "--first-parent", "--reverse", ref, "--").decode().splitlines()


def check(branch=None):
    folder = attempts.ARCHIVE
    require(folder.resolve(strict=True) == folder and folder.is_dir(), "Unexpected archive directory")
    names = {path.name for path in folder.iterdir()} - {"README.md"}
    require(names == {key + ".json" for key in attempts.REVIEWED},
            "Review every archive file and its digest, including missing pins")
    records = attempts.reviewed()
    line = _baseline(branch) if branch else None
    if branch:
        require(all(item["base_commit"] in line for item in records), "Unknown development baseline")
        for item in records:
            if item.get("kind") == "static_review":
                static_review.verify_sources(ROOT, item)
    credits.build(list(line) if line is not None else None, rows=records, check=True)
    from tools import replay
    replay.check(records, line)
    return {"status": "checked", "attempts": len(records)}


def preview(task, text, *, branch=dev_branch.DEFAULT):
    """Optional local lint for a web draft. There is no GitHub identity until it is posted."""
    row = static_review.parse(text, task)
    require(row["base_commit"] in _baseline(branch), "Unknown development baseline")
    static_review.verify_sources(ROOT, row)
    parents = {item["attempt_id"] for item in attempts.reviewed() if item["task"] == task}
    require(parents.issuperset(row["parent_attempts"]), "Cite earlier reviewed work on this task")
    return dict(status="preview", record=row, required_title=community.issue_title(task), written=False)


def _verify_pr(client, record):
    e = record["evidence"]
    if "pr" not in e:
        return
    project = community.PROJECT
    # A missing citation invalidates this report. Other API failures must stop the scan.
    pr = client.api(f"repos/{project}/pulls/{e['pr']}", missing=True)
    require(pr is not None, "Referenced PR not found")
    require(pr["number"] == e["pr"] and pr["base"]["repo"]["full_name"].lower() == project
            and pr["base"]["ref"] == dev_branch.TARGET and pr["user"]["id"] == record["author_id"],
            "PR author or target mismatch")
    # An original PR head can move later. Check the original versioned trial reference.
    require(any(ref["source"] == "local" and ref["base_commit"] == record["base_commit"]
                and all(ref[k] == e[k] for k in ("trial_id", "task_digest", "candidate_commit", "patch_sha256"))
                for ref in trial_links.references(client, project, pr)),
            "Missing matching trial reference on the attributed PR")


def stage(client, task, issue, comment, *, branch=dev_branch.DEFAULT, accept_sha256=None):
    title = community.issue_title(task)
    attempts.number(issue)
    attempts.number(comment)
    target = client.api(f"{community.ISSUES}/{issue}")
    require(community._research_title(target) == title and target["number"] == issue,
            "Expected an owner research issue for the selected task")
    response = client.api(f"{community.ISSUES}/comments/{comment}")
    row = attempts.from_comment(response, task, issue)
    require(row and row["comment"] == comment, "Missing, edited or mismatched research comment")
    require(row["base_commit"] in _baseline(branch), "Unknown development baseline")
    attempts.ordered([*attempts.reviewed(), row])
    if row.get("kind") == "static_review":
        static_review.verify_sources(ROOT, row)
    else:
        _verify_pr(client, row)
    return _stage(row, attempts.ARCHIVE, row["attempt_id"], accept_sha256)


def stage_pr(client, pr, *, branch=dev_branch.DEFAULT, proposal=None, accept_sha256=None):
    row = pr_credit.source(client, pr, proposal, _baseline(branch))
    return _stage(row, pr_credit.ARCHIVE, pr, accept_sha256)


def _stage(row, directory, key, accept_sha256):
    data = attempts.encode(row)
    digest = sha256(data).hexdigest()
    name = f"{key}.json"
    if accept_sha256 is None:
        return dict(status="pending_review", record=row, sha256=digest, written=False)
    require(accept_sha256 == digest, "Source changed. Repeat review.")
    require(directory.resolve(strict=True) == directory, "Unexpected archive directory")
    path = directory / name
    if os.path.lexists(path):
        require(attempts.read(directory, name) == data, "Different archive file already exists")
        written = False
    else:
        with path.open("xb") as stream:
            stream.write(data)
        written = True
    folder = "records/attempts/" if directory == attempts.ARCHIVE else f"records/credits/{directory.name}/"
    return dict(status="pending_pin", file=folder + name, written=written, pin={key: digest})


def main():
    parser = argparse.ArgumentParser(prog="hack-af attempts", description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    verify = subs.add_parser("check", allow_abbrev=False, help="Verify the complete local archive")
    verify.add_argument("--branch", help="Also check against the local first-parent history of remote/dev")
    review = subs.add_parser("preview", allow_abbrev=False, help="Check a browser review on stdin without posting")
    review.add_argument("task")
    review.add_argument("--file", type=Path, help="Read a UTF-8 draft from this file instead of stdin")
    review.add_argument("--branch", default=dev_branch.DEFAULT)
    prepare = subs.add_parser("stage", allow_abbrev=False, help="Read one source comment for manual review")
    prepare.add_argument("task")
    prepare.add_argument("--issue", required=True, type=int)
    prepare.add_argument("--comment", required=True, type=int)
    prepare.add_argument("--branch", default=dev_branch.DEFAULT)
    prepare.add_argument("--accept-sha256", help="Write the reviewed file locally, pending a separate pin and PR")
    link = subs.add_parser("stage-pr", allow_abbrev=False, help="Review research references in a rule PR")
    link.add_argument("--pr", type=int, required=True)
    link.add_argument("--branch", default=dev_branch.DEFAULT)
    link.add_argument("--proposal", help="Optional reviewed proposal ID such as Q001")
    link.add_argument("--reason", help="Explain why the PR deserves proposal credit")
    link.add_argument("--accept-sha256", help="Write the reviewed file locally, pending a separate pin and PR")
    links = subs.add_parser("stage-links", allow_abbrev=False,
                            help="Verify cross-PR and experiment credits from a maintainer decision")
    links.add_argument("--file", type=Path, required=True)
    links.add_argument("--branch", default=dev_branch.DEFAULT)
    links.add_argument("--accept-sha256", help="Save locally after preview. A reviewed pin is still required.")
    args = parser.parse_args()
    try:
        if args.action == "check":
            result = check(args.branch)
        elif args.action == "preview":
            if args.file is None:
                raw = sys.stdin.buffer.read(static_review.LIMIT + 1)
            else:
                require(args.file.is_file() and not args.file.is_symlink(), "Select a regular UTF-8 draft file")
                with args.file.open("rb") as stream:
                    raw = stream.read(static_review.LIMIT + 1)
            require(len(raw) <= static_review.LIMIT, "Expected a short UTF-8 review")
            text = raw.decode("utf-8-sig")
            result = preview(args.task, text, branch=args.branch)
        elif args.action == "stage-links":
            from tools import open_credit
            require(args.file.is_file() and not args.file.is_symlink(), "Select a regular decision file")
            with args.file.open("rb") as stream:
                decision = attempts.decode(stream.read(attempts.LIMIT + 1))
            row = open_credit.prepare(ROOT, improve_publish.GitHub(), decision, _baseline(args.branch))
            result = _stage(row, open_credit.ARCHIVE, row["id"], args.accept_sha256)
        elif args.action == "stage-pr":
            require((args.proposal is None) == (args.reason is None), "Provide --proposal and --reason together")
            proposal = None if args.proposal is None else dict(proposal=args.proposal, reason=args.reason)
            result = stage_pr(improve_publish.GitHub(), args.pr, proposal=proposal, branch=args.branch,
                              accept_sha256=args.accept_sha256)
        else:
            result = stage(improve_publish.GitHub(), args.task, args.issue, args.comment,
                           branch=args.branch, accept_sha256=args.accept_sha256)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    except (ValueError, improve_publish.PublishError) as exc:
        parser.error(str(exc))
    except (AttributeError, KeyError, TypeError, OSError, RecursionError, subprocess.SubprocessError):
        parser.error("Cannot verify the research source or local archive")


if __name__ == "__main__":
    main()
