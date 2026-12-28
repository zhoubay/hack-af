"""Pin an open PR to the dev commit that received a manual evaluation request."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.tiers import SIZES


def _api(path):
    return json.loads(subprocess.check_output(
        ["gh", "api", path], timeout=30, stdin=subprocess.DEVNULL))


def _open_pr(repo, number):
    """Revalidate the target on each read while GitHub computes a test merge."""
    pr = _api(f"repos/{repo}/pulls/{number}")
    base = pr["base"]
    if pr["number"] != int(number):
        raise ValueError("GitHub returned a different PR number")
    if pr["state"] != "open":
        raise ValueError(f"PR #{number} is no longer open")
    owner_repo = base["repo"]["full_name"]
    if not isinstance(owner_repo, str) or owner_repo.lower() != repo.lower():
        raise ValueError(f"PR #{number} targets a different repository")
    if base["ref"] != "dev":
        raise ValueError(f"PR #{number} does not target dev")
    if pr.get("mergeable") is False:
        raise ValueError(f"PR #{number} cannot be merged. Check for conflicts with dev.")
    return pr


def _valid_sha(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) is not None


def resolve(env):
    """Return only verified, single-line values for GitHub Actions step outputs."""
    if env["GITHUB_EVENT_NAME"] != "workflow_dispatch" or env["GITHUB_REF"] != "refs/heads/dev":
        raise ValueError("Dispatch this workflow on dev")
    if not _valid_sha(env["GITHUB_SHA"]):
        raise ValueError("Expected an exact dev commit")
    number, tier = env["PR_NUMBER"], env["TIER"]
    if not re.fullmatch(r"[1-9][0-9]{0,9}", number) or tier not in ("extended", "full"):
        raise ValueError("Choose a positive PR number and either extended or full")

    repo = env["GITHUB_REPOSITORY"]
    # A null mergeable flag means GitHub is rebuilding the merge. An older
    # merge_commit_sha may still be present during this interval.
    for delay in (0, 2, 4, 8):
        if delay:
            time.sleep(delay)
        pr = _open_pr(repo, number)
        if "mergeable" not in pr or pr["mergeable"] is not None:
            break
    else:
        raise ValueError(f"GitHub is still computing the test merge for PR #{number}. Try again later.")

    base = pr["base"]
    head, merge = pr["head"]["sha"], pr["merge_commit_sha"]
    if not _valid_sha(base["sha"]) or not _valid_sha(head):
        raise ValueError(f"PR #{number} has an invalid base or head commit")
    if not _valid_sha(merge):
        raise ValueError("No current test merge. Check for conflicts or retry after GitHub updates the PR.")
    # An older PR can retain a previous base.sha even after the test merge
    # has been refreshed. Check the branch itself against the dispatch.
    dev = _api(f"repos/{repo}/git/ref/heads/dev")
    tip = dev["object"]["sha"]
    if dev["ref"] != "refs/heads/dev" or dev["object"]["type"] != "commit" or not _valid_sha(tip):
        raise ValueError("Expected a commit at refs/heads/dev")
    if tip != env["GITHUB_SHA"]:
        raise ValueError(f"dev moved to {tip[:12]} after dispatch. Start a new run on dev.")
    if base["sha"] != tip:
        print(f"PR #{number} reports base {base['sha'][:12]}. Dispatched dev is {tip[:12]}. "
              "The proposed merge must have dev and the PR head as its parents.", file=sys.stderr)
    # Checkout pins the merge object. compare.py independently checks both parents.
    return {"ref": f"refs/pull/{number}/merge", "head": head, "merge": merge, "limit": SIZES[tier]}


if __name__ == "__main__":
    try:
        for key, value in resolve(os.environ).items():
            print(f"{key}={value}")
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"Cannot resolve the requested PR: {exc}")
