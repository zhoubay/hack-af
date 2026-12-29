"""Trusted issue-comment handler. No model credentials or candidate checkout."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import cloud_task, improve_publish as publish
from tools.cloud_client import ISSUES, PROJECT, SPONSOR_ISSUE, parse_request
from tools.cloud_quota import BOT_ID, Declined, availability, can_reserve, parse_intro_limit
from tools.hub_sync import ORG

TASK = "hack-af-quick"


def daily_limit(value, name):
    if value in ("", "0"):
        return None
    if re.fullmatch(r"[1-9][0-9]*", value):
        try:
            return int(value)
        except ValueError:  # Exceeds Python's integer conversion limit.
            pass
    raise Declined(f"Invalid {name}. Ask a maintainer to set 0 or a positive integer.")


def sponsor_settings(env):
    """The existing workflow forwards HACK_AF_QUICK_USERS as QUICK_USERS."""
    users = env.get("QUICK_USERS", "")
    user = project = intro = ""
    if ";" in users:
        match = re.fullmatch(r"([^;]+)(?:;user=([0-9]+);project=([0-9]+))?"
                             r"(?:;intro=([0-9]+|unlimited))?", users)
        if not match:
            raise Declined("Invalid HACK_AF_QUICK_USERS settings. Ask a maintainer to check them.")
        users, user, project, intro = match.groups("")
        if users == "default":
            users = ""
    if users and not re.fullmatch(r"[1-9][0-9]{0,19}(?:,[1-9][0-9]{0,19})*", users):
        raise Declined("Invalid HACK_AF_QUICK_USERS list. Ask a maintainer to check it.")
    # Permit separate settings when the owner binds them in the workflow.
    user_limit = daily_limit(env.get("HACK_AF_USER_LIMIT") or user, "HACK_AF_USER_LIMIT")
    project_limit = daily_limit(env.get("HACK_AF_PROJECT_LIMIT") or project, "HACK_AF_PROJECT_LIMIT")
    separate = env.get("HACK_AF_QUICK_INTRO_LIMIT", "")
    if separate and intro and separate != intro:
        raise Declined("Conflicting HACK_AF_QUICK_INTRO_LIMIT and HACK_AF_QUICK_USERS settings.")
    try:
        intro_limit = parse_intro_limit(separate or intro or "1")
    except ValueError:
        name = "HACK_AF_QUICK_INTRO_LIMIT" if separate else "HACK_AF_QUICK_USERS"
        raise Declined(f"Invalid {name}. Check the introductory limit.") from None
    return users, user_limit, project_limit, intro_limit


def public_pool(event, env):
    """A configured allowlist always overrides automatic access, even when public."""
    return (event["repository"].get("private") is False
            and not sponsor_settings(env)[0]
            and event["comment"]["user"]["id"] != event["repository"]["owner"]["id"])


def require(ok, reason):
    if not ok:
        raise Declined(reason)


def request(event, env):
    issue, comment, repo = event["issue"], event["comment"], event["repository"]
    actor = comment["user"]
    if not (env["GITHUB_EVENT_NAME"] == "issue_comment" and event["action"] == "created"
            and env["GITHUB_RUN_ATTEMPT"] == "1" and env["GITHUB_REF"] == "refs/heads/dev"
            and env["GITHUB_REF_PROTECTED"] == "true" and repo["default_branch"] == "dev"
            and repo["full_name"] == env["GITHUB_REPOSITORY"] == PROJECT
            and "pull_request" not in issue and issue["state"] == "open"
            and env["QUICK_ISSUE"] == str(SPONSOR_ISSUE)
            and str(issue["number"]) == env["QUICK_ISSUE"]
            and actor["type"] == "User" and actor["id"] == event["sender"]["id"]
            and str(actor["id"]) == env["GITHUB_ACTOR_ID"]
            and actor["login"] == env["GITHUB_ACTOR"]
            and all(type(x) is int and 0 < x < 10**20 for x in (comment["id"], actor["id"]))):
        raise ValueError("Untrusted event")
    return comment["id"], actor["id"]


def authorize(event, env):
    _, uid = request(event, env)
    actor = event["comment"]["user"]["login"]
    users = sponsor_settings(env)[0]
    collaborator = (not users and event["repository"].get("private") is True
                    and event["comment"].get("author_association") in ("COLLABORATOR", "MEMBER"))
    require(uid == event["repository"]["owner"]["id"] or collaborator or public_pool(event, env) or
            str(uid) in users.split(","),
            "Ask the maintainer to enable sponsored runs for your GitHub account.")
    try:
        repo, branch, base, head = parse_request(event["comment"]["body"])
    except ValueError:
        raise Declined("Use the single line printed by cloud plan.") from None
    require(base == env["GITHUB_SHA"], "Refresh dev and submit a new candidate based on that commit.")
    if public_pool(event, env):
        require(repo.lower() == actor.lower() + "/hack-af", "Use a topic branch on your own public direct fork.")
    require(repo.lower() in {PROJECT, actor.lower() + "/hack-af"},
            "Use an upstream topic branch or your own direct fork.")
    return repo, branch, base, head


def live(api, event, env):
    repo, branch, base, head = authorize(event, env)
    issue, comment = event["issue"], event["comment"]
    thread = f"{ISSUES}/{issue['number']}"
    info = api.api(thread)
    current = api.api(f"{ISSUES}/comments/{comment['id']}")
    require(info["state"] == "open" and not info["locked"] and "pull_request" not in info
            and current["issue_url"] == "https://api.github.com/" + thread
            and current["id"] == comment["id"] and current["user"]["id"] == comment["user"]["id"]
            and current["body"] == comment["body"] and current["updated_at"] == comment["updated_at"],
            "The issue or request changed. Use a new request.")
    if repo.lower() != PROJECT:
        fork = api.api("repos/" + repo, missing=True)
        require(fork is not None, "The project cannot read that fork. Use an authorized upstream topic branch.")
        publish._validate_fork(fork, repo, PROJECT)
        require(fork["private"] is event["repository"]["private"], "The fork visibility changed.")
        require(fork["owner"]["id"] == comment["user"]["id"], "Unexpected fork owner.")
    require(publish._tip(api, PROJECT, "dev") == base and publish._tip(api, repo, branch) == head,
            "The candidate or dev moved. Refresh both branches and submit a new request.")
    return repo, branch, base, head


def prepare(api, event, env, work):
    repo, branch, base, head = live(api, event, env)
    check_limit(api, event, env, head)
    require(publish._git(ROOT, "rev-parse", "HEAD").strip() == base.encode(),
            "The trusted checkout changed.")
    # Fetch a single branch into an internal ref. Do not update HEAD or the index.
    ref = "refs/hack-af/cloud-candidate"
    publish._git(ROOT, "-c", "fetch.fsckObjects=true", "fetch", "--no-tags",
                 "--no-recurse-submodules", "--no-write-fetch-head",
                 f"https://github.com/{repo}.git", f"refs/heads/{branch}:{ref}", token=env["GH_TOKEN"])
    require(publish._git(ROOT, "rev-parse", ref).strip() == head.encode(),
            "The candidate branch moved during fetch.")
    try:
        pin = cloud_task.build(ROOT, base, head, work / TASK)
    except ValueError:
        raise Declined("Candidate rejected. Check the submission audit, file scope and current dev ancestry.") from None
    (work / "pin.json").write_text(json.dumps(pin))


def check_limit(api, event, env, head):
    cid, uid = request(event, env)
    _, user_limit, project_limit, intro_limit = sponsor_settings(env)
    path = f"{ISSUES}/{env['QUICK_ISSUE']}/comments"
    budget = availability(api, path, datetime.now(timezone.utc), uid,
                          public=public_pool(event, env), cid=cid, head=head,
                          user_limit=user_limit, project_limit=project_limit, intro_limit=intro_limit)
    require(can_reserve(budget), budget["reason"])
    return path


def reserve(api, event, env, work):
    cid, uid = request(event, env)
    _, _, base, head = live(api, event, env)
    pin = json.loads((work / "pin.json").read_text())
    require(pin["base_commit"] == base and pin["candidate_commit"] == head
            and pin["limit"] == 12 and pin["seed"] == 42, "Prepared inputs changed.")
    path = check_limit(api, event, env, head)
    body = (f"<!-- hack-af-slot:v1 {cid} {uid} {head} -->\n"
            f"Reserved one project-funded quick run for [request {cid}]"
            f"(https://github.com/{PROJECT}/issues/{env['QUICK_ISSUE']}#issuecomment-{cid}).")
    receipt = api.api(path, {"body": body})
    require(receipt["user"]["id"] == BOT_ID and receipt["body"] == body,
            "Could not verify the project reservation.")
    (work / "reserved").write_text(str(cid))


def launch(event, env, work):
    from tools import cloud_hub

    cid, _ = request(event, env)
    _, _, base, head = authorize(event, env)
    pin = json.loads((work / "pin.json").read_text())
    if ((work / "reserved").read_text() != str(cid)
            or (pin["base_commit"], pin["candidate_commit"]) != (base, head)
            or not env.get("HARBOR_API_KEY") or env.get("GH_TOKEN") or env.get("GITHUB_TOKEN")):
        raise ValueError("Unsafe launch context")
    try:
        result = cloud_hub.run(work / TASK, organization=ORG, request_id=str(cid), base=base,
                               candidate=head, submission_sha256=pin["submission_sha256"])
    except cloud_hub.QuickHubError as exc:
        sys.exit(str(exc))
    (work / "score.json").write_text(json.dumps(result, allow_nan=False))


def summary(result, base, head):
    # Never reflect text, logs, file names or links supplied by the sandbox.
    a, b, delta = (result[k] for k in ("base_mean", "candidate_mean", "delta"))
    va, vb, w, t, loss = (result[k] for k in ("base_valid", "candidate_valid", "win", "tie", "loss"))
    if not (all(type(x) in (float, int) and math.isfinite(x) for x in (a, b, delta))
            and 0 <= a <= 1 and 0 <= b <= 1 and abs(b - a - delta) < 1e-10
            and all(type(n) is int and 0 <= n <= 12 for n in (va, vb, w, t, loss))
            and w + t + loss == 12):
        raise ValueError("Invalid score")
    counts = " · ".join(f"{n} {one if n == 1 else many}" for n, one, many in
                        ((w, "win", "wins"), (t, "tie", "ties"), (loss, "loss", "losses")))
    return (f"Development only · 12 paired cases · seed 42\n\n"
            f"| Revision | Mean TM-score | Valid |\n| --- | ---: | ---: |\n"
            f"| dev `{base}` | {a:.7f} | {va}/12 |\n"
            f"| Candidate `{head}` | {b:.7f} | {vb}/12 |\n\n"
            f"**Δ {delta:+.7f}** · {counts}\n\n"
            "Only the independent 1,000-case GitHub Actions check can qualify a predictor PR.")


def reply(api, event, env, work):
    cid, _ = request(event, env)
    state = "failed"
    detail = "No verified quick result. Ask a maintainer to check the run before resubmitting."
    if (work / "declined").exists():
        state, detail = "declined", (work / "declined").read_text()
    elif (work / "score.json").exists():
        _, _, base, head = authorize(event, env)
        detail = summary(json.loads((work / "score.json").read_text()), base, head)
        state = "completed"
    api.api(f"{ISSUES}/{env['QUICK_ISSUE']}/comments", {
        "body": f"<!-- hack-af-quick:{cid} -->\nHack-AF quick · {state}\n\n{detail}"})


def main(mode):
    env = os.environ
    work = Path(env["RUNNER_TEMP"]) / "cloud-quick"
    event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text())
    request(event, env)
    if mode == "launch":
        launch(event, env, work)
    elif mode == "reply":
        reply(publish.GitHub(), event, env, work)
    elif mode in ("prepare", "reserve"):
        if mode == "prepare":
            work.mkdir(mode=0o700)
        try:
            (prepare if mode == "prepare" else reserve)(publish.GitHub(), event, env, work)
        except Declined as exc:
            (work / "declined").write_text(str(exc))
            return
        with open(env["GITHUB_OUTPUT"], "a") as stream:
            print("ready=true", file=stream)
    else:
        raise ValueError("Invalid phase")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception:
        sys.exit("Quick evaluation stopped. Check project access, configuration and the run phase.")
