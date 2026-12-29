"""Request a project-funded, 12-case comparison of a pushed commit via GitHub Issues."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools.cloud_quota import BOT_ID, availability, parse_intro_limit

PROJECT = "zhoubay/hack-af"
ISSUES = f"repos/{PROJECT}/issues"
SPONSOR_ISSUE = 32
REPO = r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/hack-af"
SHA = r"[0-9a-f]{40}"
REQUEST = re.compile(rf"/hack-af quick ({REPO}) ([A-Za-z0-9][A-Za-z0-9._/-]{{0,127}}) ({SHA}) ({SHA})")
WAIT_TIMEOUT = "Timed out waiting for a result. The request may still be pending."


def parse_request(body: str) -> tuple[str, str, str, str]:
    """Shared, exact grammar for a single issue comment. Never strip user input."""
    match = REQUEST.fullmatch(body) if isinstance(body, str) else None
    if not match:
        raise ValueError("Expected /hack-af quick OWNER/hack-af BRANCH BASE40 HEAD40 on one line.")
    repo, branch, base, head = match.groups()
    if (branch in ("dev", "main") or ".." in branch
            or any(not p or p.startswith(".") or p.endswith((".", ".lock")) for p in branch.split("/"))):
        raise ValueError("Use a valid topic branch, separate from dev and main.")
    if base == head or "0" * 40 in (base, head):
        raise ValueError("Use distinct, nonzero dev and candidate commits.")
    return repo, branch, base, head


def _git(*args):
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="",
               GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(["git", "--no-replace-objects", "-C", str(ROOT), *args],
                            env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
    return result.stdout.decode("utf-8", "replace").removesuffix("\n") if not result.returncode else ""


def _remote(name):
    url = _git("config", "--local", "--get", f"remote.{name}.url")
    match = re.fullmatch(rf"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)({REPO})(?:\.git)?",
                         url)
    return match[1] if match else ""


def _baseline():
    for remote in ("origin", "upstream"):
        if _remote(remote).lower() == PROJECT:
            sha = _git("show-ref", "--verify", "--hash", f"refs/remotes/{remote}/dev")
            if re.fullmatch(SHA, sha):
                return sha
    raise ValueError("Fetch dev from zhoubay/hack-af as origin or upstream, or pass --base SHA.")


def plan(args):
    from tools.cloud_task import validate
    repo = _remote("origin") if args.repo is None else args.repo
    branch = args.branch
    if branch is None:
        branch = _git("symbolic-ref", "--quiet", "HEAD").removeprefix("refs/heads/")
    if not repo or not branch:
        raise ValueError("Set --repo OWNER/hack-af and --branch NAME for this checkout.")
    base = _baseline() if args.base is None else args.base
    head = _git("rev-parse", "--verify", "HEAD")
    body = f"/hack-af quick {repo} {branch} {base} {head}"
    parse_request(body)
    validate(ROOT, base, head)
    print(f"Target https://github.com/{PROJECT}/issues/{args.issue}")
    print(f"Sponsored runs use issue #{SPONSOR_ISSUE}. Check cloud quota before sharing your branch.")
    print("Only committed HEAD is evaluated. The remote topic branch must point to it. This command never pushes.")
    print("Use your direct fork or an authorized upstream branch. The project must be able to read it.")
    print("Issue readers will see your GitHub identity, branch, commits and results.")
    print("Review submission/ for private data. The project sends that code to Harbor for evaluation.")
    print("The project may spend Actions minutes and Harbor credits to run this comparison.")
    print(body, flush=True)
    return body


class GitHub:
    """Read GitHub.com and post only a confirmed request. Never follow redirects."""

    def __init__(self):
        self.deadline = None
        self.token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
        if not self.token:
            try:
                self.token = subprocess.check_output(
                    ["gh", "auth", "token", "--hostname", "github.com"], stdin=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=15, text=True).strip()
            except (OSError, subprocess.SubprocessError):
                pass
        if not self.token or not re.fullmatch(r"[!-~]+", self.token):
            raise ValueError("Sign in to github.com with gh or set GITHUB_TOKEN.")

    def api(self, path, data=None):
        method = "GET" if data is None else "POST"
        timeout = 20 if self.deadline is None else min(20, self.deadline - time.monotonic())
        if timeout <= 0:
            raise ValueError(WAIT_TIMEOUT)
        conn = http.client.HTTPSConnection("api.github.com", timeout=timeout)
        try:
            conn.request(method, "/" + path, None if data is None else json.dumps(data),
                         {"Authorization": "Bearer " + self.token, "User-Agent": "hack-af-cloud",
                          "Accept": "application/vnd.github+json", "Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status != (200 if data is None else 201):
                raise ValueError(f"GitHub {method} returned HTTP {response.status}. Check access and refs.")
            return json.loads(response.read())
        finally:
            conn.close()


def intro_option(parser):
    parser.add_argument("--intro-limit", type=parse_intro_limit, default=1, metavar="N|unlimited",
                        help="Estimate using the maintainer's announced newcomer allowance (default 1). "
                             "This cannot change the server policy.")


def quota(client, *, intro_limit=1):
    """Read an estimate. Actions variables and pending requests are private."""
    uid = client.api("user")["id"]
    project = client.api(f"repos/{PROJECT}")
    if project["full_name"].lower() != PROJECT or type(project["private"]) is not bool:
        raise ValueError("Cannot verify the sponsor repository.")
    public = not project["private"] and uid != project["owner"]["id"]
    path = f"{ISSUES}/{SPONSOR_ISSUE}"
    issue = client.api(path)
    if (issue["url"] != "https://api.github.com/" + path or "pull_request" in issue
            or issue["state"] != "open" or issue["locked"] is not False):
        raise ValueError("Sponsor issue unavailable. Keep the candidate commit locally.")
    estimate = availability(client, path + "/comments", datetime.now(timezone.utc), uid,
                            public=public, intro_limit=intro_limit)
    return dict(**estimate, advisory=True, issue=SPONSOR_ISSUE,
                note="Estimate only. Use --intro-limit for a published newcomer allowance. "
                     "Actions rechecks access, introductory and daily limits, and capacity.")


def estimate_quota(*, intro_limit=1):
    """Unknown capacity must never tell a planning agent to go ahead."""
    try:
        return quota(GitHub(), intro_limit=intro_limit)
    except (KeyError, TypeError, AttributeError, OSError, subprocess.SubprocessError,
            ValueError, http.client.HTTPException):
        return dict(available=None, advisory=True, issue=SPONSOR_ISSUE,
                    reason="Cannot verify sponsor capacity. Check GitHub sign-in, access and issue #32. "
                           "Keep the candidate commit locally.")


def _check_tip(client, repo, branch, sha):
    ref = client.api(f"repos/{repo}/git/ref/heads/{branch}")
    if (ref["ref"] != f"refs/heads/{branch}" or ref["object"]["type"] != "commit"
            or ref["object"]["sha"] != sha):
        raise ValueError("Remote dev or candidate branch moved. Refresh your checkout and plan again.")


def _check_comment(row, issue):
    if (row["issue_url"] != f"https://api.github.com/{ISSUES}/{issue}"
            or type(row["id"]) is not int or not 0 < row["id"] < 10**20):
        raise ValueError("Unexpected GitHub comment.")


def submit(client, issue, body):
    if issue != SPONSOR_ISSUE:
        raise ValueError(f"Only {PROJECT} issue #{SPONSOR_ISSUE} accepts sponsored requests.")
    repo, branch, base, head = parse_request(body)
    login = client.api("user")["login"]
    if repo.lower() != PROJECT:
        fork = client.api(f"repos/{repo}")
        if (repo.lower() != f"{login}/hack-af".lower() or fork["full_name"].lower() != repo.lower()
                or fork["fork"] is not True or fork["parent"]["full_name"].lower() != PROJECT):
            raise ValueError("Use your own direct fork of zhoubay/hack-af or an authorized upstream branch.")
        if fork["private"]:
            print("If the workflow cannot read your private fork, use an authorized upstream branch. "
                  "Keep private code private.")
    target = client.api(f"{ISSUES}/{issue}")
    if (target["number"] != issue or "pull_request" in target or target["state"] != "open"
            or target["locked"] is not False or target["url"] != f"https://api.github.com/{ISSUES}/{issue}"):
        raise ValueError(f"Check that {PROJECT} issue #{SPONSOR_ISSUE} is open and unlocked.")
    _check_tip(client, repo, branch, head)
    _check_tip(client, PROJECT, "dev", base)
    try:
        reply = client.api(f"{ISSUES}/{issue}/comments", {"body": body})
        _check_comment(reply, issue)
        if reply["body"] != body or reply["user"]["login"] != login:
            raise ValueError
    except (OSError, http.client.HTTPException, KeyError, TypeError, ValueError):
        raise ValueError("Posting was not confirmed. Check the issue before retrying.") from None
    print(f"https://github.com/{PROJECT}/issues/{issue}#issuecomment-{reply['id']}")
    print(f"hack-af cloud status --issue {issue} --request {reply['id']} --wait")


def _result(client, issue, request, since):
    marker = f"<!-- hack-af-quick:{request} -->"
    # GitHub sorts issue comments by ascending ID. Filter old discussion on the server.
    for page in range(1, 101):
        query = urlencode({"since": since, "per_page": 100, "page": page})
        rows = client.api(f"{ISSUES}/{issue}/comments?{query}")
        if not isinstance(rows, list) or len(rows) > 100:
            raise ValueError("Unexpected GitHub comment list.")
        for row in rows:
            author = row.get("user") or {}
            if (author.get("id") != BOT_ID or author.get("login") != "github-actions[bot]"
                    or author.get("type") != "Bot"
                    or row.get("issue_url") != f"https://api.github.com/{ISSUES}/{issue}"
                    or type(row.get("id")) is not int or row["id"] <= request):
                continue
            text = (row.get("body") or "").replace("\r\n", "\n")
            first, _, rest = text.partition("\n")
            state = re.fullmatch(r"Hack-AF quick · (completed|declined|failed)", rest.partition("\n")[0])
            if first == marker and state and len(rest) <= 8192 and all(c.isprintable() or c == "\n" for c in rest):
                print(rest)
                print(f"https://github.com/{PROJECT}/issues/{issue}#issuecomment-{row['id']}")
                return state[1]
        if len(rows) < 100:
            return None
    raise ValueError("Too many comments after this request. Check the issue directly.")


def status(client, args):
    deadline = client.deadline = time.monotonic() + args.timeout
    original = client.api(f"{ISSUES}/comments/{args.request}")
    _check_comment(original, args.issue)
    if original["id"] != args.request or original["updated_at"] != original["created_at"]:
        raise ValueError("Use the original, unedited request comment ID.")
    _, branch, _, head = parse_request(original["body"])
    stamp = "%Y-%m-%dT%H:%M:%SZ"
    since = (datetime.strptime(original["created_at"], stamp) - timedelta(seconds=1)).strftime(stamp)
    while True:
        result = _result(client, args.issue, args.request, since)
        if result:
            if result == "declined":
                print(f"Keep {branch} at {head}. Check the reason and refresh dev before a later preview. "
                      "Nothing is queued.")
            return 0 if result == "completed" else 1
        if not args.wait:
            print("No matching result yet. Check the issue and workflow before submitting again.")
            return 0
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError(WAIT_TIMEOUT)
        time.sleep(min(15, remaining))


def _number(digits):
    def parse(value):
        if not re.fullmatch(rf"[1-9][0-9]{{0,{digits-1}}}", value):
            raise argparse.ArgumentTypeError(f"Expected a positive number of up to {digits} digits.")
        return int(value)
    return parse


def main(argv=None):
    parser = argparse.ArgumentParser(prog="hack-af cloud", description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    intro_option(commands.add_parser("quota", help="Estimate capacity without reserving a run", allow_abbrev=False))
    for name, description in (("plan", "Check HEAD offline and preview the exact comment"),
                              ("submit", "Check GitHub and post one request with --confirm"),
                              ("status", "Read the Actions reply to a request")):
        sub = commands.add_parser(name, help=description, allow_abbrev=False)
        sub.add_argument("--issue", type=_number(9), default=SPONSOR_ISSUE, choices=[SPONSOR_ISSUE],
                         help=f"Designated sponsor issue in {PROJECT} (default {SPONSOR_ISSUE})")
        if name == "status":
            sub.add_argument("--request", required=True, type=_number(20), help="Original issue comment ID")
            sub.add_argument("--wait", action="store_true", help="Poll until the bot replies")
            sub.add_argument("--timeout", type=_number(5), default=600, help="Wait budget in seconds (default 600)")
        else:
            sub.add_argument("--repo", help="OWNER/hack-af (default origin)")
            sub.add_argument("--branch", help="Remote topic branch (default current branch)")
            sub.add_argument("--base", help="Full dev SHA (default official origin/dev or upstream/dev)")
            if name == "submit":
                sub.add_argument("--confirm", required=True, action="store_true",
                                 help="Share the request and authorize project-funded evaluation")
    args = parser.parse_args(argv)
    try:
        if args.action == "quota":
            print(json.dumps(quota(GitHub(), intro_limit=args.intro_limit), indent=2))
            return 0
        if args.action == "status":
            return status(GitHub(), args)
        body = plan(args)
        if args.action == "submit":
            submit(GitHub(), args.issue, body)
        else:
            print("Offline preview only. After checking the exact comment, use submit with --confirm.")
        return 0
    except ValueError as error:
        print(f"Cloud comparison failed. {error}", file=sys.stderr)
    except (KeyError, TypeError, AttributeError, OSError, subprocess.SubprocessError, http.client.HTTPException):
        print("Could not verify Git or GitHub. Check your checkout, network and permissions.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
