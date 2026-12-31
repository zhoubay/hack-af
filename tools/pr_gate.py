"""Decide a PR score check from the trusted measurement job's outputs only."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import workflow_pr


PROJECT = "zhoubay/hack-af"
OWNER = PROJECT.split("/")[0]


def measurement(env, data, outcome, summary, report):
    """Capture the measurement attempt. A re-run of only the gate has a new attempt."""
    base, head = data["candidate_parents"]
    return dict(pr=env["PR_NUMBER"], run=env["GITHUB_RUN_ID"], attempt=env["GITHUB_RUN_ATTEMPT"],
                base=base, head=head, merge=data["sources"]["candidate"]["commit"],
                measured=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                report_sha256=sha256(report.read_bytes()).hexdigest(), outcome=outcome, summary=summary,
                kind=data.get("round", {}).get("kind", "legacy"))


def command(result):
    binding = sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    return f"/confirm-tie {result['run']}.{result['attempt']} {binding}"


def confirmation(result, owner_id):
    """Read only this PR's discussion. Never echo contributor-controlled text."""
    path = f"repos/{PROJECT}/issues/{result['pr']}"
    expected = command(result)
    for page in range(1, 101):
        comments = workflow_pr._api(f"{path}/comments?since={result['measured']}&per_page=100&page={page}")
        if not isinstance(comments, list):
            raise ValueError("Missing comment list")
        for row in comments:
            user = row.get("user") or {}
            if (user.get("type") == "User" and user.get("login") == OWNER
                    and str(user.get("id")) == owner_id
                    and row.get("issue_url") == "https://api.github.com/" + path
                    and row["created_at"] == row["updated_at"] > result["measured"]
                    and (row.get("body") or "").strip() == expected
                    and type(row["id"]) is int and row["id"] > 0):
                return row["id"]
        if len(comments) < 100:
            return None
    raise ValueError("Too many comments to check")


def decide(env):
    # The workflow verifies the live refs around this step. Independently bind
    # the retained job output to the original PR event, including on gate retries.
    result = json.loads(env["MEASUREMENT"])
    if (env["GITHUB_EVENT_NAME"] != "pull_request" or env["GITHUB_REPOSITORY"] != PROJECT
            or not re.fullmatch("[1-9][0-9]*", result["pr"])
            or result["pr"] != env["PR_NUMBER"] or result["run"] != env["GITHUB_RUN_ID"]
            or not 1 <= int(result["attempt"]) <= int(env["GITHUB_RUN_ATTEMPT"])
            or result["base"] != env["BASE"] or result["head"] != env["HEAD_SHA"]
            or result["merge"] != env["GITHUB_SHA"]
            or not re.fullmatch("[0-9a-f]{64}", result["report_sha256"])
            or not result["summary"]):
        raise ValueError("Stale or incomplete PR result")
    summary = result["summary"] + "\n"
    kind = result["kind"]
    mode = env.get("MODE")
    if mode is not None and (mode != kind or mode not in ("experiment", "promotion")):
        raise ValueError("Measurement does not match the PR type")
    if kind == "experiment":
        if result["outcome"] in ("improved", "tie", "regressed"):
            return True, summary + "**Archive score check passed.**"
        return False, summary + "**Archive blocked.** Both sides must be fully valid."
    if kind == "promotion" and result["outcome"] != "improved":
        return False, summary + "**Promotion blocked.** A fresh, strict gain is required."
    if kind not in ("legacy", "promotion"):
        raise ValueError("Unknown measurement type")
    if result["outcome"] == "improved":
        return True, summary + "**Score check passed.**"
    if result["outcome"] in ("regressed", "invalid"):
        return False, summary + "**Score check failed.** No confirmation can override this result."
    if result["outcome"] != "tie":
        raise ValueError("Unknown measurement outcome")

    pr = f"https://github.com/{PROJECT}/pull/{result['pr']}"
    if int(result["attempt"]) < int(env["GITHUB_RUN_ATTEMPT"]):
        comment = confirmation(result, env["GITHUB_REPOSITORY_OWNER_ID"])
        if comment:
            return True, (summary + f"**Tie confirmed by [@{OWNER}]({pr}#issuecomment-{comment}).** "
                          f"Score check passed for measurement `{result['run']}.{result['attempt']}`. "
                          "Maintainer review is still required.")
    return False, (summary + "**Waiting for maintainer confirmation. Merge blocked.**\n\n"
                   f"@{OWNER}, to accept this exact result, post the following line as a new, "
                   f"unedited [PR comment]({pr}#issuecomment-new). Then select **Re-run failed jobs** "
                   "in this run. Re-running the measurement requires a new confirmation.\n\n"
                   f"```text\n{command(result)}\n```")


if __name__ == "__main__":
    try:
        passed, text = decide(os.environ)
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
        passed, text = False, ("**Merge blocked.** The result is missing, stale or could not be verified. "
                               "Check the measurement and refresh the PR against dev.")
    # The workflow publishes this only after checking the live revisions again.
    print(text)
    if not passed:
        sys.exit("Score check blocked. See the Public paired evaluation summary.")
