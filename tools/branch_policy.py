"""Install or verify the branch and experiment tag rules for zhoubay/hack-af."""
import argparse
import base64
import getpass
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

REPO = "zhoubay/hack-af"
ROOT = Path(__file__).resolve().parents[1]
OWNER = "zhoubay"
CHECKS = {"dev": "Public paired evaluation", "main": "Require dev promotion"}
INTEGRITY = "Trusted promotion workflow"
ACTIONS = 15368  # GitHub Actions app on github.com


def rulesets(owner_id):
    def branch_rule(name, branches, rules, bypass=None):
        return dict(name="hack-af / " + name, target="branch", enforcement="active",
                    conditions={"ref_name": {"include": ["refs/heads/" + b for b in branches],
                                             "exclude": []}},
                    rules=rules, bypass_actors=bypass or [])

    # This exception applies only to the update restriction. The owner still
    # has to follow the independent PR and status rules below.
    result = [branch_rule("owner merges", ["dev", "main"], [
        {"type": "update", "parameters": {"update_allows_fetch_and_merge": False}},
    ], [{"actor_type": "User", "actor_id": owner_id, "bypass_mode": "pull_request"}])]
    for branch, check in CHECKS.items():
        result.append(branch_rule(branch + " reviews", [branch], [
            {"type": "deletion"}, {"type": "non_fast_forward"},
            {"type": "pull_request", "parameters": {
                "required_approving_review_count": 0,
                "dismiss_stale_reviews_on_push": False,
                "require_code_owner_review": False,
                "require_last_push_approval": False,
                "required_review_thread_resolution": False,
                "allowed_merge_methods": ["merge"],
            }},
            {"type": "required_status_checks", "parameters": {
                # A main promotion has a second parent on dev. Requiring dev
                # to merge main back after each release would break that flow.
                "strict_required_status_checks_policy": branch == "dev",
                "required_status_checks": [{"context": check, "integration_id": ACTIONS}],
            }},
        ]))
    # Add an independent rule so upgrading preserves existing protections.
    result.append(branch_rule("dev workflow integrity", ["dev"], [
        {"type": "required_status_checks", "parameters": {
            "strict_required_status_checks_policy": True,
            "required_status_checks": [{"context": INTEGRITY, "integration_id": ACTIONS}],
        }},
    ]))

    def tag_rule(name, rules, bypass=None):
        return dict(name="hack-af / " + name, target="tag", enforcement="active",
                    conditions={"ref_name": {"include": ["refs/tags/exp/*", "refs/tags/exp/**/*"],
                                             "exclude": []}}, rules=rules, bypass_actors=bypass or [])

    # The owner exception belongs only to creation. Even the owner cannot
    # rewrite or delete published experiment refs under the other ruleset.
    result.append(tag_rule("immutable experiments", [
        {"type": "update", "parameters": {"update_allows_fetch_and_merge": False}},
        {"type": "deletion"},
    ]))
    result.append(tag_rule("publish experiments", [{"type": "creation"}],
                           [{"actor_type": "User", "actor_id": owner_id, "bypass_mode": "always"}]))
    return result


class Failure(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def token(interactive):
    value = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not value and (cli := shutil.which("gh")):
        result = subprocess.run([cli, "auth", "token", "--hostname", "github.com"],
                                capture_output=True, timeout=15, text=True)
        if result.returncode == 0:
            value = result.stdout.strip()
    if not value and interactive and sys.stdin.isatty():
        value = getpass.getpass("GitHub fine-grained token for zhoubay/hack-af (hidden): ").strip()
    if not value:
        raise Failure("No local admin credential. Run --apply in a trusted terminal or sign in with gh.")
    return value


def client(key):
    opener = build_opener(NoRedirect)

    def request(method, path, data=None):
        body = None if data is None else json.dumps(data).encode()
        req = Request("https://api.github.com/" + path, data=body, method=method, headers={
            "Accept": "application/vnd.github+json", "Authorization": "Bearer " + key,
            "Content-Type": "application/json", "X-GitHub-Api-Version": "2022-11-28",
        })
        try:
            with opener.open(req, timeout=35) as response:
                return json.load(response)
        except HTTPError as exc:
            reason = {401: "Check the local credential.", 403: "Check repository permissions and plan.",
                      404: "Check private repository access and deployed workflows.",
                      422: "GitHub rejected this configuration. Inspect the repository rules."}
            raise Failure(f"GitHub HTTP {exc.code} on {method} {path}. " +
                          reason.get(exc.code, "Recheck with --check before retrying.")) from None
        except (URLError, OSError, ValueError):
            raise Failure(f"Could not confirm {method} {path}. Recheck with --check.") from None

    return request


def matches(actual, expected):
    """Allow server-assigned object metadata, but no extra rules, targets or actors."""
    # GitHub can omit the fork-sync option on an ordinary repository.
    # Normalize only that exact disabled update rule, never a missing actor
    # list, required check, or an explicit value of a different type.
    if (isinstance(actual, dict) and actual.get("type") == "update"
            and actual.get("parameters", {}) == {}
            and expected == {"type": "update", "parameters": {"update_allows_fetch_and_merge": False}}):
        actual = dict(actual, parameters={"update_allows_fetch_and_merge": False})
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            k in actual and matches(actual[k], v) for k, v in expected.items())
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return False
        rest = list(actual)
        for item in expected:
            for i, candidate in enumerate(rest):
                if matches(candidate, item):
                    rest.pop(i)
                    break
            else:
                return False
        return True
    return type(actual) is type(expected) and actual == expected


def configure(api, apply=False):
    root = "repos/" + REPO
    user, repo = api("GET", "user"), api("GET", root)
    owner = repo["owner"]
    if (repo["full_name"] != REPO or owner["type"] != "User" or owner["login"] != OWNER
            or user["id"] != owner["id"] or user["login"] != OWNER or not repo["permissions"]["admin"]
            or repo["default_branch"] not in CHECKS or not repo["allow_merge_commit"]):
        raise Failure("Expected the owner of this personal repository, admin access and merge commits.")
    endpoint = root + "/rulesets"
    current = api("GET", endpoint + "?includes_parents=false&per_page=100")
    if len(current) >= 100:
        raise Failure("Review existing rulesets manually before proceeding.")
    for branch, file, check in (("main", "promote.yml", CHECKS["main"]),
                                ("dev", "compare.yml", CHECKS["dev"]),
                                ("dev", "promotion-integrity.yml", INTEGRITY)):
        remote = api("GET", f"{root}/contents/.github/workflows/{file}?ref={branch}")
        local = (ROOT / ".github/workflows" / file).read_bytes()
        if base64.b64decode(remote["content"]) != local or check.encode() not in local:
            raise Failure(f"Verify the deployed {branch} workflow before requiring its check.")

    def verify(ident, spec):
        detail = api("GET", f"{endpoint}/{int(ident)}")
        if not matches(detail, spec):
            raise Failure(f"Review existing ruleset '{spec['name']}'. No rules were removed.")

    missing = []
    for spec in rulesets(owner["id"]):
        ids = [r["id"] for r in current if r["name"] == spec["name"]]
        if len(ids) > 1:
            raise Failure("More than one matching ruleset. Review manually.")
        if ids:
            verify(ids[0], spec)
        else:
            missing.append(spec)
    if not apply and (missing or repo["default_branch"] != "dev"):
        raise Failure(f"Default branch {repo['default_branch']}. Missing rulesets "
                      + ", ".join(r["name"] for r in missing))
    for spec in missing:
        created = api("POST", endpoint, spec)
        verify(created["id"], spec)
        print("Verified", spec["name"])
    if apply and repo["default_branch"] != "dev":
        api("PATCH", root, {"default_branch": "dev"})
    if api("GET", root)["default_branch"] != "dev":
        raise Failure("GitHub did not confirm dev as the default branch.")
    print("Verified dev default, owner-only PR merges, required checks and immutable experiment tags.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true", help="Create missing rules and select dev")
    group.add_argument("--check", action="store_true", help="Read GitHub settings only (default)")
    args = parser.parse_args()
    try:
        configure(client(token(args.apply or args.check)), args.apply)
    except (Failure, KeyError, TypeError, ValueError, subprocess.TimeoutExpired) as error:
        raise SystemExit(str(error) if isinstance(error, Failure) else "Could not verify GitHub settings.")


if __name__ == "__main__":
    main()
