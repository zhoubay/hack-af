"""Check GitHub reads and the pinned dev branch for --auto-pr, without attempting writes."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from tools import dev_branch, improve_publish as publish

UPSTREAM = "zhoubay/hack-af"
SHA = re.compile("[a-f0-9]{40}")


def _local_dev(repo, name):
    ref = dev_branch.ref(name, for_pr=True)
    oid = publish._git(repo, "show-ref", "--verify", "--hash", ref).decode().strip()
    if not SHA.fullmatch(oid) or publish._git(repo, "cat-file", "-t", oid).strip() != b"commit":
        raise ValueError
    return oid


def _repository(data, expected):
    return (data["full_name"].lower() == expected.lower()
            and type(data["private"]) is bool
            and data["archived"] is False and data["disabled"] is False)


def inspect(repo, *, main=dev_branch.DEFAULT, base=None, client=None):
    """Only return known labels, booleans and validated commit IDs. No host paths or user data."""
    result = {
        "status": "blocked", "upstream": UPSTREAM, "base_branch": dev_branch.TARGET,
        "local_dev": None, "remote_dev": None,
        "identity_read": False, "upstream_read": False, "dev_matches": None,
        "pull_requests_read": False, "target": None, "account_push_role": None,
        "branch_write": "unverified", "pull_request_write": "unverified",
        "fork_creation": "unverified",
    }

    def stop(reason):
        return dict(result, reason=reason)

    step = "local_dev"
    try:
        local = result["local_dev"] = _local_dev(repo, main)
        if base is not None and base != local:
            return stop("requested_base_differs_from_local_dev")

        # Use the same auth and API transport as the publisher, never its write paths.
        if client is None:
            try:
                client = publish.GitHub()
            except publish.PublishError:
                return stop("missing_GH_TOKEN_or_GITHUB_TOKEN")

        step = "identity"
        login = client.api("user")["login"]
        if not re.fullmatch(publish._LOGIN, login):
            return stop("invalid_identity")
        result["identity_read"] = True

        step = "upstream"
        upstream = client.api("repos/" + UPSTREAM)
        if not _repository(upstream, UPSTREAM):
            return stop("upstream_mismatch_or_inactive")
        result["upstream_read"] = True
        step = "remote_dev"
        remote = result["remote_dev"] = publish._tip(client, UPSTREAM, dev_branch.TARGET)
        result["dev_matches"] = local == remote
        if local != remote:
            return stop("stale_local_dev")

        step = "pull_requests"
        if not isinstance(client.api(f"repos/{UPSTREAM}/pulls?base={dev_branch.TARGET}&per_page=1"), list):
            return stop("invalid_pull_list")
        result["pull_requests_read"] = True

        owner, name = UPSTREAM.split("/")
        if login.lower() == owner.lower():
            target = upstream
            result.update(target="upstream", fork_creation="unneeded")
        else:
            step = "fork"
            result["target"] = "personal_fork"
            fork = f"{login}/{name}"
            target = client.api("repos/" + fork, missing=True)
            if target is None:
                # A 404 can also mean a hidden fork. Only authorize a read-only
                # preflight here. Creation and permission checks happen later.
                visibility = "private" if upstream["private"] else "public"
                policy = upstream.get("allow_forking", not upstream["private"])
                if upstream.get("allow_forking") is False:
                    result["fork_creation"] = "disabled"
                elif policy is True and upstream.get("visibility", visibility) == visibility:
                    return dict(result, status="fork_creation_possible")
                return stop("fork_missing_or_inaccessible")
            if not _repository(target, fork) or target["private"] is not upstream["private"]:
                return stop("fork_mismatch_or_inactive")
            publish._validate_fork(target, fork, UPSTREAM)
            result["fork_creation"] = "unneeded"

        # The account role does not prove the token may push, or that a ruleset permits it.
        step = "target_role"
        role = target.get("permissions", {}).get("push")
        if type(role) is not bool:
            return stop("unknown_push_role")
        result["account_push_role"] = role
        if not role:
            return stop("missing_push_role")
        result["status"] = "read_checks_passed"
        return result
    except publish.PublishError as exc:
        code = re.search(r"HTTP ([345][0-9]{2})\.", str(exc))
        if code:
            result["http_status"] = int(code[1])
        return stop(step + "_check_failed")
    except (KeyError, AttributeError, TypeError, ValueError, RecursionError):
        return stop(step + "_invalid")


def main():
    parser = argparse.ArgumentParser(prog="hack-af preflight", description=__doc__)
    parser.add_argument("--branch", "--main", default=dev_branch.DEFAULT,
                        help="Cached remote/dev (default origin/dev) or local dev")
    parser.add_argument("--base", help="Require this exact dev commit (40 lowercase hex digits)")
    args = parser.parse_args()
    report = inspect(ROOT, main=args.branch, base=args.base)
    print(json.dumps(report, indent=2))
    return 0 if report["status"] in ("read_checks_passed", "fork_creation_possible") else 1


if __name__ == "__main__":
    sys.exit(main())
